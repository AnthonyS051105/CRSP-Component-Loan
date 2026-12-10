#!/usr/bin/env bash
# Pulihkan deployment CRSP Track C setelah Start Lab baru di AWS Academy Learner Lab.
#
# Kredensial lab berganti setiap sesi dan resource bisa hilang saat lab di-reset. Skrip ini membuat ulang
# resource yang hilang dan memperbarui yang masih ada. Aman dijalankan berulang.
#
# Pemakaian (dari root repository):
#   scripts/pulihkan_aws.sh kredensial   tempel blok "AWS CLI" dari AWS Details, lalu Ctrl-D
#   scripts/pulihkan_aws.sh              deploy atau pulihkan semua resource, lalu uji HTTP
#   scripts/pulihkan_aws.sh simpan       cadangkan isi tabel sebelum sesi berakhir
#   scripts/pulihkan_aws.sh status       tampilkan status resource dan uji URL
#   scripts/pulihkan_aws.sh bersihkan    hapus semua resource berbayar (minta konfirmasi)
#
# Data lokal di luar repository (izin 600):
#   ~/.config/crsp/web_access_token   kode akses pengurus, dibuat otomatis bila belum ada
#   ~/.config/crsp/function_url       URL website terakhir
#   ~/.config/crsp/backup-ddb.json    cadangan item DynamoDB dari perintah "simpan"
#   ~/.config/crsp/email_pengurus     email penerima ringkasan pengingat SNS (opsional)
set -euo pipefail

REGION="${REGION:-us-east-1}"
TABLE="lab-loan-track-c"
STACK="crsp-track-c-ddb"
API_FN="lab-loan-api-track-c"
REM_FN="lab-loan-reminder-track-c"
RULE="crsp-reminder-track-c"
TOPIC_NAME="crsp-pengingat-track-c"
# Pengganti throttling API Gateway: request di atas batas ini dijawab HTTP 429.
API_RESERVED_CONCURRENCY=10
# 256 MB memberi jatah CPU dua kali lipat dari 128 MB sehingga cold start lebih singkat.
LAMBDA_MEMORY=256
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
CONF="$HOME/.config/crsp"
TOKEN_FILE="$CONF/web_access_token"
URL_FILE="$CONF/function_url"
BACKUP_FILE="$CONF/backup-ddb.json"
EMAIL_FILE="$CONF/email_pengurus"
ZIP="$ROOT/dist/lambda-track-c.zip"

umask 077
mkdir -p "$CONF"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

ok()   { printf '  [OK]   %s\n' "$*"; }
info() { printf '\n== %s\n' "$*"; }
fail() { printf '  [GAGAL] %s\n' "$*" >&2; exit 1; }
aws_() { aws --region "$REGION" "$@"; }

# Jalankan perintah AWS. Kembalikan 0 bila sukses, 1 bila resource tidak ada,
# hentikan skrip bila error lain (misalnya AccessDenied atau kredensial habis).
cek_ada() {
  local err
  if err="$("$@" 2>&1 >/dev/null)"; then return 0; fi
  case "$err" in
    *ResourceNotFound*|*NotFound*|*does\ not\ exist*) return 1 ;;
    *) printf '%s\n' "$err" >&2; fail "perintah ditolak: $*" ;;
  esac
}

# add-permission yang mengabaikan statement yang sudah ada.
tambah_izin() {
  local err
  if err="$(aws_ lambda add-permission "$@" 2>&1 >/dev/null)"; then return 0; fi
  [[ "$err" == *ResourceConflictException* ]] && return 0
  printf '%s\n' "$err" >&2
  fail "add-permission gagal"
}

cmd_kredensial() {
  echo "Tempel blok dari Learner Lab > AWS Details > AWS CLI, lalu tekan Ctrl-D:"
  local raw; raw="$(cat)"
  mkdir -p "$HOME/.aws"
  python3 -I -c '
import re, sys
raw = sys.stdin.read()
keys = ("aws_access_key_id", "aws_secret_access_key", "aws_session_token")
vals = {k: re.search(rf"^\s*{k}\s*=\s*(\S+)", raw, re.M) for k in keys}
missing = [k for k, m in vals.items() if not m]
if missing:
    sys.exit("Blok tidak lengkap, kurang: " + ", ".join(missing))
with open(sys.argv[1], "w") as f:
    f.write("[default]\n" + "".join(f"{k}={vals[k].group(1)}\n" for k in keys))
' "$HOME/.aws/credentials" <<<"$raw"
  chmod 600 "$HOME/.aws/credentials"
  aws configure set region "$REGION"
  ok "kredensial disimpan ke ~/.aws/credentials (nilai tidak ditampilkan)"
  periksa_sesi
}

periksa_sesi() {
  info "Sesi AWS"
  ACCOUNT_ID="$(aws_ sts get-caller-identity --query Account --output text 2>/dev/null)" \
    || fail "kredensial tidak valid atau kedaluwarsa. Jalankan: scripts/pulihkan_aws.sh kredensial"
  ROLE_ARN="arn:aws:iam::${ACCOUNT_ID}:role/LabRole"
  cek_ada aws_ iam get-role --role-name LabRole || fail "LabRole tidak ditemukan"
  ok "sesi aktif, Region $REGION, role eksekusi LabRole"
}

siapkan_token() {
  if [[ ! -s "$TOKEN_FILE" ]]; then
    python3 -c 'import secrets; print(secrets.token_urlsafe(32))' > "$TOKEN_FILE"
    ok "kode akses baru dibuat di $TOKEN_FILE"
  else
    ok "memakai kode akses yang tersimpan"
  fi
  chmod 600 "$TOKEN_FILE"
}

pastikan_tabel() {
  info "DynamoDB $TABLE"
  if cek_ada aws_ dynamodb describe-table --table-name "$TABLE"; then
    ok "tabel sudah ada"
    return
  fi
  # Role login lab tidak boleh CreateTable, jadi pakai CloudFormation + LabRole.
  if cek_ada aws_ cloudformation describe-stacks --stack-name "$STACK"; then
    aws_ cloudformation delete-stack --stack-name "$STACK"
    aws_ cloudformation wait stack-delete-complete --stack-name "$STACK"
  fi
  aws_ cloudformation create-stack --stack-name "$STACK" \
    --template-body "file://$ROOT/infra/dynamodb-cloudformation.yaml" \
    --role-arn "$ROLE_ARN" >/dev/null
  aws_ cloudformation wait stack-create-complete --stack-name "$STACK" \
    || fail "stack $STACK gagal, cek tab Events di CloudFormation"
  aws_ dynamodb wait table-exists --table-name "$TABLE"
  ok "tabel dibuat lewat CloudFormation (stack $STACK)"
}

# Buat atau perbarui fungsi Lambda. Environment ditulis lewat file sementara
# berizin 600 agar kode akses tidak muncul di argumen proses.
pastikan_fungsi() {
  local fn="$1" handler="$2" timeout="$3" env_json="$4"
  info "Lambda $fn"
  printf '{"Variables": %s}' "$env_json" > "$TMP/env.json"
  if cek_ada aws_ lambda get-function-configuration --function-name "$fn"; then
    aws_ lambda update-function-code --function-name "$fn" --zip-file "fileb://$ZIP" >/dev/null
    aws_ lambda wait function-updated-v2 --function-name "$fn"
    aws_ lambda update-function-configuration --function-name "$fn" \
      --handler "$handler" --timeout "$timeout" --role "$ROLE_ARN" --memory-size "$LAMBDA_MEMORY" \
      --environment "file://$TMP/env.json" >/dev/null
    aws_ lambda wait function-updated-v2 --function-name "$fn"
    ok "kode dan konfigurasi diperbarui"
  else
    aws_ lambda create-function --function-name "$fn" --runtime python3.12 \
      --handler "$handler" --timeout "$timeout" --role "$ROLE_ARN" --memory-size "$LAMBDA_MEMORY" \
      --zip-file "fileb://$ZIP" --environment "file://$TMP/env.json" >/dev/null
    aws_ lambda wait function-active-v2 --function-name "$fn"
    ok "fungsi dibuat"
  fi
  rm -f "$TMP/env.json"
}

pastikan_function_url() {
  info "Function URL"
  if ! cek_ada aws_ lambda get-function-url-config --function-name "$API_FN"; then
    aws_ lambda create-function-url-config --function-name "$API_FN" --auth-type NONE >/dev/null
    ok "Function URL dibuat"
  fi
  # Function URL publik butuh dua statement. Tanpa yang kedua, semua request 403.
  tambah_izin --function-name "$API_FN" --statement-id FunctionURLAllowPublicAccess \
    --action lambda:InvokeFunctionUrl --principal '*' --function-url-auth-type NONE
  tambah_izin --function-name "$API_FN" --statement-id FunctionURLInvokeAllowPublicAccess \
    --action lambda:InvokeFunction --principal '*' --invoked-via-function-url
  FUNCTION_URL="$(aws_ lambda get-function-url-config --function-name "$API_FN" --query FunctionUrl --output text)"
  printf '%s\n' "$FUNCTION_URL" > "$URL_FILE"
  ok "dua izin publik terpasang"
}

batasi_concurrency() {
  aws_ lambda put-function-concurrency --function-name "$API_FN" \
    --reserved-concurrent-executions "$API_RESERVED_CONCURRENCY" >/dev/null
  ok "reserved concurrency $API_RESERVED_CONCURRENCY (kelebihan request dijawab 429)"
}

# SNS menggantikan SES yang ditolak akun lab. Ringkasan dikirim ke email pengurus.
pastikan_topic() {
  info "SNS topic $TOPIC_NAME"
  TOPIC_ARN="$(aws_ sns create-topic --name "$TOPIC_NAME" --query TopicArn --output text)"
  ok "topic siap"
  if [[ ! -s "$EMAIL_FILE" ]]; then
    echo "         belum ada email pengurus. Isi $EMAIL_FILE lalu jalankan ulang skrip ini."
    return 0
  fi
  local email status
  email="$(tr -d '[:space:]' < "$EMAIL_FILE")"
  status="$(aws_ sns list-subscriptions-by-topic --topic-arn "$TOPIC_ARN" --output text \
    --query "Subscriptions[?Endpoint=='$email'].SubscriptionArn | [0]")"
  if [[ "$status" == "None" || -z "$status" ]]; then
    aws_ sns subscribe --topic-arn "$TOPIC_ARN" --protocol email --notification-endpoint "$email" >/dev/null
    echo "         email konfirmasi dikirim ke $email. Klik 'Confirm subscription' agar ringkasan diterima."
  elif [[ "$status" == "PendingConfirmation" ]]; then
    echo "         langganan $email menunggu konfirmasi. Cek inbox atau folder spam."
  else
    ok "langganan $email aktif"
  fi
}

pastikan_rule() {
  info "EventBridge rule $RULE"
  local state="DISABLED"
  if cek_ada aws_ events describe-rule --name "$RULE"; then
    state="$(aws_ events describe-rule --name "$RULE" --query State --output text)"
  fi
  local rule_arn
  rule_arn="$(aws_ events put-rule --name "$RULE" --schedule-expression 'rate(5 minutes)' \
    --state "$state" --description 'CRSP Track C: picu Lambda Pengingat' --query RuleArn --output text)"
  local failed
  failed="$(aws_ events put-targets --rule "$RULE" --query FailedEntryCount --output text --targets \
    "[{\"Id\":\"reminder\",\"Arn\":\"arn:aws:lambda:${REGION}:${ACCOUNT_ID}:function:${REM_FN}\",\"Input\":\"{}\"}]")"
  [[ "$failed" == "0" ]] || fail "put-targets gagal ($failed entri)"
  tambah_izin --function-name "$REM_FN" --statement-id EventBridgeRuleInvoke \
    --action lambda:InvokeFunction --principal events.amazonaws.com --source-arn "$rule_arn"
  ok "rule terhubung ke $REM_FN, status $state"
  [[ "$state" == "DISABLED" ]] && echo "         aktifkan dengan: aws events enable-rule --name $RULE --region $REGION"
  return 0
}

pulihkan_data() {
  info "Data DynamoDB"
  if [[ ! -s "$BACKUP_FILE" ]]; then
    ok "tidak ada cadangan, tabel dibiarkan apa adanya"
    return
  fi
  local count
  count="$(aws_ dynamodb scan --table-name "$TABLE" --select COUNT --query Count --output text)"
  if [[ "$count" != "0" ]]; then
    ok "tabel sudah berisi $count item, cadangan tidak dipulihkan agar data baru tidak tertimpa"
    return
  fi
  python3 -I - "$BACKUP_FILE" "$TMP" "$TABLE" <<'PY'
import json, sys
src, tmp, table = sys.argv[1:]
items = json.load(open(src)).get("Items", [])
for n in range(0, len(items), 25):
    batch = [{"PutRequest": {"Item": it}} for it in items[n:n + 25]]
    json.dump({table: batch}, open(f"{tmp}/batch-{n // 25:04d}.json", "w"))
PY
  local f
  for f in "$TMP"/batch-*.json; do
    [[ -e "$f" ]] || continue
    aws_ dynamodb batch-write-item --request-items "file://$f" --query 'length(UnprocessedItems)' --output text >/dev/null
  done
  ok "cadangan dipulihkan, $(aws_ dynamodb scan --table-name "$TABLE" --select COUNT --query Count --output text) item"
}

uji_http() {
  info "Uji HTTP"
  local url="${FUNCTION_URL%/}" code path expect n
  for pair in "/:200" "/katalog:200" "/peminjaman:401"; do
    path="${pair%%:*}"; expect="${pair##*:}"
    for n in 1 2 3 4 5 6; do
      code="$(curl -s -o /dev/null -w '%{http_code}' "$url$path")"
      [[ "$code" == "$expect" ]] && break
      sleep 5
    done
    [[ "$code" == "$expect" ]] && ok "GET $path -> $code" || fail "GET $path -> $code, harapan $expect"
  done
}

cmd_deploy() {
  periksa_sesi
  info "Kemas kode"
  python3 -I "$ROOT/scripts/kemas_lambda.py" >/dev/null && ok "dist/lambda-track-c.zip"
  siapkan_token
  pastikan_tabel
  local token_json
  token_json="$(python3 -c 'import json,sys; print(json.dumps(open(sys.argv[1]).read().strip()))' "$TOKEN_FILE")"
  pastikan_fungsi "$API_FN" loan_api.handler 15 "{\"TABLE_NAME\": \"$TABLE\", \"WEB_ACCESS_TOKEN\": $token_json}"
  batasi_concurrency
  pastikan_function_url
  pastikan_topic
  pastikan_fungsi "$REM_FN" reminder_preview.handler 90 \
    "{\"TABLE_NAME\": \"$TABLE\", \"REMINDER_MODE\": \"SNS\", \"SNS_TOPIC_ARN\": \"$TOPIC_ARN\"}"
  pastikan_rule
  pulihkan_data
  uji_http
  info "Selesai"
  echo "  Website: $FUNCTION_URL"
  echo "  Kode akses pengurus ada di $TOKEN_FILE"
  echo "  Sebelum sesi habis, jalankan: scripts/pulihkan_aws.sh simpan"
}

cmd_simpan() {
  periksa_sesi
  info "Cadangkan $TABLE"
  aws_ dynamodb scan --table-name "$TABLE" --output json > "$TMP/scan.json"
  python3 -I -c 'import json,sys; d=json.load(open(sys.argv[1])); json.dump({"Items": d["Items"]}, open(sys.argv[2], "w"))' \
    "$TMP/scan.json" "$BACKUP_FILE"
  chmod 600 "$BACKUP_FILE"
  ok "$(python3 -c 'import json,sys; print(len(json.load(open(sys.argv[1]))["Items"]))' "$BACKUP_FILE") item disimpan ke $BACKUP_FILE"
}

cmd_status() {
  periksa_sesi
  info "Resource"
  cek_ada aws_ dynamodb describe-table --table-name "$TABLE" && ok "tabel $TABLE" || echo "  [ -- ] tabel $TABLE belum ada"
  for fn in "$API_FN" "$REM_FN"; do
    cek_ada aws_ lambda get-function-configuration --function-name "$fn" && ok "Lambda $fn" || echo "  [ -- ] Lambda $fn belum ada"
  done
  if cek_ada aws_ events describe-rule --name "$RULE"; then
    ok "rule $RULE, status $(aws_ events describe-rule --name "$RULE" --query State --output text)"
  else
    echo "  [ -- ] rule $RULE belum ada"
  fi
  local topic
  topic="$(aws_ sns list-topics --output text --query "Topics[?ends_with(TopicArn, ':$TOPIC_NAME')].TopicArn | [0]")"
  if [[ "$topic" != "None" && -n "$topic" ]]; then
    ok "topic $TOPIC_NAME, langganan terkonfirmasi: $(aws_ sns get-topic-attributes --topic-arn "$topic" \
      --query Attributes.SubscriptionsConfirmed --output text)"
  else
    echo "  [ -- ] topic $TOPIC_NAME belum ada"
  fi
  if cek_ada aws_ lambda get-function-url-config --function-name "$API_FN"; then
    FUNCTION_URL="$(aws_ lambda get-function-url-config --function-name "$API_FN" --query FunctionUrl --output text)"
    echo "  Website: $FUNCTION_URL"
    uji_http
  else
    echo "  [ -- ] Function URL belum ada. Jalankan: scripts/pulihkan_aws.sh"
  fi
}

cmd_bersihkan() {
  periksa_sesi
  echo "Perintah ini MENGHAPUS rule, Lambda, Function URL, topic SNS, dan tabel DynamoDB."
  echo "Jalankan 'scripts/pulihkan_aws.sh simpan' lebih dulu bila data perlu dipertahankan."
  if [[ "${2:-}" != "--ya" ]]; then
    read -r -p "Ketik HAPUS untuk melanjutkan: " jawab
    [[ "$jawab" == "HAPUS" ]] || fail "dibatalkan"
  fi
  info "Hapus resource"
  if cek_ada aws_ events describe-rule --name "$RULE"; then
    local ids
    ids="$(aws_ events list-targets-by-rule --rule "$RULE" --query 'Targets[].Id' --output text)"
    [[ -n "$ids" ]] && aws_ events remove-targets --rule "$RULE" --ids $ids >/dev/null
    aws_ events delete-rule --name "$RULE" && ok "rule $RULE dihapus"
  fi
  if cek_ada aws_ lambda get-function-url-config --function-name "$API_FN"; then
    aws_ lambda delete-function-url-config --function-name "$API_FN" && ok "Function URL dihapus"
  fi
  for fn in "$API_FN" "$REM_FN"; do
    if cek_ada aws_ lambda get-function-configuration --function-name "$fn"; then
      aws_ lambda delete-function --function-name "$fn" && ok "Lambda $fn dihapus"
    fi
  done
  local topic
  topic="$(aws_ sns list-topics --output text --query "Topics[?ends_with(TopicArn, ':$TOPIC_NAME')].TopicArn | [0]")"
  if [[ "$topic" != "None" && -n "$topic" ]]; then
    aws_ sns delete-topic --topic-arn "$topic" && ok "topic $TOPIC_NAME dihapus"
  fi
  if cek_ada aws_ cloudformation describe-stacks --stack-name "$STACK"; then
    aws_ cloudformation delete-stack --stack-name "$STACK"
    aws_ cloudformation wait stack-delete-complete --stack-name "$STACK"
    ok "stack $STACK dan tabel $TABLE dihapus"
  fi
  rm -f "$URL_FILE"
  info "Selesai. Log CloudWatch (/aws/lambda/lab-loan-*) hilang bersama Lambda atau kedaluwarsa sendiri."
}

case "${1:-deploy}" in
  deploy|"") cmd_deploy ;;
  kredensial) cmd_kredensial ;;
  simpan) cmd_simpan ;;
  status) cmd_status ;;
  bersihkan) cmd_bersihkan "$@" ;;
  -h|--help|help) sed -n '2,18p' "$0" | sed 's/^# \{0,1\}//' ;;
  *) fail "perintah tidak dikenal: $1 (pakai: kredensial, deploy, simpan, status, bersihkan)" ;;
esac
