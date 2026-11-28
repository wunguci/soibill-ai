"""Layer 1: Amazon Nova JSON extraction.

Nova only proposes ``(value, line_id)`` per field; the Verifier decides what is
trusted. ``extract`` is the only place that loops over Bedrock calls, so the
shared retry budget (``1 + max_retries`` calls in total, across schema errors and
timeout/rate-limit errors) is enforced in one spot.

Logging never contains the image, OCR text or the raw Nova response.
"""

from __future__ import annotations

import os
import re
import time
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Any

from soibill import config
from soibill.bill_reader.models import FIELD_KEYS, ExtractedField, OcrLine
from soibill.utils import json_utils
from soibill.utils.logger import get_logger

__all__ = ["ExtractorError", "extract", "ExtractedField", "FIELD_KEYS"]

log = get_logger(__name__)

TEMPERATURE = 0
MAX_OUTPUT_TOKENS = 600
PROMPT_KEY = "extraction"
PROMPTS_PATH_ENV = "SOIBILL_PROMPTS_PATH"
_PLACEHOLDER = "{ocr_lines}"

# Error codes that count as "timeout or rate limit" (retryable, shared budget).
_RETRYABLE_CODES = frozenset(
    {"ThrottlingException", "TooManyRequestsException", "ModelTimeoutException", "RequestTimeout"}
)
_TIMEOUT_EXC_NAMES = frozenset({"ReadTimeoutError", "ConnectTimeoutError", "TimeoutError"})
_REGION_FALLBACK = "us-east-1"


class ExtractorError(str, Enum):
    """Terminal extractor outcomes; values equal the matching ``reader_status``."""

    SCHEMA_INVALID = "SCHEMA_INVALID"
    EXTRACTOR_UNAVAILABLE = "EXTRACTOR_UNAVAILABLE"


class _BedrockFailure(Exception):
    """One failed Bedrock call. ``cause`` is a short code, never a response body."""

    def __init__(self, cause: str, retryable: bool) -> None:
        super().__init__(cause)
        self.cause = cause
        self.retryable = retryable


# --- Prompt loading (lazy, once per process) ---------------------------------------------

_PROMPT_CACHE: dict[str, dict[str, str]] = {}


def _prompt_candidates() -> list[Path]:
    candidates: list[Path] = []
    override = os.environ.get(PROMPTS_PATH_ENV, "").strip()
    if override:
        candidates.append(Path(override))
    here = Path(__file__).resolve()
    task_root = os.environ.get("LAMBDA_TASK_ROOT", "").strip()
    if task_root:
        candidates.append(Path(task_root) / "aws" / "bedrock" / "prompts.yaml")
        candidates.append(Path(task_root) / "prompts.yaml")
    # src/soibill/bill_reader/extractor.py -> repo root is parents[3]
    candidates.append(here.parents[3] / "aws" / "bedrock" / "prompts.yaml")
    candidates.append(here.parent / "prompts.yaml")
    return candidates


def load_prompt(path: str | os.PathLike[str] | None = None) -> dict[str, str]:
    """Return ``{"system", "user_template"}`` of the extraction prompt (cached per path)."""
    paths = [Path(path)] if path is not None else _prompt_candidates()
    cache_key = str(paths[0]) if path is not None else "<default>"
    cached = _PROMPT_CACHE.get(cache_key)
    if cached is not None:
        return cached
    import yaml  # lazy: only needed when a prompt is built

    for candidate in paths:
        if candidate.is_file():
            with candidate.open("r", encoding="utf-8") as handle:
                data = yaml.safe_load(handle)
            section = data[PROMPT_KEY]
            prompt = {"system": str(section["system"]), "user_template": str(section["user_template"])}
            _PROMPT_CACHE[cache_key] = prompt
            return prompt
    raise FileNotFoundError("prompts.yaml not found")


_DELIMITER_RE = re.compile(r"</?\s*ocr_lines\s*>", re.IGNORECASE)


def _build_prompt(lines: list[OcrLine], *, prompt_path: str | os.PathLike[str] | None = None) -> str:
    """User prompt: lines as ``[line_id] content``, ascending, inside the template region."""
    rows = []
    for line in sorted(lines, key=lambda item: item.line_id):
        # One OCR line per prompt line; stop OCR text from closing the data region.
        text = _DELIMITER_RE.sub(" ", " ".join(line.text.split()))
        rows.append(f"[{line.line_id}] {text}")
    template = load_prompt(prompt_path)["user_template"]
    # str.replace, not str.format: the template holds literal JSON braces.
    return template.replace(_PLACEHOLDER, "\n".join(rows), 1)


# --- Bedrock call -------------------------------------------------------------------------

_CLIENT: Any = None


def _get_client() -> Any:
    global _CLIENT
    if _CLIENT is None:
        import boto3  # lazy: module imports without boto3
        from botocore.config import Config

        timeout = config.bedrock_timeout_s()
        _CLIENT = boto3.client(
            "bedrock-runtime",
            region_name=config.aws_region() or _REGION_FALLBACK,
            config=Config(
                connect_timeout=timeout,
                read_timeout=timeout,
                retries={"max_attempts": 1, "mode": "standard"},
            ),
        )
    return _CLIENT


def _image_format(image_bytes: bytes) -> str:
    from soibill.utils.image_utils import sniff_format

    return "jpeg" if sniff_format(image_bytes) == "JPEG" else "png"


def _classify(exc: Exception) -> _BedrockFailure:
    name = type(exc).__name__
    if name in _TIMEOUT_EXC_NAMES or isinstance(exc, TimeoutError):
        return _BedrockFailure("TIMEOUT", True)
    response = getattr(exc, "response", None)
    code = ""
    if isinstance(response, dict):
        code = str(response.get("Error", {}).get("Code", ""))
    if code in _RETRYABLE_CODES:
        return _BedrockFailure("TIMEOUT" if "Timeout" in code else "RATE_LIMIT", True)
    return _BedrockFailure(code or name, False)


def _response_text(response: dict[str, Any]) -> str:
    blocks = response["output"]["message"]["content"]
    return "".join(block["text"] for block in blocks if isinstance(block, dict) and "text" in block)


def _call_bedrock(
    prompt: str,
    image_bytes: bytes,
    *,
    client: Any = None,
    model_id: str | None = None,
    system: str | None = None,
) -> str:
    """One Converse call (temperature 0, 600 tokens, BEDROCK_TIMEOUT_S). Logs tokens (0/0 with cause on failure).

    Raises ``_BedrockFailure`` on any error; returns the raw response text otherwise.
    """
    model = model_id if model_id is not None else config.bedrock_reader_model_id()
    started = time.monotonic()
    try:
        if system is None:
            system = load_prompt()["system"]
        bedrock = client if client is not None else _get_client()
        response = bedrock.converse(
            modelId=model,
            system=[{"text": system}],
            messages=[
                {
                    "role": "user",
                    "content": [
                        {"image": {"format": _image_format(image_bytes), "source": {"bytes": image_bytes}}},
                        {"text": prompt},
                    ],
                }
            ],
            inferenceConfig={"temperature": TEMPERATURE, "maxTokens": MAX_OUTPUT_TOKENS},
        )
        text = _response_text(response)
        usage = response.get("usage", {})
    except _BedrockFailure as failure:
        _log_call(0, 0, started, failure.cause)
        raise
    except Exception as exc:  # noqa: BLE001 - classify every failure, never leak body
        failure = _classify(exc)
        _log_call(0, 0, started, failure.cause)
        raise failure from None
    _log_call(int(usage.get("inputTokens", 0)), int(usage.get("outputTokens", 0)), started, None)
    return text


def _log_call(input_tokens: int, output_tokens: int, started: float, cause: str | None) -> None:
    log.info(
        "bedrock_call",
        extra={
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
            "latency_ms": int((time.monotonic() - started) * 1000),
            "cause": cause,
        },
    )


# --- Parsing ------------------------------------------------------------------------------


def _strip_wrapper(raw_text: str) -> str:
    """Separate the JSON object from ``` fences and surrounding prose."""
    return json_utils.strip_wrapper(raw_text)


def _validate_schema(obj: Any) -> dict[str, ExtractedField] | None:
    """Nine ExtractedField entries, or None when the object breaks the schema."""
    return json_utils.validate_extraction(obj)


def _drop_unknown_line_ids(
    fields: dict[str, ExtractedField], lines: list[OcrLine]
) -> dict[str, ExtractedField]:
    """Null out fields whose non-null ``line_id`` was not among the lines sent (4.12)."""
    known = {line.line_id for line in lines}
    cleaned: dict[str, ExtractedField] = {}
    for key, item in fields.items():
        if item.line_id is not None and item.line_id not in known:
            cleaned[key] = ExtractedField(value=None, line_id=None)
        else:
            cleaned[key] = item
    return cleaned


def _parse(raw_text: str) -> dict[str, ExtractedField] | None:
    import json

    try:
        obj = json.loads(_strip_wrapper(raw_text))
    except (json.JSONDecodeError, ValueError):
        return None
    return _validate_schema(obj)


# --- Public entry point -------------------------------------------------------------------


def extract(
    image_bytes: bytes,
    lines: list[OcrLine],
    *,
    max_retries: int | None = None,
    client: Any = None,
    model_id: str | None = None,
    prompt_path: str | os.PathLike[str] | None = None,
) -> dict[str, ExtractedField] | ExtractorError:
    """Ask Nova for the nine fields. At most ``1 + max_retries`` Bedrock calls in total."""
    retries = config.resolve_max_retries(config.EXTRACTOR_MAX_RETRIES if max_retries is None else max_retries)
    model = model_id if model_id is not None else config.bedrock_reader_model_id()
    if not model:
        _log_call(0, 0, time.monotonic(), "MODEL_ID_MISSING")
        return ExtractorError.EXTRACTOR_UNAVAILABLE

    try:
        prompt = _build_prompt(lines, prompt_path=prompt_path)
        system = load_prompt(prompt_path)["system"]
    except Exception as exc:  # noqa: BLE001 - prompt unreadable: no call is possible
        _log_call(0, 0, time.monotonic(), type(exc).__name__)
        return ExtractorError.EXTRACTOR_UNAVAILABLE

    last_failure = ExtractorError.EXTRACTOR_UNAVAILABLE
    for _attempt in range(1 + retries):
        try:
            raw = _call_bedrock(prompt, image_bytes, client=client, model_id=model, system=system)
        except _BedrockFailure as failure:
            last_failure = ExtractorError.EXTRACTOR_UNAVAILABLE
            if not failure.retryable:
                break
            continue
        parsed = _parse(raw)
        if parsed is None:
            last_failure = ExtractorError.SCHEMA_INVALID
            log.info("extractor_schema_invalid", extra={"cause": "SCHEMA_INVALID"})
            continue
        return _drop_unknown_line_ids(parsed, lines)
    return last_failure
