#!/usr/bin/env bash
# Probe the GOG endpoints this bot depends on, from THIS machine.
# Run:  bash deploy/gog_probe.sh "Cyberpunk 2077"
#       GOG_CC=pl GOG_CURRENCY=PLN bash deploy/gog_probe.sh   # another region
#
# What this is really checking is the region/currency PAIR. GOG sells the same
# product in several currencies at once, the bot has to pick exactly one, and a
# pair GOG does not support fails in two different shapes — neither of which is
# a connection error.

TERM_RAW="${1:-Cyberpunk 2077}"
# Same default as the bot: GOG follows STEAM_CC unless told otherwise.
CC=$(printf '%s' "${GOG_CC:-${STEAM_CC:-us}}" | tr '[:lower:]' '[:upper:]')
CURRENCY=$(printf '%s' "${GOG_CURRENCY:-USD}" | tr '[:lower:]' '[:upper:]')
LOCALE_="${GOG_LOCALE:-en-US}"

# Cyberpunk 2077 (the pack). Paid, released, sold in every GOG region.
PROBE_ID=2093619782

BODY=/tmp/gog_body.json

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

echo "Term: ${TERM_RAW}  ·  cc=${CC}  currency=${CURRENCY}  locale=${LOCALE_}"
echo "--------------------------------------------------------------"

probe "catalog (name lookup + price)" \
  --data-urlencode "query=like:${TERM_RAW}" \
  --data-urlencode "limit=5" \
  --data-urlencode "order=desc:score" \
  --data-urlencode "productType=in:game,pack,dlc" \
  --data-urlencode "page=1" \
  --data-urlencode "countryCode=${CC}" \
  --data-urlencode "locale=${LOCALE_}" \
  --data-urlencode "currencyCode=${CURRENCY}" \
  "https://catalog.gog.com/v1/catalog"

# The catalogue does NOT reject a currency it dislikes — it quietly prices
# everything in USD and returns 200. So read the currency it actually used
# rather than the one that was asked for.
CAT_CURRENCY=$(grep -o '"currency":"[A-Z]*"' "$BODY" | head -1 | cut -d'"' -f4)
if [ -z "$CAT_CURRENCY" ]; then
  echo "  -> catalogue returned no priced product for that term"
elif [ "$CAT_CURRENCY" = "$CURRENCY" ]; then
  echo "  -> catalogue priced in ${CAT_CURRENCY}, as asked"
else
  echo "  -> catalogue IGNORED currencyCode=${CURRENCY} and priced in ${CAT_CURRENCY}."
  echo "     GOG does not sell in ${CURRENCY} from ${CC}. Prices would be picked up"
  echo "     in the wrong currency if the provider trusted this."
fi
echo

probe "prices (batch by id)" \
  --data-urlencode "ids=${PROBE_ID}" \
  --data-urlencode "countryCode=${CC}" \
  --data-urlencode "currency=${CURRENCY}" \
  "https://api.gog.com/products/prices"

# This endpoint is the honest one: an unsupported pair is HTTP 400 and the body
# names the problem ("Currency PLN is not supported in US"). The catalogue check
# above is the one that needs care, because it answers 200 either way.
if grep -q '"finalPrice"' "$BODY"; then
  PRICE=$(grep -o '"finalPrice":"[^"]*"' "$BODY" | head -1 | cut -d'"' -f4)
  PRICES_OK=1
  echo "  -> prices OK: ${PRICE} for id ${PROBE_ID}"
elif grep -q '"message"' "$BODY"; then
  PRICES_OK=0
  echo "  -> $(grep -o '"message":"[^"]*"' "$BODY" | cut -d'"' -f4)"
else
  PRICES_OK=0
  echo "  -> no prices and no message — endpoint shape changed?"
fi
echo

probe "product (title by id)" \
  "https://api.gog.com/products/${PROBE_ID}"

echo "--------------------------------------------------------------"
if [ "$PRICES_OK" = "1" ] && [ "$CAT_CURRENCY" = "$CURRENCY" ]; then
  echo "GOG_CC=${CC} with GOG_CURRENCY=${CURRENCY} is usable."
  echo "Every threshold this vertical stores is in ${CURRENCY} and the trackers"
  echo "table has no currency column, so changing either value later re-prices"
  echo "trackers that already exist."
else
  echo "GOG_CC=${CC} with GOG_CURRENCY=${CURRENCY} is NOT usable as a pair."
  echo "Pick a currency GOG sells in from ${CC} (USD works from most regions),"
  echo "or leave GOG_ENABLED empty."
fi
