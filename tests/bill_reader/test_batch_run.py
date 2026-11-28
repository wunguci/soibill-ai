"""Batch reader runner (bill-reader task 13.1) with fake S3 and Lambda clients."""
import base64
import io
import json
import zipfile

import pytest

from soibill.bill_reader.evaluation import batch_run as br

HEADER = "id,image,split\n"


class FakeS3:
    def __init__(self):
        self.objects = {}
        self.deleted = []

    def put_object(self, Bucket, Key, Body):
        self.objects[Key] = Body

    def delete_object(self, Bucket, Key):
        self.objects.pop(Key, None)
        self.deleted.append(Key)


class FakeLambda:
    def __init__(self, cold_first=True, fail_ids=()):
        self.calls = []
        self.cold_first = cold_first
        self.fail_ids = set(fail_ids)

    def get_function_configuration(self, FunctionName):
        return {"MemorySize": 3008, "Environment": {"Variables": {"BEDROCK_READER_MODEL_ID": "us.amazon.nova-2-lite-v1:0"}}}

    def invoke(self, FunctionName, Payload, LogType):
        assert LogType == "Tail"
        key = json.loads(Payload)["image_key"]
        self.calls.append(key)
        tail = "REPORT RequestId: x Duration: 10 ms Init Duration: 900 ms" if (self.cold_first and len(self.calls) == 1) else "REPORT RequestId: x Duration: 10 ms"
        bill_id = key.rsplit("/", 1)[1].split(".")[0]
        if bill_id in self.fail_ids:
            body = {"error_code": "IMAGE_INVALID", "message": "x"}
        else:
            body = {"reader_status": "OK", "fields": {}, "timings_ms": {"total": 5}}
        return {"Payload": io.BytesIO(json.dumps(body).encode()), "LogResult": base64.b64encode(tail.encode()).decode()}


@pytest.fixture
def root(tmp_path):
    gen = tmp_path / "data" / "soibill-vn" / "generated"
    (gen / "images").mkdir(parents=True)
    (tmp_path / "data" / "splits").mkdir(parents=True)
    (tmp_path / "aws" / "bedrock").mkdir(parents=True)
    (tmp_path / "aws" / "bedrock" / "prompts.yaml").write_text("v1", encoding="utf-8")
    rows = [("vn_1", "val"), ("vn_2", "val"), ("vn_3", "val"), ("vn_9", "test")]
    (gen / "labels.csv").write_text(HEADER + "".join(f"{i},images/{i}.jpg,{s}\n" for i, s in rows), encoding="utf-8")
    for i, _ in rows:
        (gen / "images" / f"{i}.jpg").write_bytes(b"img-" + i.encode())
    (tmp_path / "data" / "splits" / "val.txt").write_text("vn_1\nvn_2\nvn_3\n", encoding="utf-8")
    return tmp_path


def _run(root, s3, lam, **kw):
    out = []
    kw.setdefault("seed", 42)
    code = br.run(root, "r1", s3, lam, "bkt", echo=out.append, **kw)
    return code, out


def test_val_only_guard_rejects_test_id(root):
    with pytest.raises(br.BatchRunError, match="val"):
        br.val_rows(root, ["vn_1", "vn_9"])


def test_split_column_must_be_val(root):
    (root / "data" / "splits" / "val.txt").write_text("vn_1\nvn_9\n", encoding="utf-8")
    with pytest.raises(br.BatchRunError, match="split"):
        br.val_rows(root)


def test_run_saves_uploads_deletes_and_flags_cold(root):
    s3, lam = FakeS3(), FakeLambda()
    code, out = _run(root, s3, lam)
    assert code == 0
    assert lam.calls == [f"uploads/eval-r1/vn_{i}.jpg" for i in (1, 2, 3)]
    assert s3.objects == {} and len(s3.deleted) == 3
    first = json.loads((root / "data/reader-runs/r1/vn_1.json").read_text(encoding="utf-8"))
    assert first["cold"] is True and first["status"] == "ok"
    assert json.loads((root / "data/reader-runs/r1/vn_2.json").read_text(encoding="utf-8"))["cold"] is False
    assert out[1].startswith("1/3 vn_1 ok ") and out[1].endswith(" cold")
    summary = json.loads((root / "data/reader-runs/r1/run.json").read_text(encoding="utf-8"))
    assert summary["model_id"] == "us.amazon.nova-2-lite-v1:0" and summary["memory_mb"] == 3008
    assert (summary["n_ok"], summary["n_error"], summary["n_cold"]) == (3, 0, 1)
    assert summary["GLOBAL_SEED"] == 42 and len(summary["prompts_sha256"]) == 64


def test_resume_skips_saved_ids(root):
    _run(root, FakeS3(), FakeLambda())
    lam = FakeLambda()
    _, out = _run(root, FakeS3(), lam)
    assert lam.calls == []
    (root / "data/reader-runs/r1/vn_2.json").unlink()
    _run(root, FakeS3(), lam)
    assert lam.calls == ["uploads/eval-r1/vn_2.jpg"]


def test_limit_ids_and_error_status(root):
    lam = FakeLambda(fail_ids={"vn_2"})
    _, out = _run(root, FakeS3(), lam, ids=["vn_2", "vn_1"], limit=2)
    assert any(" vn_2 error " in line for line in out)
    summary = json.loads((root / "data/reader-runs/r1/run.json").read_text(encoding="utf-8"))
    assert (summary["n_ok"], summary["n_error"]) == (1, 1)


class ExpiredError(Exception):
    def __init__(self):
        super().__init__("ExpiredToken")
        self.response = {"Error": {"Code": "ExpiredToken"}}


class ExpiringS3(FakeS3):
    """Raises ExpiredToken on the nth call of ``op`` (and every call after)."""

    def __init__(self, op, nth):
        super().__init__()
        self.op, self.nth, self.count = op, nth, 0

    def _tick(self, op):
        if op == self.op:
            self.count += 1
            if self.count >= self.nth:
                raise ExpiredError()

    def put_object(self, Bucket, Key, Body):
        self._tick("put")
        super().put_object(Bucket, Key, Body)

    def delete_object(self, Bucket, Key):
        self._tick("delete")
        super().delete_object(Bucket, Key)


def _saved(root):
    return sorted(p.stem for p in (root / "data/reader-runs/r1").glob("vn_*.json"))


def test_expired_on_delete_saves_record_then_exits_75_and_rerun_resumes(root):
    s3 = ExpiringS3("delete", 2)
    code, out = _run(root, s3, FakeLambda())
    assert code == 75
    assert _saved(root) == ["vn_1", "vn_2"]
    assert (root / "data/reader-runs/r1/run.json").is_file()
    assert out[-1] == "credentials expired after 2 bills; rerun resumes"
    assert any("delete failed for uploads/eval-r1/vn_2.jpg" in line for line in out)
    lam = FakeLambda()
    code, _ = _run(root, FakeS3(), lam)
    assert code == 0 and lam.calls == ["uploads/eval-r1/vn_3.jpg"]


def test_expired_on_put_saves_nothing_for_that_bill(root):
    code, out = _run(root, ExpiringS3("put", 2), FakeLambda())
    assert code == 75 and _saved(root) == ["vn_1"]
    assert out[-1] == "credentials expired after 1 bills; rerun resumes"


def test_expired_on_invoke_saves_nothing_for_that_bill(root):
    class ExpiringLambda(FakeLambda):
        def invoke(self, FunctionName, Payload, LogType):
            if len(self.calls) == 1:
                raise ExpiredError()
            return super().invoke(FunctionName, Payload, LogType)

    code, _ = _run(root, FakeS3(), ExpiringLambda())
    assert code == 75 and _saved(root) == ["vn_1"]


def test_other_delete_failure_is_logged_and_run_continues(root):
    class BrokenDelete(FakeS3):
        def delete_object(self, Bucket, Key):
            raise RuntimeError("boom")

    code, out = _run(root, BrokenDelete(), FakeLambda())
    assert code == 0 and _saved(root) == ["vn_1", "vn_2", "vn_3"]
    assert sum(line.startswith("delete failed for ") for line in out) == 3


def test_main_returns_75_on_expiry(root, capsys):
    argv = ["--root", str(root), "run", "--run-name", "r1", "--bucket", "bkt", "--seed", "42"]
    code = br.main(argv, s3=ExpiringS3("put", 1), lam=FakeLambda())
    assert code == 75
    assert "credentials expired after 0 bills; rerun resumes" in capsys.readouterr().out


def test_cost_guard_refuses_before_any_call(root):
    s3, lam = FakeS3(), FakeLambda()
    with pytest.raises(br.BatchRunError, match="max-usd"):
        _run(root, s3, lam, max_usd=0.001)
    assert lam.calls == [] and s3.deleted == []


def test_postprocess_applied_when_enabled(root, monkeypatch):
    pytest.importorskip("PIL")
    from PIL import Image

    for i in (1, 2, 3):
        Image.new("RGB", (20, 30), (200, 10, 10)).save(root / f"data/soibill-vn/generated/images/vn_{i}.jpg")
    seen = []

    def spy(image, mask, seed):
        seen.append(seed)
        return image, mask

    monkeypatch.setattr(br, "apply_random_postprocess", spy)
    s3, lam = FakeS3(), FakeLambda()
    _run(root, s3, lam, postprocess=True)
    assert seen == [f"42-valpp-images/vn_{i}.jpg" for i in (1, 2, 3)]
    assert lam.calls[0].endswith("vn_1.png")


def test_postprocess_off_uploads_original_bytes(root):
    s3, lam = FakeS3(), FakeLambda()
    seen = {}
    orig = s3.put_object
    s3.put_object = lambda Bucket, Key, Body: (seen.__setitem__(Key, Body), orig(Bucket, Key, Body))
    _run(root, s3, lam)
    assert seen["uploads/eval-r1/vn_1.jpg"] == b"img-vn_1"


def test_parse_cold():
    cold = base64.b64encode(b"REPORT Duration: 1 ms Init Duration: 2 ms").decode()
    warm = base64.b64encode(b"REPORT Duration: 1 ms").decode()
    assert br.parse_cold(cold) and not br.parse_cold(warm) and not br.parse_cold(None)


def test_pack_and_verify_roundtrip(root, tmp_path_factory):
    out = tmp_path_factory.mktemp("z") / "v.zip"
    assert br.pack(root, out) == 3
    with zipfile.ZipFile(out) as zf:
        names = set(zf.namelist())
        dest = tmp_path_factory.mktemp("dest")
        zf.extractall(dest)
    assert br.MANIFEST_NAME in names and "data/soibill-vn/generated/images/vn_9.jpg" not in names
    assert br.verify(dest) == []
    (dest / "data/soibill-vn/generated/images/vn_1.jpg").write_bytes(b"changed")
    assert br.verify(dest) == ["changed  data/soibill-vn/generated/images/vn_1.jpg"]
