#!/usr/bin/env bash
# Probe the central-bank rate feeds from THIS machine.
# Run:  bash deploy/currency_probe.sh
#
# Three questions, in order of how badly each one bites:
#   1. Does the Bank of Russia's OWN host answer? (It does not, from here.)
#   2. Does the mirror we depend on instead answer, and how stale is it?
#   3. Does each feed still quote per nominal the way the parser assumes?

echo "=== 1. cbr.ru — первоисточник ==="
CODE=$(curl -s -o /tmp/cbr_direct.xml -w '%{http_code}' --max-time 20 \
  "https://www.cbr.ru/scripts/XML_daily.asp" 2>/dev/null)
if [ "$CODE" = "200" ]; then
  echo "  HTTP 200 — первоисточник доступен."
  echo "  Это ЛУЧШЕ зеркала: можно уйти с cbr-xml-daily.ru и убрать зависимость"
  echo "  от чужого сервера. Формат другой (XML, запятая в Value) — парсер"
  echo "  providers/currency.py::_parse_cbr рассчитан на JSON зеркала."
else
  echo "  HTTP ${CODE:-000} — недоступен (обычно обрыв TLS на этом устройстве)."
  echo "  Поэтому рубль берётся с зеркала. Это не выбор, а единственный вариант."
fi
echo

echo "=== 2. cbr-xml-daily.ru — зеркало, которое реально используется ==="
CODE=$(curl -s -o /tmp/cbr.json -w '%{http_code}' --max-time 20 \
  "https://www.cbr-xml-daily.ru/daily_json.js")
SIZE=$(wc -c < /tmp/cbr.json 2>/dev/null || echo 0)
printf '  HTTP %-4s %s bytes\n' "$CODE" "$SIZE"
if [ "$CODE" = "200" ]; then
  python3 - <<'PY'
import json, datetime
d = json.load(open('/tmp/cbr.json'))
valute = d.get('Valute') or {}
print(f"  курс на: {d.get('Date')}   выгрузка: {d.get('Timestamp')}")
print(f"  валют в списке: {len(valute)}")
try:
    published = datetime.datetime.fromisoformat(d['Date'])
    age = (datetime.datetime.now(published.tzinfo) - published).days
    if age > 4:
        print(f"  ВНИМАНИЕ: фиксингу {age} дней. Зеркало отстало или замерло.")
except Exception:
    pass
for code in ('USD', 'JPY'):
    v = valute.get(code) or {}
    per_unit = v.get('Value', 0) / (v.get('Nominal') or 1)
    print(f"  {code}: Value={v.get('Value')} Nominal={v.get('Nominal')} -> за 1 ед. {per_unit:.4f} RUB")
if (valute.get('JPY') or {}).get('Nominal') == 1:
    print("  ВНИМАНИЕ: JPY с номиналом 1 — раньше был 100. Проверь деление в парсере.")
PY
else
  echo "  Зеркало недоступно -> вертикаль cbr работать не будет."
fi
echo

echo "=== 3. nationalbank.kz — первоисточник, без посредников ==="
CODE=$(curl -s -o /tmp/nbk.xml -w '%{http_code}' --max-time 20 \
  "https://nationalbank.kz/rss/rates_all.xml")
SIZE=$(wc -c < /tmp/nbk.xml 2>/dev/null || echo 0)
printf '  HTTP %-4s %s bytes\n' "$CODE" "$SIZE"
if [ "$CODE" = "200" ]; then
  python3 - <<'PY'
import xml.etree.ElementTree as ET
root = ET.parse('/tmp/nbk.xml').getroot()
items = list(root.iter('item'))
print(f"  позиций: {len(items)}")
dates = {(i.findtext('pubDate') or '').strip() for i in items}
print(f"  дата фиксинга: {', '.join(sorted(dates)) or '?'}")
for item in items:
    code = (item.findtext('title') or '').strip()
    if code in ('USD', 'AMD'):
        raw = (item.findtext('description') or '').strip()
        quant = (item.findtext('quant') or '1').strip()
        print(f"  {code}: {raw} за {quant} -> за 1 ед. {float(raw)/float(quant):.4f} KZT")
PY
else
  echo "  Недоступен -> вертикаль nbk работать не будет."
fi

echo
echo "--------------------------------------------------------------"
echo "Помни, что это СУТОЧНЫЙ фиксинг, а не биржевой курс: число меняется раз"
echo "в день. CURRENCY_FETCH_INTERVAL=3600 — это уже с запасом, уменьшать его"
echo "смысла нет. Разница тарифов на этой вертикали не значит ничего: премиум"
echo "здесь даёт больше валют одновременно, а не более частую проверку."
