#!/usr/bin/env bash
# Probe the Moscow Exchange ISS API from THIS machine.
# Run:  bash deploy/moex_probe.sh
#       bash deploy/moex_probe.sh SBER,GAZP,LKOH
#
# Unlike Yahoo, this source is documented and needs no key, no browser
# User-Agent and no crumb. So the probe asks different questions:
#
#   1. Does iss.moex.com answer AT ALL from this phone? cbr.ru does not —
#      its TLS handshake dies here — and that is why the rouble comes off a
#      third-party mirror. If MOEX does the same, there is no mirror to fall
#      back to and the vertical simply cannot ship.
#   2. Does ONE request really return the whole board? That is the entire
#      reason to prefer this source: batching is a contract in base.py, not
#      an optimisation.
#   3. Is LAST still populated when the session is closed? This is the trap.
#      MOEX nulls LAST out of hours, and a null read as "missing" would make
#      PriceWorker mark every share as individually broken every evening and
#      all weekend — the exact false alarm that CLAUDE.md forbids.
#   4. Is everything quoted in roubles? `trackers.threshold` is a bare REAL
#      with no currency column, so a USD-quoted line compared against a RUB
#      threshold is wrong silently and forever.

SYMBOLS="${1:-SBER,GAZP,LKOH,YDEX,T}"
BOARD="${MOEX_BOARD:-TQBR}"
BODY=/tmp/moex_body.json
HOST="https://iss.moex.com"

echo "Board: ${BOARD}  ·  проверяем: ${SYMBOLS}"
echo "--------------------------------------------------------------"

echo "1. доступность iss.moex.com (главный вопрос: TLS с этого телефона)"
CODE=$(curl -s -o /dev/null -w '%{http_code}' --max-time 20 "${HOST}/iss.json" 2>/dev/null)
if [ "$CODE" != "200" ]; then
  echo "   HTTP ${CODE:-000} — не отвечает."
  echo "   Так же ведёт себя cbr.ru, но там спасло зеркало. Здесь зеркала нет:"
  echo "   оставь MOEX_ENABLED пустым, вертикаль не заработает."
  exit 1
fi
echo "   HTTP 200 — хост доступен, ключ и User-Agent не понадобились"
echo

echo "2. весь борд ${BOARD} одним запросом"
URL="${HOST}/iss/engines/stock/markets/shares/boards/${BOARD}/securities.json"
URL="${URL}?iss.meta=off&securities.columns=SECID,SHORTNAME,PREVPRICE,CURRENCYID"
URL="${URL}&marketdata.columns=SECID,LAST,LCLOSEPRICE,MARKETPRICETODAY,UPDATETIME"
CODE=$(curl -s -o "$BODY" -w '%{http_code}' --max-time 30 "$URL")
SIZE=$(wc -c < "$BODY" 2>/dev/null || echo 0)
printf '   HTTP %-4s %s bytes\n' "$CODE" "$SIZE"
if [ "$CODE" != "200" ]; then
  echo "   Борд не отдаётся. Оставь MOEX_ENABLED пустым."
  exit 1
fi

python3 - "$BODY" "$SYMBOLS" <<'PY'
import json, sys

body, asked = sys.argv[1], sys.argv[2]
payload = json.load(open(body))


def rows(block):
    cols = payload[block]["columns"]
    return [dict(zip(cols, r)) for r in payload[block]["data"]]


secs = rows("securities")
md = {r["SECID"]: r for r in rows("marketdata")}
print(f"   бумаг в одной выдаче: {len(secs)}  (это и есть батч — один запрос на всё)")

foreign = sorted({s.get("CURRENCYID") for s in secs} - {"SUR", "RUB", None})
if foreign:
    print(f"   ВНИМАНИЕ: не только рубли — встречается {foreign}.")
    print("   Такие бумаги провайдер обязан ПРОПУСКАТЬ: колонки валюты у порога нет.")
else:
    print("   валюта: везде SUR/RUB — рублёвый борд, как и ожидалось")

live = sum(1 for r in md.values() if r.get("LAST") is not None)
print(f"   LAST заполнен у {live} из {len(md)}")
if live == 0:
    print("   Сессия закрыта: LAST везде null. ЭТО НЕ ПОЛОМКА ИСТОЧНИКА.")
    print("   Провайдер обязан откатываться на LCLOSEPRICE/PREVPRICE, иначе бот")
    print("   каждый вечер и все выходные будет писать, что источник ослеп.")
elif live < len(md) / 2:
    print("   Больше половины без LAST — неликвид или предторговый период.")
    print("   Откат на LCLOSEPRICE/PREVPRICE обязателен по той же причине.")

print()
print("   запрошенные тикеры:")
wanted = [s.strip().upper() for s in asked.split(",") if s.strip()]
by_id = {s["SECID"]: s for s in secs}
for sid in wanted:
    sec = by_id.get(sid)
    if not sec:
        print(f"     {sid:8} — нет на борде {payload['securities']['data'] and ''}(неизвестный тикер, не ошибка)")
        continue
    m = md.get(sid, {})
    price = m.get("LAST") or m.get("LCLOSEPRICE") or sec.get("PREVPRICE")
    src = "LAST" if m.get("LAST") else ("LCLOSEPRICE" if m.get("LCLOSEPRICE") else "PREVPRICE")
    print(f"     {sid:8} {str(price):>10} RUB  из {src:12} "
          f"обновлено {m.get('UPDATETIME') or '?':8} {(sec.get('SHORTNAME') or '')[:20]}")
PY

echo
echo "3. поиск по названию (нужен для resolve())"
CODE=$(curl -s -o /tmp/moex_search.json -w '%{http_code}' --max-time 20 \
  "${HOST}/iss/securities.json?q=сбер&iss.meta=off&securities.columns=secid,name,is_trading,primary_boardid&limit=5")
printf '   HTTP %-4s\n' "$CODE"
if [ "$CODE" = "200" ]; then
  python3 - <<'PY'
import json
p = json.load(open('/tmp/moex_search.json'))
cols = p["securities"]["columns"]
found = [dict(zip(cols, r)) for r in p["securities"]["data"]]
print(f"   найдено по 'сбер': {len(found)}")
for f in found[:5]:
    print(f"     {str(f.get('secid')):10} board={str(f.get('primary_boardid')):8} "
          f"торгуется={f.get('is_trading')}  {str(f.get('name'))[:34]}")
if not found:
    print("   Поиск по-русски не сработал — resolve() придётся строить на списке борда.")
PY
fi

echo
echo "--------------------------------------------------------------"
echo "Источник документированный и без ключа — в отличие от Yahoo и Epic его"
echo "не надо выключать при первом же сбое. Но фиксация валюты обязательна:"
echo "берём только SUR/RUB, остальное пропускаем."
