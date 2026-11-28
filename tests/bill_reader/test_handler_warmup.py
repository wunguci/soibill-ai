"""Reader init: OCR warm-up runs in a background thread; the first request waits for it (task 16.1)."""
from __future__ import annotations

import importlib.util
import io
import sys
import threading
import time
from pathlib import Path

import pytest
from PIL import Image

from soibill.bill_reader import extractor, ocr
from soibill.bill_reader.extractor import ExtractorError

_PATH = Path(__file__).resolve().parents[2] / "aws" / "lambda" / "handler_reader.py"
_spec = importlib.util.spec_from_file_location("handler_reader_under_test", _PATH)
hr = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = hr
_spec.loader.exec_module(hr)

_OCR_RESULT = [{"rec_texts": ["SOIBILL"], "rec_scores": [0.99], "rec_polys": [[[0, 0], [40, 0], [40, 10], [0, 10]]]}]


class _Body:
    def __init__(self, data: bytes) -> None:
        self._data = data

    def read(self, n: int = -1) -> bytes:
        return self._data

    def close(self) -> None:
        pass


class _S3:
    def __init__(self, data: bytes) -> None:
        self._data = data

    def get_object(self, Bucket: str, Key: str) -> dict:  # noqa: N803
        return {"Body": _Body(self._data)}


class _Ctx:
    def __init__(self, remaining_ms: int) -> None:
        self._end = time.perf_counter() + remaining_ms / 1000

    def get_remaining_time_in_millis(self) -> int:
        return int((self._end - time.perf_counter()) * 1000)


def _png() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (120, 60), "white").save(buf, "PNG")
    return buf.getvalue()


class _SlowModel:
    def __init__(self, counter: list[int]) -> None:
        self._counter = counter

    def predict(self, image):  # noqa: ANN001
        return _OCR_RESULT


@pytest.fixture
def lam(monkeypatch):
    """Lambda-like state: env set, warm-up state reset, fakes for S3, extractor and the OCR runtime import."""
    for k, v in {
        "AWS_LAMBDA_FUNCTION_NAME": "reader",
        "AWS_REGION": "us-east-1",
        "BEDROCK_READER_MODEL_ID": "m",
        "UPLOAD_BUCKET": "b",
        "GLOBAL_SEED": "42",
    }.items():
        monkeypatch.setenv(k, v)
    monkeypatch.delenv("SOIBILL_WARM_OCR", raising=False)
    monkeypatch.setattr(hr, "_import_ocr_runtime", lambda: None)
    monkeypatch.setattr(hr, "_WARM_THREAD", None)
    monkeypatch.setattr(hr, "_COLD", True)
    hr._WARM_DONE.clear()
    hr.set_s3_client(_S3(_png()))
    monkeypatch.setattr(extractor, "extract", lambda data, lines: ExtractorError.EXTRACTOR_UNAVAILABLE)
    yield
    hr._WARM_DONE.wait(10)  # never leave the thread running into the next test
    ocr.set_model_factory(None)
    hr.set_s3_client(None)


def _factory(delay_s: float, builds: list[int], fail: bool = False):
    def make():
        builds.append(1)
        time.sleep(delay_s)
        if fail:
            raise RuntimeError("engine build failed")
        return _SlowModel(builds)

    return make


def test_init_returns_before_warmup_and_request_waits_for_it(lam, monkeypatch):
    builds: list[int] = []
    ocr.set_model_factory(_factory(0.8, builds))
    monkeypatch.setattr(hr, "_INIT_BUDGET_S", time.perf_counter() - hr._T_IMPORT + 0.1)
    t = time.perf_counter()
    assert hr._warm_ocr() is True
    assert time.perf_counter() - t < 0.5  # init stops waiting at its budget, not at the engine
    assert not hr._WARM_DONE.is_set()
    assert hr._warm_ocr() is False  # a second call starts no second thread

    out = hr.handler({"image_key": "uploads/x"}, _Ctx(15000))

    assert out["reader_status"] == "EXTRACTOR_UNAVAILABLE"  # OCR ran, then the stub extractor stopped it
    assert [l["text"] for l in out["ocr_lines"]] == ["SOIBILL"]
    tm = out["timings_ms"]
    assert tm["ocr_wait"] >= 300
    assert tm["total"] >= sum(v for k, v in tm.items() if k != "total")
    assert len(builds) == 1  # one engine, built by the warm-up thread


def test_warm_request_has_zero_wait(lam):
    builds: list[int] = []
    ocr.set_model_factory(_factory(0.0, builds))
    hr._warm_ocr()
    assert hr._WARM_DONE.wait(5)
    out = hr.handler({"image_key": "uploads/x"}, _Ctx(15000))
    assert out["timings_ms"]["ocr_wait"] == 0
    assert len(builds) == 1


def test_wait_is_bounded_by_remaining_lambda_time(lam, monkeypatch):
    builds: list[int] = []
    ocr.set_model_factory(_factory(2.0, builds))
    monkeypatch.setattr(hr, "_INIT_BUDGET_S", time.perf_counter() - hr._T_IMPORT + 0.05)
    hr._warm_ocr()
    t = time.perf_counter()
    out = hr.handler({"image_key": "uploads/x"}, _Ctx(6300))  # 0.3 s of waiting allowed
    assert time.perf_counter() - t < 1.5
    assert out["reader_status"] == "OCR_FAILED"
    assert all(f["status"] == "UNREADABLE" for f in out["fields"].values())
    assert 200 <= out["timings_ms"]["ocr_wait"] < 1500


def test_failed_warmup_does_not_raise_and_request_gets_a_terminal_reading(lam):
    builds: list[int] = []
    ocr.set_model_factory(_factory(0.0, builds, fail=True))
    assert hr._warm_ocr() is True
    out = hr.handler({"image_key": "uploads/x"}, _Ctx(15000))
    assert out["reader_status"] == "OCR_FAILED"
    assert hr._WARM_DONE.is_set()


def test_no_thread_outside_lambda_or_when_disabled(lam, monkeypatch):
    monkeypatch.delenv("AWS_LAMBDA_FUNCTION_NAME")
    assert hr._warm_ocr() is False
    monkeypatch.setenv("AWS_LAMBDA_FUNCTION_NAME", "reader")
    monkeypatch.setenv("SOIBILL_WARM_OCR", "0")
    assert hr._warm_ocr() is False
    assert hr._WARM_THREAD is None
    assert threading.active_count() >= 1


def test_init_waits_for_a_fast_warmup_within_its_budget(lam, monkeypatch):
    builds: list[int] = []
    ocr.set_model_factory(_factory(0.2, builds))
    monkeypatch.setattr(hr, "_INIT_BUDGET_S", time.perf_counter() - hr._T_IMPORT + 3.0)
    assert hr._warm_ocr() is True
    assert hr._WARM_DONE.is_set()  # init returned only after the warm-up finished
    out = hr.handler({"image_key": "uploads/x"}, _Ctx(15000))
    assert out["timings_ms"]["ocr_wait"] == 0


def test_wait_happens_before_the_s3_read(lam, monkeypatch):
    builds: list[int] = []
    ocr.set_model_factory(_factory(0.6, builds))
    monkeypatch.setattr(hr, "_INIT_BUDGET_S", time.perf_counter() - hr._T_IMPORT + 0.05)
    hr._warm_ocr()
    seen: list[bool] = []
    real = hr._read_object
    monkeypatch.setattr(hr, "_read_object", lambda key: (seen.append(hr._WARM_DONE.is_set()), real(key))[1])
    hr.handler({"image_key": "uploads/x"}, _Ctx(15000))
    assert seen == [True]  # S3 was read only after the warm-up thread had finished


def test_warm_ocr_is_called_after_every_definition_it_may_use():
    """The init-time call waits for a thread that uses module helpers, so it must come last (NameError on AWS)."""
    import ast

    tree = ast.parse(Path(hr.__file__).read_text(encoding="utf-8"))
    call_lines = [
        n.lineno
        for n in tree.body
        if isinstance(n, ast.Expr) and isinstance(n.value, ast.Call) and getattr(n.value.func, "id", "") == "_warm_ocr"
    ]
    assert len(call_lines) == 1
    last_def = max(n.end_lineno for n in tree.body if isinstance(n, (ast.FunctionDef, ast.ClassDef, ast.Assign)))
    assert call_lines[0] > last_def


def test_done_flag_is_set_even_if_logging_helpers_fail(lam, monkeypatch):
    ocr.set_model_factory(_factory(0.0, []))
    monkeypatch.setattr(hr, "_ms", lambda *a: (_ for _ in ()).throw(NameError("_ms")))
    hr._warm_ocr()
    assert hr._WARM_DONE.wait(5)
