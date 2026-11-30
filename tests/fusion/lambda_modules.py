"""Load Lambda handler modules from aws/lambda/ by path (they are not a package)."""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

LAMBDA_DIR = Path(__file__).resolve().parents[2] / "aws" / "lambda"


def load(name: str):
    """Import aws/lambda/<name>.py once, also registered under its plain name so that one Lambda
    module can import another (the container puts them side by side)."""
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, LAMBDA_DIR / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module
