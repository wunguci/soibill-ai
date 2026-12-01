"""Static checks of aws/template.yaml and the shared Dockerfile for milestone 4 (task 12.1, reduced)."""
from __future__ import annotations

import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]


class _Loader(yaml.SafeLoader):
    pass


def _tag(loader, suffix, node):
    if isinstance(node, yaml.ScalarNode):
        return {suffix: loader.construct_scalar(node)}
    if isinstance(node, yaml.SequenceNode):
        return {suffix: loader.construct_sequence(node, deep=True)}
    return {suffix: loader.construct_mapping(node, deep=True)}


_Loader.add_multi_constructor("!", _tag)
TEMPLATE = yaml.load((ROOT / "aws" / "template.yaml").read_text(encoding="utf-8"), Loader=_Loader)
RES = TEMPLATE["Resources"]


def test_no_iam_and_no_budgets():
    types = {r["Type"] for r in RES.values()}
    assert not any(t.startswith("AWS::IAM::") for t in types)
    assert not any("Budgets" in t for t in types)


def test_every_function_uses_the_shared_role_image_and_a_7_day_log_group():
    functions = {k: v for k, v in RES.items() if v["Type"] == "AWS::Serverless::Function"}
    assert "OrchestratorFunction" in functions
    for name, fn in functions.items():
        props = fn["Properties"]
        assert props["Role"] == {"Ref": "ExecutionRoleArn"}, name
        assert props["PackageType"] == "Image"
        assert fn["Metadata"]["Dockerfile"] == "aws/lambda/Dockerfile"
        group = RES[props["LoggingConfig"]["LogGroup"]["Ref"]]
        assert group["Properties"]["RetentionInDays"] == 7


def test_orchestrator_function():
    props = RES["OrchestratorFunction"]["Properties"]
    assert props["ImageConfig"]["Command"] == ["orchestrator.handler"]
    assert 22 <= props["Timeout"] <= 29  # 22 s budget, under the 30 s HTTP API limit
    env = props["Environment"]["Variables"]
    for name in ("UPLOAD_BUCKET", "CHECKS_TABLE", "LEDGER_TABLE", "ALLOWED_ORIGIN", "READER_FUNCTION",
                 "LEDGER_FUNCTION", "CONSISTENCY_FUNCTION", "FORENSICS_FUNCTION", "OFFICER_ACCOUNTS", "PUBLIC_SESSION_DAILY", "PUBLIC_GLOBAL_DAILY",
                 "JUDGE_SESSION_DAILY", "JUDGE_GLOBAL_DAILY", "LIFETIME_CAP_PUBLIC", "LIFETIME_CAP_JUDGE",
                 "JUDGE_CODE_SHA256", "READER_DEADLINE_MS", "PARALLEL_DEADLINE_MS",
                 "UPLOADS_PUBLIC_DAILY", "UPLOADS_JUDGE_DAILY"):
        assert name in env, name
    assert "AWS_REGION" not in env  # reserved, set by Lambda
    routes = {(e["Properties"]["Method"], e["Properties"]["Path"]) for e in props["Events"].values()}
    assert routes == {("POST", "/uploads"), ("POST", "/check"), ("GET", "/check/{id}"), ("DELETE", "/check/{id}"),
                      ("POST", "/check/{id}/forensics"), ("POST", "/officer/login"), ("GET", "/officer/queue"),
                      ("GET", "/officer/checks/{id}"), ("POST", "/officer/checks/{id}/decision")}


def test_invoke_permissions_for_the_layers():
    perms = [r["Properties"] for r in RES.values() if r["Type"] == "AWS::Lambda::Permission"]
    targets = {p["FunctionName"]["Ref"] for p in perms}
    assert {"ReaderFunction", "LedgerFunction", "ConsistencyFunction", "ForensicsFunction"} <= targets
    for p in perms:
        assert p["Principal"] == {"Ref": "ExecutionRoleArn"}


def test_http_api_cors_and_throttling():
    props = RES["SoiBillApi"]["Properties"]
    cors = props["CorsConfiguration"]
    assert cors["AllowOrigins"] == {"Ref": "AllowedOrigins"}
    assert set(cors["AllowMethods"]) == {"GET", "POST", "DELETE", "OPTIONS"}
    assert set(cors["AllowHeaders"]) == {"Content-Type", "X-Client-Token", "Authorization"}
    assert props["DefaultRouteSettings"] == {"ThrottlingBurstLimit": 20, "ThrottlingRateLimit": 10}
    assert props["RouteSettings"]["POST /check"] == {"ThrottlingBurstLimit": 5, "ThrottlingRateLimit": 2}
    assert props["RouteSettings"]["POST /uploads"] == {"ThrottlingBurstLimit": 5, "ThrottlingRateLimit": 2}
    assert props["RouteSettings"]["POST /check/{id}/forensics"] == {"ThrottlingBurstLimit": 2, "ThrottlingRateLimit": 1}
    assert props["RouteSettings"]["POST /officer/login"] == {"ThrottlingBurstLimit": 3, "ThrottlingRateLimit": 1}
    assert "*" not in TEMPLATE["Parameters"]["AllowedOrigins"]["Default"]


def test_checks_table_policy_ttl_and_indexes():
    props = RES["ChecksTable"]["Properties"]
    assert props["BillingMode"] == "PAY_PER_REQUEST"
    assert props["TimeToLiveSpecification"] == {"AttributeName": "expires_at", "Enabled": True}
    assert {i["IndexName"] for i in props["GlobalSecondaryIndexes"]} == {"owner_hash-created_at", "queue_bucket-queue_time"}
    stmt = props["ResourcePolicy"]["PolicyDocument"]["Statement"][0]
    assert stmt["Principal"] == {"AWS": {"Ref": "ExecutionRoleArn"}}
    assert set(stmt["Action"]) == {"dynamodb:GetItem", "dynamodb:PutItem", "dynamodb:UpdateItem",
                                   "dynamodb:Query", "dynamodb:DeleteItem"}


def test_upload_bucket_cors_policy_and_lifecycle():
    props = RES["UploadBucket"]["Properties"]
    rule = props["CorsConfiguration"]["CorsRules"][0]
    assert rule["AllowedOrigins"] == {"Ref": "AllowedOrigins"}
    assert set(rule["AllowedMethods"]) == {"POST", "GET"}
    assert props["LifecycleConfiguration"]["Rules"][0]["ExpirationInDays"] == 7
    assert all(v for v in props["PublicAccessBlockConfiguration"].values())
    actions = [s["Action"] for s in RES["UploadBucketPolicy"]["Properties"]["PolicyDocument"]["Statement"]]
    assert ["s3:GetObject", "s3:PutObject", "s3:DeleteObject"] in actions


def test_judge_digest_parameter_is_hidden_and_validated():
    param = TEMPLATE["Parameters"]["JudgeCodeSha256"]
    assert param["NoEcho"] is True and param["Default"] == ""
    pattern = re.compile(param["AllowedPattern"])
    assert pattern.match("a" * 64) and pattern.match("a" * 64 + "," + "b" * 64) and pattern.match("")
    assert not pattern.match("giam-khao-ma")


def test_api_url_output():
    assert "ApiUrl" in TEMPLATE["Outputs"]


def test_dockerfile_keeps_one_copy_and_one_run_layer_and_ships_the_new_handlers():
    text = (ROOT / "aws" / "lambda" / "Dockerfile").read_text(encoding="utf-8")
    instructions = [line.split()[0] for line in text.splitlines() if line and not line.startswith((" ", "#"))]
    assert instructions.count("COPY") == 1 and instructions.count("RUN") == 1
    assert "/tmp/ctx/aws/lambda/orchestrator.py" in text and "/tmp/ctx/aws/lambda/handler_fusion.py" in text
    ignore = (ROOT / ".dockerignore").read_text(encoding="utf-8")
    assert "!aws/lambda/orchestrator.py" in ignore and "!aws/lambda/handler_fusion.py" in ignore


def test_cap_parameter_defaults_match_the_code():
    from soibill import config

    params = TEMPLATE["Parameters"]
    pairs = {"PublicSessionDaily": "PUBLIC_SESSION_DAILY", "PublicGlobalDaily": "PUBLIC_GLOBAL_DAILY",
             "JudgeSessionDaily": "JUDGE_SESSION_DAILY", "JudgeGlobalDaily": "JUDGE_GLOBAL_DAILY",
             "LifetimeCapPublic": "LIFETIME_CAP_PUBLIC", "LifetimeCapJudge": "LIFETIME_CAP_JUDGE",
             "UploadsPublicDaily": "UPLOADS_PUBLIC_DAILY", "UploadsJudgeDaily": "UPLOADS_JUDGE_DAILY"}
    for param, name in pairs.items():
        assert params[param]["Default"] == config.LIMIT_DEFAULTS[name], param


def test_orchestrator_timeout_covers_the_budget():
    from soibill import config

    timeout_ms = RES["OrchestratorFunction"]["Properties"]["Timeout"] * 1000
    assert config.TOTAL_BUDGET_MS < timeout_ms <= 29_000


def test_forensics_function_is_a_3008_mb_worker_with_the_model_in_the_image():
    props = RES["ForensicsFunction"]["Properties"]
    assert props["ImageConfig"]["Command"] == ["handler_forensics.handler"]
    assert props["MemorySize"] == 3008 and props["Timeout"] == 25
    assert "UPLOAD_BUCKET" in props["Environment"]["Variables"]
    dockerfile = (ROOT / "aws" / "lambda" / "Dockerfile").read_text(encoding="utf-8")
    assert "models/forensics/model.onnx" in dockerfile and "handler_forensics.py" in dockerfile
    ignore = (ROOT / ".dockerignore").read_text(encoding="utf-8")
    assert "!models/forensics/model.onnx" in ignore and "!aws/lambda/handler_forensics.py" in ignore


def test_officer_accounts_parameter_is_hidden_and_validated():
    param = TEMPLATE["Parameters"]["OfficerAccounts"]
    assert param["NoEcho"] is True and param["Default"] == ""
    pattern = re.compile(param["AllowedPattern"])
    one = "chuyenvien:" + "a" * 32 + ":" + "b" * 64
    assert pattern.match(one) and pattern.match("") and pattern.match(one + "," + one.replace("chuyenvien", "le.thu"))
    assert not pattern.match("chuyenvien:matkhau")  # a password is not accepted in place of a hash
    assert not pattern.match("ab:" + "a" * 32 + ":" + "b" * 64)  # username too short
