#!/usr/bin/env bash
# SoiBill probe for milestone 4: does the sandbox allow what aws/template.yaml needs?
#   1. ResourcePolicy on a DynamoDB table that names the table and `.../index/*`
#   2. the role `hackathon-bedrock-lambda` reads and writes that table (conditional UpdateItem, PutItem,
#      GetItem, Query on a GSI, DeleteItem), with access only from the table ResourcePolicy
#   3. a presigned POST signed by that role: upload from CloudShell with curl, then read it back
#   4. creating an API Gateway HTTP API with a Lambda integration, calling it, CORS preflight, and
#      whether a throttled 429 carries CORS headers (the web app can only read the status if it does)
#   5. a Lambda Function URL (fallback when HTTP API is not allowed)
#
# Run in AWS CloudShell, region us-east-1, from the repo root:
#   bash scripts/aws-probe-api.sh
# Creates three temporary stacks named soibill-probe-api-* and ALWAYS deletes them on exit (also after an
# error or Ctrl+C), so no resource is left behind. Creates no IAM role or policy; makes no Bedrock call.
# Cost: below 0.01 USD.
set -u
REGION="${REGION:-us-east-1}"
PREFIX="${PREFIX:-soibill-probe-api}"
ROLE_NAME="${ROLE_NAME:-hackathon-bedrock-lambda}"
export AWS_DEFAULT_REGION="$REGION" AWS_PAGER=""
WORK="$(mktemp -d)"
ORIGIN="https://probe.example"
RESULTS=()

pass() { RESULTS+=("[PASS] $1"); echo "  [PASS] $1"; }
fail() { RESULTS+=("[FAIL] $1"); echo "  [FAIL] $1"; }
out() { aws cloudformation describe-stacks --stack-name "$1" \
  --query "Stacks[0].Outputs[?OutputKey=='$2'].OutputValue" --output text 2>/dev/null; }

cleanup() {
  echo; echo "== Cleanup"
  local b; b="$(out "$PREFIX-data" Bucket)"
  if [ -n "$b" ] && [ "$b" != "None" ]; then aws s3 rm "s3://$b" --recursive >/dev/null 2>&1; fi
  for s in "$PREFIX-furl" "$PREFIX-http" "$PREFIX-data"; do
    aws cloudformation delete-stack --stack-name "$s" 2>/dev/null
  done
  for s in "$PREFIX-furl" "$PREFIX-http" "$PREFIX-data"; do
    if aws cloudformation wait stack-delete-complete --stack-name "$s" 2>/dev/null; then echo "  deleted $s"
    else echo "  [CHECK] $s: $(aws cloudformation describe-stacks --stack-name "$s" --query 'Stacks[0].StackStatus' --output text 2>&1 | tail -1)"; fi
  done
  rm -rf "$WORK"
  echo; echo "== Summary"; printf '%s\n' "${RESULTS[@]}"
}
trap cleanup EXIT

deploy() {  # deploy <stack> <template file>; prints failed resources on error
  if aws cloudformation deploy --stack-name "$1" --template-file "$2" \
      --parameter-overrides RoleName="$ROLE_NAME" --no-fail-on-empty-changeset >"$WORK/$1.log" 2>&1; then
    return 0
  fi
  aws cloudformation describe-stack-events --stack-name "$1" \
    --query "StackEvents[?contains(ResourceStatus,'FAILED')].[LogicalResourceId,ResourceStatusReason]" \
    --output text 2>/dev/null | head -8 | sed 's/^/    /'
  return 1
}

# ---------------------------------------------------------------------------------- data stack
cat > "$WORK/data.yaml" <<'EOF'
AWSTemplateFormatVersion: "2010-09-09"
Description: SoiBill probe - table ResourcePolicy with index/*, presigned POST, role access
Parameters:
  RoleName: {Type: String}
Resources:
  Bucket:
    Type: AWS::S3::Bucket
    Properties:
      PublicAccessBlockConfiguration: {BlockPublicAcls: true, BlockPublicPolicy: true, IgnorePublicAcls: true, RestrictPublicBuckets: true}
      LifecycleConfiguration: {Rules: [{Id: expire, Status: Enabled, ExpirationInDays: 1}]}
      CorsConfiguration:
        CorsRules: [{AllowedOrigins: ["https://probe.example"], AllowedMethods: [POST, GET], AllowedHeaders: ["*"]}]
  BucketPolicy:
    Type: AWS::S3::BucketPolicy
    Properties:
      Bucket: !Ref Bucket
      PolicyDocument:
        Version: "2012-10-17"
        Statement:
          - Effect: Allow
            Principal: {AWS: !Sub "arn:aws:iam::${AWS::AccountId}:role/${RoleName}"}
            Action: [s3:GetObject, s3:PutObject, s3:DeleteObject]
            Resource: !Sub "${Bucket.Arn}/*"
          - Effect: Allow
            Principal: {AWS: !Sub "arn:aws:iam::${AWS::AccountId}:role/${RoleName}"}
            Action: s3:ListBucket
            Resource: !GetAtt Bucket.Arn
  Table:
    Type: AWS::DynamoDB::Table
    Properties:
      TableName: !Sub "${AWS::StackName}-table"
      BillingMode: PAY_PER_REQUEST
      AttributeDefinitions:
        - {AttributeName: check_id, AttributeType: S}
        - {AttributeName: owner_hash, AttributeType: S}
        - {AttributeName: created_at, AttributeType: N}
      KeySchema: [{AttributeName: check_id, KeyType: HASH}]
      GlobalSecondaryIndexes:
        - IndexName: owner_hash-created_at
          KeySchema: [{AttributeName: owner_hash, KeyType: HASH}, {AttributeName: created_at, KeyType: RANGE}]
          Projection: {ProjectionType: KEYS_ONLY}
      ResourcePolicy:
        PolicyDocument:
          Version: "2012-10-17"
          Statement:
            - Effect: Allow
              Principal: {AWS: !Sub "arn:aws:iam::${AWS::AccountId}:role/${RoleName}"}
              Action: [dynamodb:GetItem, dynamodb:PutItem, dynamodb:UpdateItem, dynamodb:Query, dynamodb:DeleteItem]
              Resource:
                - !Sub "arn:aws:dynamodb:${AWS::Region}:${AWS::AccountId}:table/${AWS::StackName}-table"
                - !Sub "arn:aws:dynamodb:${AWS::Region}:${AWS::AccountId}:table/${AWS::StackName}-table/index/*"
  ProbeLogs:
    Type: AWS::Logs::LogGroup
    Properties: {LogGroupName: !Sub "/aws/lambda/${AWS::StackName}-fn", RetentionInDays: 1}
  ProbeFunction:
    Type: AWS::Lambda::Function
    DependsOn: ProbeLogs
    Properties:
      FunctionName: !Sub "${AWS::StackName}-fn"
      Runtime: python3.12
      Handler: index.handler
      Role: !Sub "arn:aws:iam::${AWS::AccountId}:role/${RoleName}"
      Timeout: 30
      Environment: {Variables: {BUCKET: !Ref Bucket, TABLE: !Ref Table}}
      Code:
        ZipFile: |
          import json, os, time, boto3
          from botocore.config import Config
          C = Config(retries={"total_max_attempts": 1}, connect_timeout=3, read_timeout=10)
          def step(r, name, f):
              try:
                  r[name] = {"ok": True, "out": f()}
              except Exception as e:
                  code = getattr(e, "response", {}).get("Error", {}).get("Code", "")
                  r[name] = {"ok": False, "err": code or type(e).__name__, "msg": str(e)[:200]}
          def handler(event, ctx):
              B, T = os.environ["BUCKET"], os.environ["TABLE"]
              s3, db = boto3.client("s3", config=C), boto3.client("dynamodb", config=C)
              r = {}
              if event.get("presign"):
                  key = "uploads/probe-" + str(int(time.time()))
                  post = s3.generate_presigned_post(Bucket=B, Key=key, Fields={"Content-Type": "image/png"},
                      Conditions=[["content-length-range", 1, 10485760], {"Content-Type": "image/png"}], ExpiresIn=300)
                  return {"post": post, "key": key}
              if event.get("read_key"):
                  step(r, "s3_read_uploaded", lambda: s3.head_object(Bucket=B, Key=event["read_key"])["ContentLength"])
                  step(r, "s3_presigned_get_url", lambda: bool(s3.generate_presigned_url("get_object",
                      Params={"Bucket": B, "Key": event["read_key"]}, ExpiresIn=60)))
                  return r
              k = {"check_id": {"S": "quota#probe"}}
              upd = lambda: db.update_item(TableName=T, Key=k, UpdateExpression="ADD n :one",
                  ConditionExpression="attribute_not_exists(n) OR n < :cap",
                  ExpressionAttributeValues={":one": {"N": "1"}, ":cap": {"N": "1"}}, ReturnValues="UPDATED_NEW")["Attributes"]["n"]["N"]
              step(r, "ddb_conditional_update", upd)
              def second():
                  try:
                      upd(); return "UNEXPECTED: second increment passed the cap"
                  except Exception as e:
                      code = getattr(e, "response", {}).get("Error", {}).get("Code", "")
                      if code != "ConditionalCheckFailedException": raise
                      return "cap enforced"
              step(r, "ddb_conditional_cap", second)
              item = {"check_id": {"S": "chk_probe"}, "owner_hash": {"S": "h"}, "created_at": {"N": "1"}}
              step(r, "ddb_put", lambda: db.put_item(TableName=T, Item=item)["ResponseMetadata"]["HTTPStatusCode"])
              step(r, "ddb_get", lambda: bool(db.get_item(TableName=T, Key={"check_id": {"S": "chk_probe"}}).get("Item")))
              step(r, "ddb_query_index", lambda: db.query(TableName=T, IndexName="owner_hash-created_at",
                  KeyConditionExpression="owner_hash = :o", ExpressionAttributeValues={":o": {"S": "h"}})["Count"])
              for key in ("chk_probe", "quota#probe"):
                  step(r, "ddb_delete " + key, lambda key=key: db.delete_item(TableName=T, Key={"check_id": {"S": key}})["ResponseMetadata"]["HTTPStatusCode"])
              return r
Outputs:
  Bucket: {Value: !Ref Bucket}
  Fn: {Value: !Ref ProbeFunction}
EOF

# ---------------------------------------------------------------------------------- HTTP API stack
cat > "$WORK/http.yaml" <<'EOF'
AWSTemplateFormatVersion: "2010-09-09"
Description: SoiBill probe - API Gateway HTTP API with a Lambda integration and throttling
Parameters:
  RoleName: {Type: String}
Resources:
  Logs:
    Type: AWS::Logs::LogGroup
    Properties: {LogGroupName: !Sub "/aws/lambda/${AWS::StackName}-fn", RetentionInDays: 1}
  Fn:
    Type: AWS::Lambda::Function
    DependsOn: Logs
    Properties:
      FunctionName: !Sub "${AWS::StackName}-fn"
      Runtime: python3.12
      Handler: index.handler
      Role: !Sub "arn:aws:iam::${AWS::AccountId}:role/${RoleName}"
      Timeout: 5
      Code: {ZipFile: "def handler(e, c):\n    return {'statusCode': 200, 'headers': {'Content-Type': 'application/json'}, 'body': '{\"probe\": \"ok\"}'}\n"}
  Api:
    Type: AWS::ApiGatewayV2::Api
    Properties:
      Name: !Sub "${AWS::StackName}-api"
      ProtocolType: HTTP
      CorsConfiguration:
        AllowOrigins: ["https://probe.example"]
        AllowMethods: [GET, POST, OPTIONS]
        AllowHeaders: [content-type, x-client-token]
        ExposeHeaders: [retry-after]
  Integration:
    Type: AWS::ApiGatewayV2::Integration
    Properties:
      ApiId: !Ref Api
      IntegrationType: AWS_PROXY
      IntegrationUri: !GetAtt Fn.Arn
      PayloadFormatVersion: "2.0"
  Route:
    Type: AWS::ApiGatewayV2::Route
    Properties:
      ApiId: !Ref Api
      RouteKey: "GET /probe"
      Target: !Sub "integrations/${Integration}"
  Stage:
    Type: AWS::ApiGatewayV2::Stage
    Properties:
      ApiId: !Ref Api
      StageName: "$default"
      AutoDeploy: true
      DefaultRouteSettings: {ThrottlingBurstLimit: 1, ThrottlingRateLimit: 1}
  Permission:
    Type: AWS::Lambda::Permission
    Properties:
      FunctionName: !Ref Fn
      Action: lambda:InvokeFunction
      Principal: apigateway.amazonaws.com
      SourceArn: !Sub "arn:aws:execute-api:${AWS::Region}:${AWS::AccountId}:${Api}/*"
Outputs:
  Url: {Value: !Sub "https://${Api}.execute-api.${AWS::Region}.amazonaws.com"}
EOF

# ---------------------------------------------------------------------------------- Function URL stack
cat > "$WORK/furl.yaml" <<'EOF'
AWSTemplateFormatVersion: "2010-09-09"
Description: SoiBill probe - Lambda Function URL (fallback when HTTP API is not allowed)
Parameters:
  RoleName: {Type: String}
Resources:
  Logs:
    Type: AWS::Logs::LogGroup
    Properties: {LogGroupName: !Sub "/aws/lambda/${AWS::StackName}-fn", RetentionInDays: 1}
  Fn:
    Type: AWS::Lambda::Function
    DependsOn: Logs
    Properties:
      FunctionName: !Sub "${AWS::StackName}-fn"
      Runtime: python3.12
      Handler: index.handler
      Role: !Sub "arn:aws:iam::${AWS::AccountId}:role/${RoleName}"
      Timeout: 5
      ReservedConcurrentExecutions: 1
      Code: {ZipFile: "def handler(e, c):\n    return {'statusCode': 200, 'body': 'ok'}\n"}
  Url:
    Type: AWS::Lambda::Url
    Properties:
      TargetFunctionArn: !GetAtt Fn.Arn
      AuthType: NONE
      Cors: {AllowOrigins: ["https://probe.example"], AllowMethods: [GET, POST]}
  UrlPermission:
    Type: AWS::Lambda::Permission
    Properties:
      FunctionName: !Ref Fn
      Action: lambda:InvokeFunctionUrl
      Principal: "*"
      FunctionUrlAuthType: NONE
  InvokePermission:
    Type: AWS::Lambda::Permission
    Properties:
      FunctionName: !Ref Fn
      Action: lambda:InvokeFunction
      Principal: "*"
Outputs:
  Url: {Value: !GetAtt Url.FunctionUrl}
EOF

echo "== 1. Table ResourcePolicy with index/*, bucket with CORS ($PREFIX-data)"
if deploy "$PREFIX-data" "$WORK/data.yaml"; then
  pass "deploy table with ResourcePolicy naming table and index/*"
  FN="$(out "$PREFIX-data" Fn)"

  echo "== 2. Role reads and writes the table"
  aws lambda invoke --function-name "$FN" --cli-read-timeout 60 "$WORK/ddb.json" >/dev/null 2>&1
  python3 - "$WORK/ddb.json" > "$WORK/ddb.txt" <<'PY'
import json, sys
r = json.load(open(sys.argv[1]))
if "errorMessage" in r:
    print("FAIL probe function crashed: " + r["errorMessage"][:200]); raise SystemExit
for k, v in r.items():
    ok = v["ok"] and not str(v.get("out", "")).startswith("UNEXPECTED")
    print(("PASS " if ok else "FAIL ") + k + " " + (json.dumps(v.get("out"))[:60] if v["ok"] else v["err"] + ": " + v["msg"][:150]))
PY
  while read -r state rest; do [ "$state" = "PASS" ] && pass "$rest" || fail "$rest"; done < "$WORK/ddb.txt"

  echo "== 3. Presigned POST signed by the role, upload from CloudShell"
  aws lambda invoke --function-name "$FN" --payload '{"presign": true}' --cli-binary-format raw-in-base64-out \
    "$WORK/post.json" >/dev/null 2>&1
  python3 - "$WORK/post.json" "$WORK/upload.sh" "frontend/public/demo/scenario1_received.png" <<'PY'
import json, shlex, sys
r = json.load(open(sys.argv[1]))
args = ["curl", "-sS", "-o", "/dev/null", "-w", "%{http_code}", r["post"]["url"]]
for k, v in r["post"]["fields"].items():
    args += ["-F", f"{k}={v}"]
args += ["-F", f"file=@{sys.argv[3]};type=image/png"]
open(sys.argv[2], "w").write(" ".join(shlex.quote(a) for a in args))
open(sys.argv[2] + ".key", "w").write(r["key"])
PY
  if [ -f "$WORK/upload.sh" ]; then
    code="$(bash "$WORK/upload.sh")"
    [ "$code" = "204" ] && pass "presigned POST upload (HTTP $code)" || fail "presigned POST upload (HTTP $code, expected 204)"
    KEY="$(cat "$WORK/upload.sh.key")"
    aws lambda invoke --function-name "$FN" --payload "{\"read_key\": \"$KEY\"}" --cli-binary-format raw-in-base64-out \
      "$WORK/read.json" >/dev/null 2>&1
    python3 -c "import json,sys; r=json.load(open(sys.argv[1])); v=r.get('s3_read_uploaded',{}); print('PASS' if v.get('ok') else 'FAIL', v.get('out', v.get('err')))" \
      "$WORK/read.json" | { read -r state rest; [ "$state" = "PASS" ] && pass "role reads the uploaded object ($rest bytes)" || fail "role reads the uploaded object ($rest)"; }
  else
    fail "presigned POST could not be generated (see $WORK/post.json)"
  fi
else
  fail "deploy table with ResourcePolicy naming table and index/* (see reasons above)"
fi

echo "== 4. API Gateway HTTP API ($PREFIX-http)"
if deploy "$PREFIX-http" "$WORK/http.yaml"; then
  pass "create HTTP API with Lambda integration"
  URL="$(out "$PREFIX-http" Url)"
  sleep 5
  code="$(curl -sS -o /dev/null -w '%{http_code}' "$URL/probe")"
  [ "$code" = "200" ] && pass "call HTTP API route (HTTP $code)" || fail "call HTTP API route (HTTP $code)"
  allow="$(curl -sS -o /dev/null -D - -X OPTIONS "$URL/probe" -H "Origin: $ORIGIN" \
    -H "Access-Control-Request-Method: GET" -H "Access-Control-Request-Headers: x-client-token" \
    | tr -d '\r' | awk -F': ' 'tolower($1)=="access-control-allow-origin"{print $2}')"
  [ "$allow" = "$ORIGIN" ] && pass "CORS preflight allows $ORIGIN" || fail "CORS preflight (allow-origin='$allow')"
  got429=""; cors429=""
  for i in $(seq 1 15); do
    curl -sS -o /dev/null -D "$WORK/h$i" -H "Origin: $ORIGIN" "$URL/probe" &
  done
  wait
  for i in $(seq 1 15); do
    if head -1 "$WORK/h$i" | grep -q " 429"; then
      got429=1
      grep -qi "^access-control-allow-origin: $ORIGIN" "$WORK/h$i" && cors429=1
    fi
  done
  if [ -n "$got429" ]; then
    pass "throttling returns 429"
    [ -n "$cors429" ] && pass "throttled 429 carries CORS headers (the web app can read it)" \
      || fail "throttled 429 has NO CORS headers (the browser sees a network error, not 429)"
  else
    fail "no 429 seen with burst 1 (throttling not observed)"
  fi
else
  fail "create HTTP API (see reasons above)"
fi

echo "== 5. Lambda Function URL ($PREFIX-furl)"
if deploy "$PREFIX-furl" "$WORK/furl.yaml"; then
  pass "create Lambda Function URL"
  URL="$(out "$PREFIX-furl" Url)"
  sleep 5
  code="$(curl -sS -o /dev/null -w '%{http_code}' "$URL")"
  [ "$code" = "200" ] && pass "call Function URL (HTTP $code)" || fail "call Function URL (HTTP $code)"
else
  fail "create Lambda Function URL (see reasons above)"
fi
echo; echo "== Done. Send the summary below to Kiro."
