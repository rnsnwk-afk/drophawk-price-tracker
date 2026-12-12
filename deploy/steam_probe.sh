#!/usr/bin/env bash
# Probe the Steam endpoints this bot depends on, from THIS machine.
# Run:  bash deploy/steam_probe.sh "Cyberpunk 2077"
#       STEAM_CC=ru bash deploy/steam_probe.sh      # compare another region

TERM_RAW="${1:-Cyberpunk 2077}"
CC="${STEAM_CC:-us}"
LANG_="${STEAM_LANG:-english}"

# Cyberpunk 2077: paid, released, sold nearly everywhere. A region that will
# not price THIS will not price most of the catalogue.
PROBE_APPID=1091500

BODY=/tmp/steam_body.json

probe() {
  local label="$1"; shift
  local code size
  code=$(curl -s -o "$BODY" -w '%{http_code}' --max-time 15 -G "$@")
  size=$(wc -c < "$BODY" 2>/dev/null || echo 0)
  printf '%-38s HTTP %-4s %7s bytes' "$label" "$code" "$size"
  if [ "$code" = "200" ]; then
    head -c 160 "$BODY" | tr -d '\n' | sed 's/^/  /'
  fi
  echo; echo
}

echo "Term: ${TERM_RAW}  ·  cc=${CC}  l=${LANG_}"
echo "--------------------------------------------------------------"

probe "storesearch (name lookup)" \
  --data-urlencode "term=${TERM_RAW}" \
  --data-urlencode "cc=${CC}" \
  --data-urlencode "l=${LANG_}" \
  "https://store.steampowered.com/api/storesearch/"

probe "community search (fallback)" \
  "https://steamcommunity.com/actions/SearchApps/$(printf '%s' "${TERM_RAW}" | sed 's/ /%20/g')"

probe "appdetails (price by id)" \
  --data-urlencode "appids=${PROBE_APPID}" \
  --data-urlencode "cc=${CC}" \
  --data-urlencode "l=${LANG_}" \
  "https://store.steampowered.com/api/appdetails"

# HTTP 200 is NOT enough here. A region that does not sell the game answers
# 200 with {"<appid>":{"success":false}} — 29 bytes, no error, nothing that a
# status-code check would flag. That is exactly how cc=ru looked healthy while
# the bot reported "game not found" for everything. Read the body.
if grep -q '"success":true' "$BODY"; then
  APPDETAILS_OK=1
  CURRENCY=$(grep -o '"currency":"[A-Z]*"' "$BODY" | head -1 | cut -d'"' -f4)
  echo "  -> appdetails success:true, currency=${CURRENCY:-?}"
elif grep -q '"success":false' "$BODY"; then
  APPDETAILS_OK=0
  echo "  -> appdetails success:FALSE — cc=${CC} does not price appid ${PROBE_APPID}"
else
  APPDETAILS_OK=0
  echo "  -> appdetails gave no success flag — endpoint shape changed?"
fi
echo

probe "featuredcategories (digest)" \
  --data-urlencode "cc=${CC}" \
  --data-urlencode "l=${LANG_}" \
  "https://store.steampowered.com/api/featuredcategories"

echo "--------------------------------------------------------------"
if [ "$APPDETAILS_OK" = "1" ]; then
  echo "cc=${CC} usable. Set STEAM_CC=${CC} — prices land in ${CURRENCY:-its currency}"
  echo "for EVERY user, so changing it later re-denominates existing thresholds."
else
  echo "cc=${CC} NOT usable: searches may find the game, but no price comes back,"
  echo "so resolve() returns None and the user sees 'not found'. Try STEAM_CC=us."
fi
echo "All four non-200 -> Steam unreachable from here; leave STEAM_ENABLED empty."
