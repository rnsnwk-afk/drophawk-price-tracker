#!/usr/bin/env bash
# Probe candidate sources for Telegram NFT gift FLOOR prices, from THIS machine.
# Run:  bash deploy/gifts_probe.sh
#
# What this answers: which sources are reachable and return JSON with a price.
# What it does NOT answer, and what you must check by hand before wiring
# anything into providers/gifts.py:
#
#   Is the number the collection FLOOR — the cheapest live listing — or is it
#   last sale, average, or one arbitrary listing? Those are four different
#   numbers, and alerting on the wrong one is worse than not alerting at all.
#
# Read the status codes, not just the successes:
#   000  the host does not resolve from here
#   401  the endpoint exists but wants a token — it is a Mini App API, not a
#        public one, and the token is per-user
#   403  an anti-bot wall (Cloudflare / CloudFront), not a missing key
#   405  the path exists but wants another method — check `allow:`
#   200  reachable; now go verify the number actually means "floor"
#
# Every candidate here is undocumented or not meant for third-party use, which
# is exactly why GIFTS_API_BASE ships blank. One request each, no retries.

TIMEOUT=12
BODY=/tmp/gift_body.json
UA='Mozilla/5.0 (probe; price-tracker)'

usable=0

probe() {
  local label="$1" method="$2" url="$3" data="$4"
  local code size
  # curl leaves no file behind when it cannot connect at all, and then `wc`
  # errors instead of reporting the real finding. Start from a known-empty file
  # so a connection failure reads honestly as 0 bytes.
  : > "$BODY"
  if [ "$method" = "POST" ]; then
    code=$(curl -s -o "$BODY" -w '%{http_code}' --max-time "$TIMEOUT" \
      -H 'Content-Type: application/json' -H 'Accept: application/json' \
      -H "User-Agent: $UA" -X POST -d "$data" "$url" 2>/dev/null)
  else
    code=$(curl -s -o "$BODY" -w '%{http_code}' --max-time "$TIMEOUT" \
      -H 'Accept: application/json' -H "User-Agent: $UA" "$url" 2>/dev/null)
  fi
  size=$(wc -c < "$BODY" 2>/dev/null || echo 0)

  printf '  %-4s HTTP %-4s %7s b  %s\n' "$method" "${code:-000}" "$size" "$label"

  case "$code" in
    000) echo "         -> host unreachable / DNS failure" ;;
    401) echo "         -> exists but needs a token: Mini App API, not public" ;;
    403) head -c 400 "$BODY" | grep -qiE 'cloudflare|just a moment|cloudfront|could not be satisfied' \
           && echo "         -> anti-bot wall, not a missing key" \
           || echo "         -> forbidden" ;;
    405) echo "         -> path exists, wrong method. allow: $(curl -s -I --max-time 8 "$url" 2>/dev/null | grep -i '^allow:' | tr -d '\r' | cut -d' ' -f2-)" ;;
    200)
      if head -c 1 "$BODY" | grep -qE '[{[]'; then
        echo "         JSON: $(head -c 150 "$BODY" | tr -d '\n')"
        local keys
        keys=$(grep -oiE '"[a-z_]*(floor|min_?price|price)[a-z_]*"' "$BODY" | sort -u | tr '\n' ' ')
        if [ -n "$keys" ]; then
          usable=$((usable + 1))
          echo "         -> price-ish keys: $keys"
        else
          echo "         -> NO price or floor field anywhere in the payload"
        fi
      else
        echo "         -> 200 but not JSON (HTML page)"
      fi
      ;;
  esac
}

echo "Telegram NFT gift floor-price sources"
echo "======================================================================"
echo
echo "--- Does the host even resolve? --------------------------------------"
for h in portals-market.com gifts.tonnel.network gifts2.tonnel.network \
         rest.tonnelgift.com api.tgmrkt.io api.getgems.io tonapi.io toncenter.com; do
  ip=$(getent hosts "$h" 2>/dev/null | head -1 | awk '{print $1}')
  printf '  %-24s %s\n' "$h" "${ip:-DOES NOT RESOLVE}"
done
echo

echo "--- Portals ----------------------------------------------------------"
probe "portals-market.com/api/collections" GET "https://portals-market.com/api/collections"
echo

echo "--- Tonnel -----------------------------------------------------------"
probe "gifts.tonnel.network/api/pageGifts" GET "https://gifts.tonnel.network/api/pageGifts"
probe "gifts2.tonnel.network/api/pageGifts" POST "https://gifts2.tonnel.network/api/pageGifts" \
      '{"page":1,"limit":1}'
echo

echo "--- MRKT -------------------------------------------------------------"
probe "api.tgmrkt.io/api/v1/gifts (GET)"  GET  "https://api.tgmrkt.io/api/v1/gifts"
probe "api.tgmrkt.io/api/v1/gifts (POST)" POST "https://api.tgmrkt.io/api/v1/gifts" '{"count":1}'
echo

echo "--- Getgems ----------------------------------------------------------"
probe "api.getgems.io/graphql" POST "https://api.getgems.io/graphql" '{"query":"{__typename}"}'
echo

echo "--- Public TON indexers (chain state, not listings) -------------------"
probe "tonapi.io nft collections"    GET "https://tonapi.io/v2/nfts/collections?limit=3"
probe "toncenter.com nft collections" GET "https://toncenter.com/api/v3/nft/collections?limit=3"
echo

echo "======================================================================"
echo "Sources returning JSON that contains any price field: $usable"
echo
echo "Note on the indexers: they answer 200 with clean JSON, and they are the"
echo "wrong shape anyway. A floor price is the cheapest LIVE LISTING, which is"
echo "marketplace state; tonapi and toncenter index the chain, so no amount of"
echo "parsing gets a floor out of them."
echo
echo "If nothing above is both reachable AND carries a verified floor, leave"
echo "GIFTS_API_BASE empty. The vertical stays off, which is the documented"
echo "default in CLAUDE.md - shipping a vertical that reports wrong prices is"
echo "worse than shipping one vertical fewer."
