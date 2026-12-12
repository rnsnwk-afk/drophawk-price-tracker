#!/usr/bin/env bash
# Probe the Wildberries card endpoint from THIS machine.
#
# A 403 tells you the request was refused, not that the product is missing.
# The usual causes, in the order worth ruling out:
#   1. missing browser-ish headers (Origin / Referer / Accept)
#   2. the endpoint moved to a different version path
#   3. the host itself is blocking this IP or region
#
# Run:  bash wb_probe.sh 225253369

NM="${1:-225253369}"
UA="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
COMMON="appType=1&curr=rub&dest=-1257786&spp=30&nm=${NM}"

probe() {
  local label="$1"; shift
  local code
  code=$(curl -s -o /tmp/wb_body.json -w '%{http_code}' --max-time 15 "$@")
  local size
  size=$(wc -c < /tmp/wb_body.json 2>/dev/null || echo 0)
  printf '%-42s HTTP %-4s %6s bytes' "$label" "$code" "$size"
  if [ "$code" = "200" ] && grep -q '"products"' /tmp/wb_body.json 2>/dev/null; then
    local name
    name=$(grep -o '"name":"[^"]*"' /tmp/wb_body.json | head -1)
    printf '  ✅ %s' "${name:-no name field}"
  fi
  echo
}

echo "Probing article ${NM}"
echo "-------------------------------------------------------------------"

# 1. bare request, no headers at all
probe "v2 / no headers" \
  "https://card.wb.ru/cards/v2/detail?${COMMON}"

# 2. with a browser user agent only
probe "v2 / UA only" \
  -H "User-Agent: ${UA}" \
  "https://card.wb.ru/cards/v2/detail?${COMMON}"

# 3. full browser-like header set — the most likely fix for a 403
probe "v2 / UA + Origin + Referer" \
  -H "User-Agent: ${UA}" \
  -H "Accept: */*" \
  -H "Accept-Language: ru-RU,ru;q=0.9" \
  -H "Origin: https://www.wildberries.ru" \
  -H "Referer: https://www.wildberries.ru/" \
  "https://card.wb.ru/cards/v2/detail?${COMMON}"

# 4. older path, in case v2 was retired
probe "v1 / full headers" \
  -H "User-Agent: ${UA}" \
  -H "Origin: https://www.wildberries.ru" \
  -H "Referer: https://www.wildberries.ru/" \
  "https://card.wb.ru/cards/detail?${COMMON}"

# 5. alternate host used by some of their clients
probe "u-card host / full headers" \
  -H "User-Agent: ${UA}" \
  -H "Origin: https://www.wildberries.ru" \
  -H "Referer: https://www.wildberries.ru/" \
  "https://u-card.wb.ru/cards/v2/detail?${COMMON}"

# 6. is the whole domain blocked, or just this path?
echo
echo "Reachability check:"
probe "wildberries.ru homepage" -I "https://www.wildberries.ru/"

echo
echo "-------------------------------------------------------------------"
echo "If every line is 403: the host is refusing this IP or region."
echo "  -> the vertical is not viable from here; leave WB_ENABLED empty."
echo "If one line shows 200 + a name: copy its headers/URL into"
echo "  providers/marketplace.py (_price_url and _get_session headers)."
echo "Last response body is at /tmp/wb_body.json"
