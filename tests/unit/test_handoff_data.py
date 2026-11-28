import importlib.util
import zipfile
from pathlib import Path

_spec = importlib.util.spec_from_file_location(
    "handoff_data", Path(__file__).resolve().parents[2] / "scripts" / "handoff_data.py"
)
handoff_data = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(handoff_data)

INCLUDED = ("models/forensics/model.onnx", "data/gen/images")


def _make_tree(root: Path) -> None:
    (root / "models/forensics").mkdir(parents=True)
    (root / "models/forensics/model.onnx").write_bytes(b"onnx-bytes")
    (root / "data/gen/images").mkdir(parents=True)
    (root / "data/gen/images/a.png").write_bytes(b"png-a")
    (root / "data/gen/images/__pycache__").mkdir()
    (root / "data/gen/images/__pycache__/x.pyc").write_bytes(b"skip")


def test_pack_then_verify_round_trip(tmp_path):
    src, dst = tmp_path / "src", tmp_path / "dst"
    _make_tree(src)
    out = tmp_path / "h.zip"
    assert handoff_data.pack(src, out, INCLUDED) == 2
    with zipfile.ZipFile(out) as zf:
        names = set(zf.namelist())
        zf.extractall(dst)
    assert names == {"models/forensics/model.onnx", "data/gen/images/a.png", handoff_data.MANIFEST_NAME}
    assert handoff_data.verify(dst) == []


def test_verify_reports_changed_and_missing(tmp_path):
    src, dst = tmp_path / "src", tmp_path / "dst"
    _make_tree(src)
    out = tmp_path / "h.zip"
    handoff_data.pack(src, out, INCLUDED)
    with zipfile.ZipFile(out) as zf:
        zf.extractall(dst)
    (dst / "data/gen/images/a.png").write_bytes(b"other")
    (dst / "models/forensics/model.onnx").unlink()
    assert sorted(handoff_data.verify(dst)) == [
        "changed  data/gen/images/a.png",
        "missing  models/forensics/model.onnx",
    ]


def test_verify_without_manifest(tmp_path):
    assert "not found" in handoff_data.verify(tmp_path)[0]
