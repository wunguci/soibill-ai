#!/usr/bin/env bash
# SoiBill AWS preflight: checks that every AWS service SoiBill needs works in this account.
# Run in AWS CloudShell (or anywhere with the AWS CLI logged in):
#   bash aws-preflight.sh                 # all checks, region us-east-1
#   REGION=us-east-1 SKIP_NOVA=1 bash aws-preflight.sh
# Every resource it creates has the prefix soibill-preflight-<random> and is deleted at the end.
# Cost: a few cents at most (one Haiku call; one Nova Canvas image unless SKIP_NOVA=1).

set -u
REGION="${REGION:-us-east-1}"
HAIKU_ID="${HAIKU_ID:-us.anthropic.claude-haiku-4-5-20251001-v1:0}"
NOVA_ID="${NOVA_ID:-amazon.nova-canvas-v1:0}"
SKIP_NOVA="${SKIP_NOVA:-0}"
SUF="$(date +%s)-$RANDOM"
P="soibill-preflight-$SUF"
TMPD="$(mktemp -d)"
export AWS_DEFAULT_REGION="$REGION" AWS_PAGER=""
PASS=(); FAIL=()

check() {   # check "name" command...
  local name="$1"; shift
  local out
  if out="$("$@" 2>&1)"; then
    echo "  [OK]   $name"; PASS+=("$name")
  else
    echo "  [FAIL] $name"; echo "         $(echo "$out" | grep -v '^\s*$' | tail -n 2 | tr '\n' ' ' | cut -c1-300)"; FAIL+=("$name")
  fi
}

echo "== Account and region"
ACCOUNT="$(aws sts get-caller-identity --query Account --output text 2>/dev/null)"
echo "  account: ${ACCOUNT:-?}  region: $REGION  identity: $(aws sts get-caller-identity --query Arn --output text 2>/dev/null)"

echo "== S3 (upload bucket, heatmaps, static site)"
BUCKET="$P"
check "s3 create bucket"      aws s3api create-bucket --bucket "$BUCKET"
check "s3 put object"         bash -c "echo hi > $TMPD/x.txt && aws s3 cp $TMPD/x.txt s3://$BUCKET/x.txt"
check "s3 lifecycle 7 days"   aws s3api put-bucket-lifecycle-configuration --bucket "$BUCKET" --lifecycle-configuration '{"Rules":[{"ID":"expire7","Status":"Enabled","Filter":{"Prefix":""},"Expiration":{"Days":7}}]}'
check "s3 presigned url"      aws s3 presign "s3://$BUCKET/x.txt" --expires-in 60

echo "== DynamoDB (ledger, checks; TTL)"
TABLE="$P"
check "dynamodb create table" aws dynamodb create-table --table-name "$TABLE" --billing-mode PAY_PER_REQUEST \
  --attribute-definitions AttributeName=pk,AttributeType=S --key-schema AttributeName=pk,KeyType=HASH
check "dynamodb wait active"  aws dynamodb wait table-exists --table-name "$TABLE"
check "dynamodb TTL"          aws dynamodb update-time-to-live --table-name "$TABLE" --time-to-live-specification Enabled=true,AttributeName=expires_at
check "dynamodb put/get"      bash -c "aws dynamodb put-item --table-name $TABLE --item '{\"pk\":{\"S\":\"a\"}}' && aws dynamodb get-item --table-name $TABLE --key '{\"pk\":{\"S\":\"a\"}}'"

echo "== IAM (one role per Lambda, created by SAM)"
ROLE="$P"
cat > "$TMPD/trust.json" <<'EOF'
{"Version":"2012-10-17","Statement":[{"Effect":"Allow","Principal":{"Service":"lambda.amazonaws.com"},"Action":"sts:AssumeRole"}]}
EOF
check "iam create role"       aws iam create-role --role-name "$ROLE" --assume-role-policy-document "file://$TMPD/trust.json"
check "iam attach policy"     aws iam attach-role-policy --role-name "$ROLE" --policy-arn arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole
check "iam put inline policy" aws iam put-role-policy --role-name "$ROLE" --policy-name p --policy-document '{"Version":"2012-10-17","Statement":[{"Effect":"Allow","Action":"s3:GetObject","Resource":"arn:aws:s3:::'"$BUCKET"'/*"}]}'

echo "== Lambda (zip, Python 3.12)"
FN="$P"
cat > "$TMPD/app.py" <<'EOF'
def handler(event, context):
    return {"ok": True}
EOF
(cd "$TMPD" && zip -q fn.zip app.py)
sleep 12   # IAM role takes a few seconds to become usable
ROLE_ARN="arn:aws:iam::${ACCOUNT}:role/$ROLE"
check "lambda create (python3.12)" aws lambda create-function --function-name "$FN" --runtime python3.12 --handler app.handler \
  --role "$ROLE_ARN" --zip-file "fileb://$TMPD/fn.zip" --memory-size 512 --timeout 10
check "lambda wait active"    aws lambda wait function-active-v2 --function-name "$FN"
check "lambda invoke"         aws lambda invoke --function-name "$FN" "$TMPD/out.json"
check "lambda 6144 MB memory" aws lambda update-function-configuration --function-name "$FN" --memory-size 6144
LIMITS="$(aws lambda get-account-settings --query '[AccountLimit.ConcurrentExecutions,AccountLimit.UnreservedConcurrentExecutions]' --output text 2>/dev/null)"
echo "         lambda concurrency limit / unreserved: $LIMITS"

echo "== ECR (container image for OCR + ONNX)"
REPO="$P"
check "ecr create repository" aws ecr create-repository --repository-name "$REPO"
check "ecr login token"       aws ecr get-login-password

echo "== API Gateway HTTP API"
API_ID="$(aws apigatewayv2 create-api --name "$P" --protocol-type HTTP --query ApiId --output text 2>/dev/null)"
if [ -n "$API_ID" ] && [ "$API_ID" != "None" ]; then echo "  [OK]   apigatewayv2 create api"; PASS+=("apigatewayv2"); else echo "  [FAIL] apigatewayv2 create api"; FAIL+=("apigatewayv2"); fi

echo "== CloudFormation / SAM"
cat > "$TMPD/cfn.yaml" <<'EOF'
Resources:
  Topic:
    Type: AWS::SNS::Topic
EOF
check "cloudformation deploy stack" aws cloudformation deploy --template-file "$TMPD/cfn.yaml" --stack-name "$P"
check "cloudformation delete stack" bash -c "aws cloudformation delete-stack --stack-name $P && aws cloudformation wait stack-delete-complete --stack-name $P"
OLD="$(aws cloudformation describe-stacks --stack-name soibill-perm-test --query 'Stacks[0].StackStatus' --output text 2>/dev/null)"
[ -n "$OLD" ] && echo "         old stack soibill-perm-test: $OLD"

echo "== SNS, CloudWatch Logs, CloudFront, Budgets"
TOPIC_ARN="$(aws sns create-topic --name "$P" --query TopicArn --output text 2>/dev/null)"
if [ -n "$TOPIC_ARN" ]; then echo "  [OK]   sns create topic"; PASS+=("sns"); else echo "  [FAIL] sns create topic"; FAIL+=("sns"); fi
check "logs describe log groups" aws logs describe-log-groups --limit 1
check "cloudfront list (read)"   aws cloudfront list-distributions --max-items 1
check "budgets describe"         aws budgets describe-budgets --account-id "$ACCOUNT"

echo "== Bedrock"
check "bedrock list models"      aws bedrock list-foundation-models --query 'length(modelSummaries)'
check "bedrock Haiku 4.5 converse" aws bedrock-runtime converse --model-id "$HAIKU_ID" \
  --messages '[{"role":"user","content":[{"text":"Reply with the word ok"}]}]' --inference-config maxTokens=5
if [ "$SKIP_NOVA" = "1" ]; then
  echo "  [SKIP] bedrock Nova Canvas (SKIP_NOVA=1)"
else
  check "bedrock Nova Canvas text-to-image" aws bedrock-runtime invoke-model --model-id "$NOVA_ID" \
    --content-type application/json --accept application/json --cli-binary-format raw-in-base64-out \
    --body '{"taskType":"TEXT_IMAGE","textToImageParams":{"text":"a plain white square"},"imageGenerationConfig":{"numberOfImages":1,"width":512,"height":512}}' \
    "$TMPD/nova.json"
fi

echo "== Cleanup"
aws lambda delete-function --function-name "$FN" >/dev/null 2>&1
aws iam delete-role-policy --role-name "$ROLE" --policy-name p >/dev/null 2>&1
aws iam detach-role-policy --role-name "$ROLE" --policy-arn arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole >/dev/null 2>&1
check "iam delete role"       aws iam delete-role --role-name "$ROLE"
aws s3 rm "s3://$BUCKET" --recursive >/dev/null 2>&1
check "s3 delete bucket"      aws s3api delete-bucket --bucket "$BUCKET"
check "dynamodb delete table" aws dynamodb delete-table --table-name "$TABLE"
check "ecr delete repository" aws ecr delete-repository --repository-name "$REPO" --force
[ -n "${API_ID:-}" ] && [ "$API_ID" != "None" ] && aws apigatewayv2 delete-api --api-id "$API_ID" >/dev/null 2>&1
[ -n "${TOPIC_ARN:-}" ] && aws sns delete-topic --topic-arn "$TOPIC_ARN" >/dev/null 2>&1
aws logs delete-log-group --log-group-name "/aws/lambda/$FN" >/dev/null 2>&1
rm -rf "$TMPD"

echo
echo "== Summary: ${#PASS[@]} ok, ${#FAIL[@]} failed"
for f in "${FAIL[@]}"; do echo "  FAILED: $f"; done
echo "Leftovers (should be empty):"
aws s3api list-buckets --query "Buckets[?starts_with(Name,'soibill-preflight')].Name" --output text
aws dynamodb list-tables --query "TableNames[?starts_with(@,'soibill-preflight')]" --output text
aws iam list-roles --query "Roles[?starts_with(RoleName,'soibill-preflight')].RoleName" --output text