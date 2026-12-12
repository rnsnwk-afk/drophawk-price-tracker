#!/usr/bin/env bash
# Probe the Epic Games Store GraphQL endpoint from THIS machine.
# Run:  bash deploy/epic_probe.sh "Alan Wake 2"
#       EPIC_CC=pl EPIC_CURRENCY=PLN bash deploy/epic_probe.sh
#
# Unlike the Steam and GOG probes, the first question here is not "does the
# region work" but "does Cloudflare still let this client in at all". The
# endpoint is undocumented and the only thing separating a JSON answer from a
# challenge page is the User-Agent, so this script checks both ways round.

TERM_RAW="${1:-Alan Wake 2}"
CC=$(printf '%s' "${EPIC_CC:-${STEAM_CC:-us}}" | tr '[:lower:]' '[:upper:]')
CURRENCY=$(printf '%s' "${EPIC_CURRENCY:-USD}" | tr '[:lower:]' '[:upper:]')
LOCALE_="${EPIC_LOCALE:-en-US}"

UA="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
URL="https://store.epicgames.com/graphql"
BODY=/tmp/epic_body.json

QUERY='query($k:String!,$c:String!,$l:String!,$n:Int!){Catalog{searchStore(keywords:$k,country:$c,locale:$l,count:$n){elements{title id namespace offerType price(country:$c){totalPrice{discountPrice originalPrice currencyCode}}}}}}'

payload() {
  printf '{"query":%s,"variables":{"k":%s,"c":"%s","l":"%s","n":5}}' \
    "$(printf '%s' "$QUERY" | python3 -c 'import json,sys;print(json.dumps(sys.stdin.read()))')" \
    "$(printf '%s' "$TERM_RAW" | python3 -c 'import json,sys;print(json.dumps(sys.stdin.read()))')" \
    "$CC" "$LOCALE_"
}

echo "Term: ${TERM_RAW}  ·  cc=${CC}  currency=${CURRENCY}  locale=${LOCALE_}"
echo "--------------------------------------------------------------"

# 1. Without a browser UA. Expected to FAIL — if this one succeeds, the
#    User-Agent workaround in the provider is no longer load-bearing.
CODE=$(curl -s -o "$BODY" -w '%{http_code}' --max-time 20 -X POST "$URL" \
  -H 'Content-Type: application/json' --data "$(payload)")
printf '%-38s HTTP %s\n' "POST without browser UA" "$CODE"
if [ "$CODE" = "200" ]; then
  echo "  -> got through WITHOUT the UA header. Cloudflare is not gating this"
  echo "     endpoint right now; the provider's UA is harmless either way."
else
  echo "  -> blocked, as expected (this is the Cloudflare challenge)"
fi
echo

# 2. With one. This is exactly what providers/epic.py sends.
CODE=$(curl -s -o "$BODY" -w '%{http_code}' --max-time 20 -X POST "$URL" \
  -H 'Content-Type: application/json' -A "$UA" --data "$(payload)")
SIZE=$(wc -c < "$BODY" 2>/dev/null || echo 0)
printf '%-38s HTTP %-4s %7s bytes\n' "POST with browser UA" "$CODE" "$SIZE"

if [ "$CODE" != "200" ]; then
  echo "  -> Epic is refusing this client. Leave EPIC_ENABLED empty."
  echo "     Do NOT go looking for a way around it — see providers/epic.py."
  exit 1
fi

python3 - "$BODY" "$CURRENCY" <<'PY'
import json, sys

body, wanted = sys.argv[1], sys.argv[2]
with open(body) as fh:
    payload = json.load(fh)

if payload.get("errors"):
    print("  -> GraphQL errors:", payload["errors"][0].get("message"))

elements = (((payload.get("data") or {}).get("Catalog") or {})
            .get("searchStore") or {}).get("elements") or []
if not elements:
    print("  -> search returned nothing for that term")
    raise SystemExit(1)

seen = set()
for element in elements:
    total = (element.get("price") or {}).get("totalPrice") or {}
    code = total.get("currencyCode") or "?"
    seen.add(code)
    price = total.get("discountPrice")
    shown = f"{price/100:.2f} {code}" if isinstance(price, (int, float)) and price > 0 else "no price"
    print(f"     {element.get('offerType','?'):10} {(element.get('title') or '?')[:38]:40} {shown}")
    print(f"                asset id: {element.get('namespace')}:{element.get('id')}")

print()
if wanted in seen:
    print(f"  -> prices arrive in {wanted}, as configured")
else:
    print(f"  -> Epic priced these in {sorted(seen)}, NOT the configured {wanted}.")
    print(f"     The provider drops mismatched prices rather than converting them,")
    print(f"     so every fetch would come back empty. Fix EPIC_CURRENCY.")
PY

echo
echo "--------------------------------------------------------------"
echo "Batching note: Epic caps a request at 5 aliased queries (a 6th is HTTP"
echo "500), so BATCH_SIZE in the provider is 5 and cannot be raised. Keep"
echo "EPIC_FETCH_INTERVAL in the minutes."
