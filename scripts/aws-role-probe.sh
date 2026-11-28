#!/usr/bin/env bash
# SoiBill role probe: can Lambda functions that use the BTC role `hackathon-bedrock-lambda`
# reach S3, DynamoDB, other Lambdas and Amazon Nova, when access is granted by
# resource-based policies (bucket policy, table resource policy, Lambda permission)?
#
# Run in AWS CloudShell, region us-east-1:
#   bash aws-role-probe.sh            # deploy, run every check, print a report
#   bash aws-role-probe.sh cleanup    # empty the bucket and delete the stack
#
# Creates no IAM role or policy and needs no access key. Everything is named soibill-probe-*.
# Cost: below 0.01 USD (two short Nova calls, a few Lambda/S3/DynamoDB requests).

set -u
REGION="${REGION:-us-east-1}"
STACK="${STACK:-soibill-probe}"
ROLE_NAME="${ROLE_NAME:-hackathon-bedrock-lambda}"
MODELS="${MODELS:-us.amazon.nova-2-lite-v1:0,us.amazon.nova-micro-v1:0}"
export AWS_DEFAULT_REGION="$REGION" AWS_PAGER=""
TPL="$(mktemp --suffix=.yaml)"

out() { aws cloudformation describe-stacks --stack-name "$STACK" \
  --query "Stacks[0].Outputs[?OutputKey=='$1'].OutputValue" --output text 2>/dev/null; }

if [ "${1:-}" = "cleanup" ]; then
  B="$(out Bucket)"
  [ -n "$B" ] && [ "$B" != "None" ] && aws s3 rm "s3://$B" --recursive >/dev/null 2>&1
  aws cloudformation delete-stack --stack-name "$STACK"
  aws cloudformation wait stack-delete-complete --stack-name "$STACK" && echo "Deleted $STACK" \
    || aws cloudformation describe-stacks --stack-name "$STACK" --query "Stacks[0].StackStatus" --output text
  exit 0
fi

cat > "$TPL" <<'EOF'
AWSTemplateFormatVersion: "2010-09-09"
Description: SoiBill role probe (resource-based access for hackathon-bedrock-lambda)
Parameters:
  RoleName: {Type: String, Default: hackathon-bedrock-lambda}
  Models: {Type: String}
Resources:
  Bucket:
    Type: AWS::S3::Bucket
    Properties:
      PublicAccessBlockConfiguration: {BlockPublicAcls: true, BlockPublicPolicy: true, IgnorePublicAcls: true, RestrictPublicBuckets: true}
      LifecycleConfiguration: {Rules: [{Id: expire, Status: Enabled, ExpirationInDays: 1}]}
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
      AttributeDefinitions: [{AttributeName: pk, AttributeType: S}]
      KeySchema: [{AttributeName: pk, KeyType: HASH}]
      ResourcePolicy:
        PolicyDocument:
          Version: "2012-10-17"
          Statement:
            - Effect: Allow
              Principal: {AWS: !Sub "arn:aws:iam::${AWS::AccountId}:role/${RoleName}"}
              Action: [dynamodb:GetItem, dynamodb:PutItem, dynamodb:UpdateItem, dynamodb:Query, dynamodb:DeleteItem]
              Resource: !Sub "arn:aws:dynamodb:${AWS::Region}:${AWS::AccountId}:table/${AWS::StackName}-table"
  TargetFunction:
    Type: AWS::Lambda::Function
    Properties:
      Runtime: python3.12
      Handler: index.handler
      Role: !Sub "arn:aws:iam::${AWS::AccountId}:role/${RoleName}"
      Timeout: 10
      Code: {ZipFile: "def handler(e, c):\n    return {'target': 'ok'}\n"}
  TargetPermission:
    Type: AWS::Lambda::Permission
    Properties:
      FunctionName: !Ref TargetFunction
      Action: lambda:InvokeFunction
      Principal: !Sub "arn:aws:iam::${AWS::AccountId}:role/${RoleName}"
  ProbeFunction:
    Type: AWS::Lambda::Function
    Properties:
      Runtime: python3.12
      Handler: index.handler
      Role: !Sub "arn:aws:iam::${AWS::AccountId}:role/${RoleName}"
      Timeout: 90
      MemorySize: 256
      Environment:
        Variables: {BUCKET: !Ref Bucket, TABLE: !Ref Table, TARGET: !Ref TargetFunction, MODELS: !Ref Models}
      Code:
        ZipFile: |
          import json, os, urllib.request, boto3
          from botocore.config import Config
          C = Config(retries={"max_attempts": 1}, connect_timeout=5, read_timeout=30)
          def step(r, name, f):
              try:
                  r[name] = {"ok": True, "out": f()}
              except Exception as e:
                  r[name] = {"ok": False, "err": type(e).__name__, "msg": str(e)[:300]}
          def handler(event, ctx):
              if event.get("cpu_only"):
                  return {"memory_mb": ctx.memory_limit_in_mb, "cpu_count": os.cpu_count()}
              B, T, F = os.environ["BUCKET"], os.environ["TABLE"], os.environ["TARGET"]
              s3, db = boto3.client("s3", config=C), boto3.client("dynamodb", config=C)
              lm, br = boto3.client("lambda", config=C), boto3.client("bedrock-runtime", config=C)
              r, k = {}, "uploads/probe.txt"
              step(r, "sts_identity", lambda: boto3.client("sts").get_caller_identity()["Arn"])
              step(r, "s3_put", lambda: s3.put_object(Bucket=B, Key=k, Body=b"hi")["ETag"])
              step(r, "s3_get", lambda: s3.get_object(Bucket=B, Key=k)["Body"].read().decode())
              step(r, "s3_presigned_get", lambda: urllib.request.urlopen(s3.generate_presigned_url(
                  "get_object", Params={"Bucket": B, "Key": k}, ExpiresIn=60), timeout=10).read().decode())
              step(r, "s3_missing_key", lambda: s3.head_object(Bucket=B, Key="uploads/none.txt"))
              step(r, "s3_delete", lambda: s3.delete_object(Bucket=B, Key=k)["ResponseMetadata"]["HTTPStatusCode"])
              key = {"pk": {"S": "p1"}}
              step(r, "ddb_put", lambda: db.put_item(TableName=T, Item={**key, "v": {"N": "1"}})["ResponseMetadata"]["HTTPStatusCode"])
              step(r, "ddb_get", lambda: db.get_item(TableName=T, Key=key).get("Item"))
              step(r, "ddb_update", lambda: db.update_item(TableName=T, Key=key, UpdateExpression="SET v = v + :one",
                  ExpressionAttributeValues={":one": {"N": "1"}}, ReturnValues="UPDATED_NEW")["Attributes"])
              step(r, "ddb_query", lambda: db.query(TableName=T, KeyConditionExpression="pk = :p",
                  ExpressionAttributeValues={":p": {"S": "p1"}})["Count"])
              step(r, "ddb_delete", lambda: db.delete_item(TableName=T, Key=key)["ResponseMetadata"]["HTTPStatusCode"])
              step(r, "lambda_invoke_sync", lambda: json.loads(lm.invoke(FunctionName=F, Payload=b"{}")["Payload"].read()))
              step(r, "lambda_invoke_async", lambda: lm.invoke(FunctionName=F, InvocationType="Event", Payload=b"{}")["StatusCode"])
              for m in os.environ["MODELS"].split(","):
                  step(r, "bedrock " + m, lambda m=m: br.converse(modelId=m, inferenceConfig={"maxTokens": 20},
                      messages=[{"role": "user", "content": [{"text": "Reply with one word: hello"}]}])["output"]["message"]["content"][0]["text"])
              print(json.dumps(r, ensure_ascii=False))
              return r
  ProbeLogs:
    Type: AWS::Logs::LogGroup
    Properties: {LogGroupName: !Sub "/aws/lambda/${ProbeFunction}", RetentionInDays: 1}
  TargetLogs:
    Type: AWS::Logs::LogGroup
    Properties: {LogGroupName: !Sub "/aws/lambda/${TargetFunction}", RetentionInDays: 1}
Outputs:
  Bucket: {Value: !Ref Bucket}
  Table: {Value: !Ref Table}
  ProbeFunction: {Value: !Ref ProbeFunction}
EOF

echo "== 1. Identity and role"
aws sts get-caller-identity --query Arn --output text
aws iam get-role --role-name "$ROLE_NAME" --query "Role.[Arn,PermissionsBoundary.PermissionsBoundaryArn]" --output text 2>&1 | tail -1
aws iam list-attached-role-policies --role-name "$ROLE_NAME" --output text 2>&1 | tail -3
aws iam list-role-policies --role-name "$ROLE_NAME" --output text 2>&1 | tail -3

echo "== 2. Tools in CloudShell"
sam --version 2>&1 | head -1
docker info 2>&1 | grep -E "Server Version|ERROR|Cannot" | head -2
df -h / /home 2>/dev/null
free -h | head -2; echo "cpus: $(nproc)"

echo "== 3. Nova inference profiles visible"
aws bedrock list-inference-profiles --query "inferenceProfileSummaries[?contains(inferenceProfileId,'nova')].inferenceProfileId" --output text 2>&1 | tr '\t' '\n' | head -20

echo "== 4. Deploy probe stack $STACK (2-3 minutes)"
if ! aws cloudformation deploy --stack-name "$STACK" --template-file "$TPL" \
      --parameter-overrides RoleName="$ROLE_NAME" Models="$MODELS" --no-fail-on-empty-changeset; then
  echo "DEPLOY FAILED. Failed resources:"
  aws cloudformation describe-stack-events --stack-name "$STACK" \
    --query "StackEvents[?contains(ResourceStatus,'FAILED')].[LogicalResourceId,ResourceStatusReason]" --output text | head -20
  echo "Run 'bash aws-role-probe.sh cleanup' before trying again."
  exit 1
fi
FN="$(out ProbeFunction)"

echo "== 5. Run probe Lambda $FN"
aws lambda invoke --function-name "$FN" --cli-read-timeout 120 /tmp/probe-out.json >/dev/null 2>&1
python3 - <<'PY'
import json
r = json.load(open("/tmp/probe-out.json"))
if "errorMessage" in r:
    print("PROBE CRASHED:", r.get("errorType"), r["errorMessage"][:400]); raise SystemExit
for k, v in r.items():
    print(("  [OK]   " if v["ok"] else "  [FAIL] ") + k + "  " + (json.dumps(v["out"], ensure_ascii=False)[:120] if v["ok"] else v["err"] + ": " + v["msg"][:220]))
PY
echo "  (s3_missing_key is expected to FAIL: 404 Not Found means ListBucket works, 403 Forbidden means it does not)"

echo "== 6. Largest Lambda memory allowed"
for mem in 3008 6144 10240; do
  if aws lambda update-function-configuration --function-name "$FN" --memory-size "$mem" >/dev/null 2>/tmp/mem.err; then
    aws lambda wait function-updated --function-name "$FN"
    aws lambda invoke --function-name "$FN" --payload '{"cpu_only": true}' --cli-binary-format raw-in-base64-out /tmp/cpu.json >/dev/null 2>&1
    echo "  [OK]   $mem MB -> $(cat /tmp/cpu.json)"
  else
    echo "  [FAIL] $mem MB: $(tail -1 /tmp/mem.err | cut -c1-200)"
  fi
done

echo "== Done. Send this whole output to Kiro, then run: bash aws-role-probe.sh cleanup"
rm -f "$TPL"
