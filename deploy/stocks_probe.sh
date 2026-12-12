#!/usr/bin/env bash
# Probe Yahoo Finance from THIS machine.
# Run:  bash deploy/stocks_probe.sh AAPL
#
# This source is defended by three separate things, and each fails in a way
# that looks like a different problem:
#   * no browser User-Agent   -> HTTP 429 immediately, at any rate
#   * no crumb + cookie       -> HTTP 401 on quotes
#   * an Accept: json header  -> HTTP 406 on the crumb, which is plain text
# The last one is our own doing, not Yahoo's, and it cost a debugging round —
# so the probe checks it explicitly.

SYMBOLS="${1:-AAPL,MSFT,SPY}"
CURRENCY=$(printf '%s' "${STOCKS_CURRENCY:-USD}" | tr '[:lower:]' '[:upper:]')
UA="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
JAR=/tmp/yahoo_cookies.txt
BODY=/tmp/yahoo_body.json

echo "Symbols: ${SYMBOLS}  ·  ожидаемая валюта: ${CURRENCY}"
echo "--------------------------------------------------------------"

echo "1. без браузерного UA (должно быть 429)"
CODE=$(curl -s -o /dev/null -w '%{http_code}' --max-time 20 \
  "https://query1.finance.yahoo.com/v8/finance/chart/AAPL?range=1d&interval=1d")
if [ "$CODE" = "429" ]; then
  echo "   HTTP 429 — как и ожидалось, UA обязателен"
else
  echo "   HTTP ${CODE} — Yahoo пустил без UA. Обход в провайдере стал необязательным."
fi
echo

echo "2. cookie + crumb"
rm -f "$JAR"
curl -s -c "$JAR" -A "$UA" -o /dev/null --max-time 20 "https://fc.yahoo.com"
CODE=$(curl -s -b "$JAR" -c "$JAR" -A "$UA" -H 'Accept: application/json' \
  -o /dev/null -w '%{http_code}' --max-time 20 \
  "https://query1.finance.yahoo.com/v1/test/getcrumb")
echo "   с Accept: application/json -> HTTP ${CODE} $([ "$CODE" = "406" ] && echo '(наш заголовок, не блокировка)')"
CRUMB=$(curl -s -b "$JAR" -c "$JAR" -A "$UA" -H 'Accept: */*' --max-time 20 \
  "https://query1.finance.yahoo.com/v1/test/getcrumb")
if [ -z "$CRUMB" ] || [ ${#CRUMB} -gt 32 ]; then
  echo "   crumb не получен -> вертикаль работать не будет. Оставь STOCKS_ENABLED пустым."
  exit 1
fi
echo "   crumb получен: ${CRUMB}"
echo

echo "3. батч котировок"
CODE=$(curl -s -b "$JAR" -A "$UA" -o "$BODY" -w '%{http_code}' --max-time 25 \
  "https://query1.finance.yahoo.com/v7/finance/quote?symbols=${SYMBOLS}&crumb=${CRUMB}")
SIZE=$(wc -c < "$BODY" 2>/dev/null || echo 0)
printf '   HTTP %-4s %s bytes\n' "$CODE" "$SIZE"
if [ "$CODE" != "200" ]; then
  echo "   Котировки не отдаются. Оставь STOCKS_ENABLED пустым."
  exit 1
fi

python3 - "$BODY" "$CURRENCY" "$SYMBOLS" <<'PY'
import json, sys
body, wanted, asked = sys.argv[1], sys.argv[2], sys.argv[3]
payload = json.load(open(body))
results = (payload.get("quoteResponse") or {}).get("result") or []
requested = [s for s in asked.split(",") if s]
print(f"   запрошено {len(requested)}, вернулось {len(results)}")
for q in results:
    state = q.get("marketState", "?")
    print(f"     {q.get('symbol'):10} {q.get('regularMarketPrice'):>10} "
          f"{q.get('currency','?'):4} marketState={state:9} {(q.get('shortName') or '')[:24]}")
missing = [s for s in requested if s.upper() not in {q.get("symbol") for q in results}]
if missing:
    print(f"   отсутствуют: {missing} — так выглядит неизвестный тикер (не ошибка)")
foreign = sorted({q.get("currency") for q in results if q.get("currency") != wanted})
if foreign:
    print(f"   ВНИМАНИЕ: часть бумаг котируется в {foreign}, а не в {wanted}.")
    print(f"   Такие пропускаются: пересчитывать курс бот не станет, а колонки")
    print(f"   валюты у порогов нет.")
closed = {q.get("marketState") for q in results} - {"REGULAR"}
if closed:
    print(f"   Биржа сейчас не в основной сессии ({', '.join(sorted(closed))}),")
    print(f"   и цена всё равно пришла — именно поэтому закрытый рынок не считается")
    print(f"   сбоем и 'источник ослеп' по выходным не рассылается.")
PY

echo
echo "--------------------------------------------------------------"
echo "Источник неофициальный: ни документации, ни гарантий. Сломается —"
echo "выключай STOCKS_ENABLED, а не ищи обход."
