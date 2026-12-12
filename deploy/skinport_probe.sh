#!/usr/bin/env bash
# Probe the Skinport public API from THIS machine.
# Run:  bash deploy/skinport_probe.sh
#       bash deploy/skinport_probe.sh EUR
#
# Why not Steam: steamcommunity.com/market answers HTTP 429 from this phone on
# the very first request, both /priceoverview (one item per call) and
# /search/render (100 per call). It is not a rate we can stay under — it is a
# closed door, like card.wb.ru and its 498. This probe checks the door we can
# actually walk through.
#
# The trap here is compression. Skinport serves **brotli only**: any other
# Accept-Encoding, including none at all, gets HTTP 406 with a JSON error body
# rather than a redirect or a plain response. aiohttp advertises br only when
# the `brotli` package is installed, so without that dependency the vertical
# fails with a 406 that looks like a blocked request and is not one. The probe
# checks that first because everything else depends on it.

CURRENCY="${1:-${SKINPORT_CURRENCY:-USD}}"
CURRENCY=$(printf '%s' "$CURRENCY" | tr '[:lower:]' '[:upper:]')
BODY=/tmp/skinport_body.json
URL="https://api.skinport.com/v1/items?app_id=730&tradable=0&currency=${CURRENCY}"

echo "Валюта: ${CURRENCY}"
echo "--------------------------------------------------------------"

echo "1. сжатие — главная ловушка"
for enc in "gzip, deflate" "br"; do
  CODE=$(curl -s -o /dev/null -w '%{http_code}' --max-time 25 -H "Accept-Encoding: ${enc}" "$URL")
  printf '   Accept-Encoding: %-14s -> HTTP %s\n' "$enc" "$CODE"
done
echo "   Ожидаемо: gzip -> 406, br -> 200. Если 406 приходит и на br —"
echo "   изменился API, а не сеть."
echo

echo "2. пакет brotli в venv (без него aiohttp не попросит br и получит 406)"
if .venv/bin/python -c "import brotli" 2>/dev/null; then
  echo "   brotli установлен — aiohttp договорится сам"
else
  echo "   brotli НЕ установлен -> вертикаль будет падать с 406."
  echo "   Лечится: .venv/bin/pip install Brotli   (есть в requirements.txt)"
fi
echo

echo "3. весь каталог одним запросом"
CODE=$(curl -s --compressed -o "$BODY" -w '%{http_code}' --max-time 40 "$URL")
SIZE=$(wc -c < "$BODY" 2>/dev/null || echo 0)
printf '   HTTP %-4s %s bytes распакованного JSON\n' "$CODE" "$SIZE"
if [ "$CODE" != "200" ]; then
  echo "   Каталог не отдаётся. Оставь SKINPORT_ENABLED пустым."
  exit 1
fi

python3 - "$BODY" "$CURRENCY" <<'PY'
import json, sys

items = json.load(open(sys.argv[1]))
wanted = sys.argv[2]
print(f"   предметов: {len(items)}  (это и есть батч — фильтра 'отдай только эти' у API нет)")

currencies = {i.get("currency") for i in items}
if currencies == {wanted}:
    print(f"   валюта: везде {wanted}, как и просили параметром")
else:
    print(f"   ВНИМАНИЕ: в ответе несколько валют {sorted(currencies)} —")
    print(f"   провайдер обязан пропускать всё, что не {wanted}.")

priced = [i for i in items if isinstance(i.get("min_price"), (int, float))]
empty = len(items) - len(priced)
print(f"   с ценой: {len(priced)}   без цены: {empty}")
print("   Без цены — это quantity=0, то есть лотов на площадке сейчас нет.")
print("   Такие обязаны приходить ОТСУТСТВУЮЩИМ ключом, а не нулём, и ни в коем")
print("   случае не подменяться на suggested_price: это оценка площадки, а не")
print("   цена, по которой можно купить.")

for sample in ("AK-47 | Redline (Field-Tested)", "AWP | Asiimov (Field-Tested)"):
    hit = next((i for i in items if i["market_hash_name"] == sample), None)
    if hit:
        print(f"     {sample:44} {hit['min_price']} {hit['currency']}  лотов={hit.get('quantity')}")

variants = [i["market_hash_name"] for i in items if "Redline" in i["market_hash_name"]]
print(f"   вариантов с 'Redline': {len(variants)} — износ и StatTrak дают отдельный")
print("   актив каждому, поэтому выбор кандидатов здесь обязателен, а не опция.")
PY

echo
echo "--------------------------------------------------------------"
echo "Лимит запросов у API — 8 за 5 минут. Часовой снапшот укладывается с"
echo "запасом в сто раз, но выборка весит ~1 МБ сжатого: это единственная"
echo "вертикаль, которая меряется мегабайтами, и интервал ниже часа на"
echo "телефонном трафике не окупается."
echo "И это цена SKINPORT, а не Steam. Так вертикаль и называется."
