<p align="center">
  <a id="top"></a>
  <picture>
    <source media="(max-width: 576px) and (prefers-color-scheme: light)" srcset="docs/readme/compact-light.svg">
    <source media="(max-width: 576px)" srcset="docs/readme/compact.svg">
    <source media="(prefers-color-scheme: light)" srcset="docs/readme/cover-light.svg">
    <img src="docs/readme/cover.svg" alt="DropHawk · Price Tracker — Уведомления о ценах" width="100%">
  </picture>
</p>

<p align="center">
  <a href="#start"><img src="docs/readme/start-gold.svg" alt="Запуск" width="112"></a> &nbsp;
  <a href="https://github.com/rnsnwk-afk/drophawk-price-tracker/archive/refs/heads/main.zip"><img src="docs/readme/zip.svg" alt="Скачать ZIP" width="147"></a> &nbsp;
  <a href="https://rnsnwk-afk.github.io/drophawk-price-tracker/"><img src="docs/showcase/site.svg" alt="Обзор" width="115"></a>
</p>

<p align="center"><strong>Бот-уведомления, когда цена крипты или NFT пересекает твой порог</strong></p>

<p align="center">
  <img src="https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white" alt="Python">
  <img src="https://img.shields.io/badge/aiogram-3.x-2CA5E0?logo=telegram&logoColor=white" alt="aiogram 3">
  <img src="https://img.shields.io/badge/aiohttp-2C5BB4?logo=aiohttp&logoColor=white" alt="aiohttp">
  <img src="https://img.shields.io/badge/SQLite-003B57?logo=sqlite&logoColor=white" alt="SQLite">
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-View_and_Reference-lightgrey" alt="View and Reference License"></a>
</p>

<p align="center">
  <a href="#stats">Статистика</a> · <a href="https://github.com/rnsnwk-afk/drophawk-price-tracker/discussions">Обсуждения</a> · <a href="https://github.com/rnsnwk-afk/drophawk-price-tracker/releases">Релизы</a>
</p>

<p align="center">
  <a href="https://rnsnwk-afk.github.io/drophawk-price-tracker/#flow"><picture><source media="(prefers-color-scheme: light)" srcset="docs/showcase/demo-light.svg"><img src="docs/showcase/demo.svg" alt="Актив → Порог цены → Оповещение" width="100%"></picture></a>
</p>

## <a><img src="docs/readme/chart.svg" width="35" alt="" align="absmiddle"></a>О проекте

Telegram-бот, который следит за ценой и пишет пользователю, когда она пересекает
заданный им порог. Фаза 1: криптовалюта (+ floor NFT-подарков, когда подтвердишь
источник данных). Русский и английский из коробки.

<a id="start"></a>

## <a><img src="docs/readme/terminal.svg" width="35" alt="" align="absmiddle"></a>Запуск

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env      # вписать BOT_TOKEN и ADMIN_IDS
python main.py
```

БД создастся сама при первом старте. Больше ничего не нужно.

## <a><img src="docs/readme/book.svg" width="35" alt="" align="absmiddle"></a>Архитектура: три решения, на которых всё держится

**1. Опрос по уникальному множеству активов, а не по трекерам.**
`PriceWorker` берёт `SELECT DISTINCT asset_id FROM trackers`, а не список
трекеров. Тысяча пользователей на BTC = один запрос к Binance. Наивная схема
«запрос на трекер» умирает ровно в момент, когда начинается рост.

**2. Атомарный захват срабатывания.**
`Repo.claim_trigger()` — это `UPDATE ... WHERE armed = 1 RETURNING id`.
Отправляет алерт только та корутина, которая реально переключила флаг. Два
воркера, перезапуск посреди цикла, гонка матчера с самим собой — дубля не будет.

**3. Гистерезис вместо кулдауна.**
Трекер разоружается при срабатывании и взводится обратно, только когда цена
уйдёт за порог на 1% (`Limits.rearm_hysteresis`). Цена, зависшая ровно на
пороге, иначе спамит на каждом цикле.

Плюс к этому: вся исходящая отправка идёт через одну очередь с троттлингом
(`services/sender.py`), потому что одно движение цены может удовлетворить сотни
трекеров разом и положить бота в 429.

## <a><img src="docs/readme/book.svg" width="35" alt="" align="absmiddle"></a>Как добавить следующую вертикаль

Ничего, кроме нового класса, трогать не нужно — ни воркер, ни матчер, ни
хендлеры не знают названий провайдеров.

```python
# providers/marketplace.py
class MarketplaceProvider(PriceProvider):
    slug = "wb"
    title_key = "provider.wb"
    prompt_key = "provider.wb.prompt"
    unit = "₽"

    async def resolve(self, query: str) -> Asset | None: ...
    async def fetch_prices(self, asset_ids: list[str]) -> dict[str, float]: ...
```

Затем: добавить ключи `provider.wb` и `provider.wb.prompt` в `locales/ru.py` и
`locales/en.py`, зарегистрировать в `build_registry()` в `main.py` — **и внести
слаг в карту интервалов там же, в `main()`**. Без последнего вертикаль будет
опрашиваться на чужой частоте; с версии, где появился GOG, про пропущенный слаг
хотя бы пишется `ERROR` при старте.

Если у вертикали есть фид скидок на весь магазин, доступный **одним** запросом —
поставь `supports_digest = True` и реализуй `get_specials()`. Дайджест тянет
такой фид один раз и разливает всем подписчикам; фид, требующий запрос на товар,
туда не годится.

Отдельно про валюту: у порогов в БД нет колонки валюты, поэтому провайдер обязан
выбирать и проверять цену **по коду валюты**, а не по порядку в ответе и не по
доверию к параметру запроса. Цена в чужой валюте пропускается, а не
пересчитывается — пропуск видно в логах, а неверную цену не видно нигде.

`fetch_prices` принимает **список** намеренно. Провайдер, умеющий только один
актив за HTTP-запрос, упрётся в rate limit при первом же росте, поэтому
батчинг вынесен в контракт интерфейса, а не оставлен на совесть реализации.

## <a><img src="docs/readme/gift.svg" width="35" alt="" align="absmiddle"></a>Что нужно доделать перед вертикалью подарков

`providers/gifts.py` намеренно выключен (`GIFTS_API_BASE` пустой). У маркетплейсов
подарков нет документированного публичного price API, поэтому:

1. Проверь руками эндпоинт, который собираешься использовать.
2. Подгони `_floor_url()` и `_parse_floor()` под его формат.
3. Убедись, что цифра, которую ты достаёшь, — это именно **floor коллекции**, а
   не последняя продажа и не средняя. Это три разных числа, и пользователи
   заметят разницу.

Легальная альтернатива, если пригодного HTTP-источника нет: читать floor из
**публичных каналов** маркетплейсов юзер-ботом и парсить посты — это остаётся в
рамках чтения публичных данных. Наследуйся от `GiftsProvider` и переопредели
`fetch_prices`.

## <a><img src="docs/readme/tag.svg" width="35" alt="" align="absmiddle"></a>Тарифы

Задаются в `config.py`, класс `Limits`:

| | Free | Premium |
|---|---|---|
| Трекеров | 3 | 100 |
| Проверка | раз в 15 мин | раз в минуту |
| Процентные алерты | нет | да |

Реферал: +2 слота обоим, максимум 20 бонусных.

Premium у премиума тоже с потолком, а не «безлимит»: без него один пользователь
выедает бюджет API у всех остальных.

## <a><img src="docs/readme/star.svg" width="35" alt="" align="absmiddle"></a>Про Telegram Stars

- Цифровые товары внутри Telegram продаются только за Stars (`currency="XTR"`),
  `provider_token` остаётся пустым.
- `subscription_period` принимает единственное значение — 2592000 (30 дней).
- `successful_payment` может прийти повторно. Выдача идемпотентна по
  `telegram_payment_charge_id` — повтор пишется в БД и игнорируется, а не
  накидывает ещё месяц.
- Вывод: минимум 1000 Stars и 21 день удержания. Первые деньги ты увидишь не
  сразу — закладывай это в планы.

## <a><img src="docs/readme/book.svg" width="35" alt="" align="absmiddle"></a>Дальше

- Вебхуки вместо polling — правится только `main.py`, когда перерастёшь один процесс.
- FSM уже переехал из `MemoryStorage` в `SQLiteStorage` (`db/fsm.py`) —
  незавершённые визарды переживают рестарт, что на телефоне важнее, чем скорость.
- SQLite → Postgres: запросы писаны на обычном SQL, но `RETURNING` и
  `ON CONFLICT` есть в обоих, так что переезд — это замена слоя подключения.

## <a><img src="docs/readme/scroll.svg" width="35" alt="" align="absmiddle"></a>Лицензия

Проект опубликован по лицензии **View and Reference License**. Код можно
просматривать и изучать для личных некоммерческих образовательных целей.
Лицензия не разрешает копировать, изменять, распространять или использовать
код в коммерческих продуктах без письменного разрешения правообладателя.
Полный текст условий — в файле [LICENSE](LICENSE).

---

<p align="center">
  <a href="https://t.me/cunemu"><img src="docs/readme/dm-gold.svg" alt="Написать в Telegram" width="222"></a>
</p>

<p align="center">
  <img src="docs/showcase/line.svg" alt="" width="100%">
</p>

<a id="stats"></a>

<details>
<summary><strong>Статистика проекта · языки, коммиты и календарь</strong></summary>

<p align="center">
  <a href="https://github.com/rnsnwk-afk/drophawk-price-tracker/stargazers"><img src="https://img.shields.io/github/stars/rnsnwk-afk/drophawk-price-tracker?style=flat&amp;label=%D0%B7%D0%B2%D1%91%D0%B7%D0%B4%D1%8B&amp;labelColor=202E3D&amp;color=ffcc65" alt="Звёзды GitHub"></a>
  <a href="https://github.com/rnsnwk-afk/drophawk-price-tracker/forks"><img src="https://img.shields.io/github/forks/rnsnwk-afk/drophawk-price-tracker?style=flat&amp;label=%D1%84%D0%BE%D1%80%D0%BA%D0%B8&amp;labelColor=202E3D&amp;color=ffcc65" alt="Форки GitHub"></a>
  <a href="https://github.com/rnsnwk-afk/drophawk-price-tracker/commits/main/"><img src="https://img.shields.io/github/last-commit/rnsnwk-afk/drophawk-price-tracker/main?style=flat&amp;label=%D0%BA%D0%BE%D0%BC%D0%BC%D0%B8%D1%82&amp;labelColor=202E3D&amp;color=ffcc65" alt="Последнее изменение в main"></a>
  <a href="https://github.com/rnsnwk-afk/drophawk-price-tracker/tree/main"><img src="https://img.shields.io/github/repo-size/rnsnwk-afk/drophawk-price-tracker?style=flat&amp;label=%D1%80%D0%B0%D0%B7%D0%BC%D0%B5%D1%80&amp;labelColor=202E3D&amp;color=ffcc65" alt="Размер репозитория"></a>
  <a href="https://github.com/rnsnwk-afk/drophawk-price-tracker/releases"><img src="https://img.shields.io/github/downloads/rnsnwk-afk/drophawk-price-tracker/total?style=flat&amp;label=%D0%B7%D0%B0%D0%B3%D1%80%D1%83%D0%B7%D0%BA%D0%B8&amp;labelColor=202E3D&amp;color=ffcc65" alt="Загрузки вложений релизов"></a>
  <a href="https://github.com/rnsnwk-afk/drophawk-price-tracker/actions"><img src="https://github.com/rnsnwk-afk/drophawk-price-tracker/actions/workflows/pages/pages-build-deployment/badge.svg" alt="Публикация сайта"></a>
</p>

<p align="center">
  <a href="https://rnsnwk-afk.github.io/drophawk-price-tracker/#stats"><picture><source media="(prefers-color-scheme: light)" srcset="docs/showcase/chart-light.svg"><img src="docs/showcase/chart.svg" alt="6 коммитов в main. Языки проекта — Python, Shell" width="100%"></picture></a>
</p>

<p align="center">
  <a href="https://rnsnwk-afk.github.io/drophawk-price-tracker/#stats"><picture><source media="(prefers-color-scheme: light)" srcset="docs/showcase/grid-light.svg"><img src="docs/showcase/grid.svg" alt="Календарь активности. Активных дней — 2, рекорд подряд — 1" width="100%"></picture></a>
</p>

<p align="center">
  <a href="https://rnsnwk-afk.github.io/drophawk-price-tracker/#stats"><picture><source media="(prefers-color-scheme: light)" srcset="docs/showcase/events-light.svg"><img src="docs/showcase/events.svg" alt="Коммиты за последние 30 дней — 6" width="100%"></picture></a>
</p>

<p align="center">
  <a href="https://github.com/rnsnwk-afk/drophawk-price-tracker/tree/main"><picture><source media="(prefers-color-scheme: light)" srcset="docs/showcase/terminal-light.svg"><img src="docs/showcase/terminal.svg" alt="Клонировать drophawk-price-tracker через Git" width="100%"></picture></a>
</p>

Данные на 19 декабря 2026 г. Учтены коммиты в [основной ветке](https://github.com/rnsnwk-afk/drophawk-price-tracker/commits/main/). Доли языков рассчитаны по объёму кода в GitHub Linguist.

<p align="center">
  <a href="https://rnsnwk-afk.github.io/drophawk-price-tracker/#stats">Статистика на сайте</a> · <a href="https://github.com/rnsnwk-afk/drophawk-price-tracker/activity">Активность</a> · <a href="https://github.com/rnsnwk-afk/drophawk-price-tracker/actions">Сборки</a> · <a href="https://github.com/rnsnwk-afk/drophawk-price-tracker/releases">Релизы</a>
</p>

</details>

<p align="center">
  <a href="https://rnsnwk-afk.github.io/rnsnwk-afk/"><picture><source media="(prefers-color-scheme: light)" srcset="docs/showcase/chase-light.svg"><img src="docs/showcase/chase.svg" alt="Все проекты severom" width="100%"></picture></a>
</p>

<p align="center">
  <a href="https://github.com/rnsnwk-afk/drophawk-price-tracker/discussions"><img src="docs/showcase/discuss.svg" alt="Обсудить" width="133"></a> &nbsp; <a href="https://github.com/rnsnwk-afk/drophawk-price-tracker/releases/tag/showcase-2026.12"><img src="docs/showcase/assets.svg" alt="Оформление" width="161"></a>
</p>

<p align="center">
  <a href="https://rnsnwk-afk.github.io/rnsnwk-afk/">Портфолио</a> · <a href="https://github.com/rnsnwk-afk/drophawk-price-tracker/releases">Релизы</a> · <a href="LICENSE">Лицензия</a> · <a href="docs/showcase/README.md">Об оформлении</a>
</p>

<p align="center">
  <a href="#top"><picture><source media="(prefers-color-scheme: light)" srcset="docs/showcase/footer-light.svg"><img src="docs/showcase/footer.svg" alt="Наверх" width="100%"></picture></a>
</p>
