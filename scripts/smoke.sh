#!/usr/bin/env bash
# scripts/smoke.sh
# EN: End-to-end test of a running stack (docker compose up --wait), through the web tier.
# FR: Test de bout en bout d'une pile démarrée (docker compose up --wait), via le tier web.
# EN: Usage: scripts/smoke.sh [BASE_URL]   (default http://127.0.0.1:8080)
set -euo pipefail

base="${1:-http://127.0.0.1:8080}"
fails=0
pass() { printf 'PASS  %s\n' "$1"; }
fail() { printf 'FAIL  %s\n' "$1"; fails=$((fails + 1)); }
json() { python3 -c "import sys,json; d=json.load(sys.stdin); print($1)"; }

if grep -q '<title>ticket4u</title>' <<<"$(curl -fsS "${base}/")"; then pass "web serves the page"; else fail "web serves the page"; fi
if [ "$(curl -fsS "${base}/healthz")" = '{"status":"ok"}' ]; then pass "web /healthz"; else fail "web /healthz"; fi

n="$(curl -fsS "${base}/api/events" | json 'len(d)')" || n=0
if [ "${n}" -ge 1 ]; then pass "API lists ${n} events through the web proxy"; else fail "API lists events"; fi

served="$(curl -fsS -o /dev/null -D - "${base}/api/version" | tr -d '\r' | awk -F': ' 'tolower($1)=="x-served-by" {print $2}')"
if [ -n "${served}" ]; then pass "API answers with X-Served-By: ${served}"; else fail "X-Served-By header"; fi

code="$(curl -s -o /dev/null -w '%{http_code}' -X POST "${base}/api/orders" -H 'Content-Type: application/json' \
  -d '{"event_id":1,"quantity":0,"email":"a@b.c"}')"
if [ "${code}" = "422" ]; then pass "invalid order rejected (422)"; else fail "invalid order rejected (got ${code})"; fi

id="$(curl -fsS -X POST "${base}/api/orders" -H 'Content-Type: application/json' \
  -d '{"event_id":1,"quantity":2,"email":"smoke@example.com"}' | json 'd["id"]')"
status=pending
for _ in $(seq 1 20); do
  order="$(curl -fsS "${base}/api/orders/${id}")"
  status="$(printf '%s' "${order}" | json 'd["status"]')"
  [ "${status}" != "pending" ] && break
  sleep 0.5
done
tickets="$(printf '%s' "${order}" | json 'len(d["tickets"])')"
if [ "${status}" = "completed" ] && [ "${tickets}" = "2" ]; then pass "worker issued 2 tickets for order ${id:0:8}"
else fail "order ${id:0:8} completed with 2 tickets (status ${status}, ${tickets} tickets)"; fi

printf '\n%d failed\n' "${fails}"
[ "${fails}" -eq 0 ]
