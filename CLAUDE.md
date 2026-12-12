# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

A Telegram bot (aiogram 3) that watches asset prices and alerts a user when one
crosses their threshold. Verticals ("providers") are pluggable. Russian and
English.

Crypto is always on. Everything else is decided by env vars, and what is
currently switched on in `.env` is Steam, GOG, Epic, MOEX, Skinport, and both
central-bank rate sources. Gifts and Wildberries are off and are not waiting to
be turned on (see the constraints below); stocks exist but ship disabled — MOEX
covers the same vertical for the rouble market on a documented source.

| slug | vertical | switch | notes |
|------|----------|--------|-------|
| `crypto` | coins | always | Binance, falls back when geo-blocked |
| `steam` | games | `STEAM_ENABLED` | one region for all users |
| `gog` | games | `GOG_ENABLED` | several currencies per product — pick by code |
| `epic` | games | `EPIC_ENABLED` | GraphQL behind Cloudflare, 5 offers per request |
| `stocks` | shares, ETFs | `STOCKS_ENABLED` | Yahoo, undocumented, needs a crumb |
| `moex` | Russian shares, ETFs | `MOEX_ENABLED` | ISS, documented, whole board in one request |
| `skinport` | CS2 items | `SKINPORT_ENABLED` | **Skinport prices, not Steam**; brotli-only, ~1 MB/fetch |
| `cbr` / `nbk` | FX rates | `CURRENCY_SOURCES` | **daily fixings**, not market quotes |
| `gifts` | NFT gifts | `GIFTS_API_BASE` | no verified floor source exists |
| `wb` | marketplace | `WB_ENABLED` | abandoned, anti-bot |

## Commands

```bash
source .venv/bin/activate          # venv already exists at .venv/
python main.py                     # runs the bot (long-polling, foreground)
```

There is **no test suite, linter, formatter, or build step** — no pytest, no
Makefile, no pyproject.toml. Do not invent commands for them. Verify changes
with these instead:

```bash
.venv/bin/python -m py_compile providers/steam.py main.py config.py
.venv/bin/python -c "import main; print('imports OK')"     # catches wiring errors
.venv/bin/python -c "from locales import missing_keys; print(missing_keys())"

bash deploy/steam_probe.sh "Cyberpunk 2077"   # is Steam usable from here?
bash deploy/gog_probe.sh "The Witcher 3"      # region+currency pair valid?
bash deploy/epic_probe.sh "Alan Wake 2"       # does Cloudflare still let us in?
bash deploy/stocks_probe.sh AAPL,BMW.DE       # UA, crumb, currency mix
bash deploy/moex_probe.sh                     # TLS from here, batch, closed session
bash deploy/skinport_probe.sh                 # brotli-only, catalogue size, unlisted items
bash deploy/currency_probe.sh                 # both banks, and cbr.ru itself
bash deploy/wb_probe.sh                       # (WB is abandoned; see below)
```

Every probe reads the response **body**, not just the status code, because most
of the failure modes here answer HTTP 200.

To exercise a provider for real, drive it directly rather than through the bot:

```bash
.venv/bin/python -c "
import asyncio
from config import load_config
from providers.steam import SteamProvider
cfg = load_config()
async def main():
    p = SteamProvider(cc=cfg.steam_cc, lang=cfg.steam_lang, timeout=cfg.http_timeout)
    try:
        print(await p.resolve('Cyberpunk 2077'))
        print(await p.fetch_prices(['1091500', '292030']))
    finally:
        await p.close()
asyncio.run(main())
"
```

`sqlite3` is **not** installed. Inspect the DB with Python's `sqlite3` module.

The DB is created and migrated on startup — there is no migration command.

## Architecture

### The pipeline

`PriceWorker` (one per provider, own interval) → `AlertMatcher.evaluate` →
`Sender` queue → Telegram. Wired in `main.py::main`.

Three decisions hold the whole thing up. Breaking any of them looks fine in
testing and fails under load:

**1. Poll the distinct asset set, not the tracker table.** `PriceWorker._cycle`
calls `repo.watched_assets(slug)` (a `SELECT DISTINCT`). A thousand users on
BTC cost one lookup. Never add a code path that fetches per tracker.

**2. `Repo.claim_trigger` is the single most important query.** It is
`UPDATE ... WHERE armed = 1 RETURNING id`; only the coroutine that actually
flipped the row sends the alert. The matcher can run concurrently with itself.
Never replace it with read-then-write.

**3. Hysteresis, not cooldown.** A tracker disarms on fire and re-arms only
once the price clears the threshold by `Limits.rearm_hysteresis` (1%). A price
resting exactly on the threshold would otherwise alert every cycle.

Everything outbound goes through the single throttled `Sender` queue
(`SEND_DELAY = 0.04`, ~25/s), because one price move can satisfy hundreds of
trackers at once and a burst of concurrent sends means cascading 429s.

**Fetch cadence and evaluation cadence are different things.** Prices are
fetched once per provider on a shared interval; free vs premium differ only in
how often their trackers are *evaluated* (`Limits.free_eval_interval` 900s /
`premium_eval_interval` 60s, applied in `Repo.due_trackers`). Do not make plan
tiers change fetch frequency — that multiplies provider load for no benefit.

**What the user is told is `max(plan interval, provider.fetch_interval)`**, via
`eval_interval_label`. Nothing can be noticed sooner than it is fetched, so the
plan interval alone is a promise the matcher cannot keep — it was accurate on
`crypto` and nowhere else, and Premium trackers on an hourly source were being
told they are checked every minute. `PriceProvider.fetch_interval` is set at
wiring time from the interval map; a new vertical missing from that map gets
the fallback cadence *and* misreports it.

### Adding a provider

Subclass `PriceProvider` (`providers/base.py`). Nothing in the worker, matcher,
or handlers may ever name a concrete provider — they iterate `ProviderRegistry`.

`fetch_prices` takes a **list** by contract. A provider that can only answer
one asset per HTTP call will hit rate limits as soon as the bot grows, so
batching is required at the interface, not left to the implementation.

Four places must be touched, and the README only mentions the first three:

1. `providers/<name>.py` with `slug`, `title_key`, `prompt_key`, `unit`
2. Locale keys in **both** `locales/ru.py` and `locales/en.py`
3. `build_registry()` in `main.py`
4. **The interval map in `main.py::main`** (`intervals = {...}`). It still falls
   back to `gifts_fetch_interval` via `.get()`, but a registered slug missing
   from the map now logs an `ERROR` naming it at startup instead of polling on
   the wrong cadence in silence.

A fifth, optional: set `supports_digest = True` and implement `get_specials()`
if the vertical has a **whole-store** deal feed reachable in one request. The
digest fans one fetch out to every subscriber, so a feed needing a request per
item does not belong there. Override `digest_header_key` when "deals of the day"
is the wrong sentence — Epic's giveaways use it.

Missing prices must come back as absent keys, never as `0`. A zero makes every
"below" tracker fire instantly and forever. `PriceWorker` treats absent keys as
a fetch failure and calls `mark_fetch_failures`.

**Currency is a provider's problem, and getting it wrong is undetectable.**
`trackers.threshold` is a bare `REAL` with no currency column, so a price
arriving in a different currency than the one a threshold was written in is
compared anyway, silently, forever. Three of the current providers hit this:
GOG returns several currencies per product, Yahoo prices each listing on its
own exchange, Epic one per country. The rule they all follow is the same —
select or verify **by currency code**, never by position or by trust, and skip
what does not match rather than converting it. A skipped price is visible in
the logs; a wrong one is not.

Transport failures must reach the handler as `ProviderError`, including
timeouts. `aiohttp` raises the builtin `TimeoutError` on a total timeout and it
is **not** a subclass of `ClientError`, so `except aiohttp.ClientError` alone
lets it through — and the wizard's catch-all renders it as "no such asset",
telling the user their game does not exist because the network was slow.

Prefer raising over returning a short dict when a *whole* fetch fails: an empty
result marks every watched asset as individually broken and tells each of their
watchers the source went blind, which is a lot of noise for one bad env var.

### The digest

`services/digest.py` holds **one** service for **all** digest providers, not one
per vertical. That is load-bearing: the last-run date is a single row in `meta`,
so two services would either need two keys or race each other into skipping the
day. Each provider still gets its own dedupe namespace (`digest_sent.provider`)
and its own message, headlined with its own store name.

Deals travel as plain dicts whose keys are documented on
`PriceProvider.get_specials`. They reach `db/repo.py`, so none of them may be
provider-specific — the key used to be `appid`, which is how the data layer
learned the name of one store.

Deduplication happens twice, and both are needed: across runs in the repo (a
sale runs for a fortnight and announcing it daily trains people to mute the
bot), and within a single run in the service (Steam's featured feed lists the
same game in more than one section).

Subscribers are Premium-only, enforced in `Repo.digest_subscribers` rather than
in the service, so a lapsed subscription stops the perk without anything
remembering to check.

### Data layer

`db/repo.py` (~900 lines) is the only place SQL lives. Two rules stated in its
docstring and enforced throughout:

- Anything with a side effect goes through a conditional
  `UPDATE ... WHERE <precondition>` and acts only if a row actually changed.
- Never bulk-mutate without counting first — sweeps are capped by
  `Limits.bulk_mutation_guard` (500) so a clock or format bug cannot pause
  every tracker in the database at once.

`db/schema.sql` is idempotent (`CREATE TABLE IF NOT EXISTS`) and re-run on
every startup, which means **it silently does nothing to existing tables**. New
columns therefore go in the `wanted` dict in `Repo._migrate()` as additive
`ALTER TABLE ADD COLUMN` only. There is no version counter and no down
migration.

Payments are idempotent on `payments.telegram_payment_charge_id` (UNIQUE) —
Telegram can redeliver `successful_payment`, and a repeat must not grant
another month.

### Handlers, middleware, i18n

Routers in `handlers/`, registered in `main.py`. Multi-step flows use aiogram
FSM (`StatesGroup` in `handlers/trackers.py`, `handlers/admin.py`) with
`SQLiteStorage` (`db/fsm.py`), which keeps in-flight wizards **across
restarts** — deliberate, because the process dies often on a phone. Do not
reason as though state is lost on restart; it is not.

Middleware order in `main.py` is deliberate: `Throttling` → `User` →
`Subscription`. Throttling first so a flood never reaches the DB; the
subscription gate last because it needs `lang` from `UserMiddleware`.
`UserMiddleware` injects `user` and `lang` kwargs into every handler.

Admin access is a filter applied to the whole router in
`handlers/admin.py::setup_admin`, not an `if` inside each handler.

Every user-facing string lives in `locales/{ru,en}.py`; none inline in
handlers. `missing_keys()` runs at startup and logs keys present in one locale
but not the other. `t(lang, key, **kwargs)` falls back to English, then to
returning the key itself.

## Standing constraints

- **Deployment is Termux on a phone.** No server, no VPS, no container host.
  `deploy/` holds hand-run probe scripts, not deploy automation. Long-polling
  and SQLite are architecture consequences of this. Do not propose systemd,
  Docker, nginx, or system cron.
- **Wildberries is abandoned, not paused.** `card.wb.ru` sits behind the wbaas
  anti-bot and returns HTTP 498. `WB_ENABLED=` empty reads like a feature
  waiting to be switched on; it is not. Leave the code, do not try to get past
  the anti-bot.
- **Gifts is off on purpose.** `GIFTS_API_BASE` is blank because no verified
  public floor-price endpoint exists. Before enabling, confirm by hand that the
  number is the collection *floor* — not last sale, not average.
- **Epic and stocks are borrowed access, not granted access.** Epic's GraphQL
  endpoint is behind Cloudflare and passes on a browser User-Agent alone; Yahoo
  needs the same plus a cookie-bound crumb. Both are undocumented and both may
  stop at any time. When one does, switch the vertical off — do not escalate.
  Escalating is what `providers/marketplace.py` looks like a year later.
- **The currency verticals are daily fixings.** `cbr` and `nbk` publish once a
  day, so the per-plan evaluation intervals mean nothing there: Premium buys
  more currencies, not faster checks, and the prompt tells the user exactly
  that. Do not "fix" it by polling harder. The RUB source is the third-party
  mirror `cbr-xml-daily.ru` because `cbr.ru` itself cuts the TLS handshake from
  this phone; `deploy/currency_probe.sh` re-tests that on every run.
- **A closed market is not a broken feed.** Yahoo keeps returning the last close
  with `marketState` outside REGULAR, so nothing goes missing and no staleness
  notice fires at the weekend. Do not add a trading-hours model to fix a problem
  that does not exist; check the probe output before assuming otherwise.
- **`STEAM_CC` must not be `ru`.** Steam answers HTTP 200 with
  `{"<appid>":{"success":false}}` for most of the catalogue in that region — no
  error, no status code to check, so `resolve()` returns `None` and the user is
  told the game does not exist. `us` works. Check with `deploy/steam_probe.sh`,
  which reads the body rather than trusting the status code.
- `cc` also selects the **currency**, and thresholds are a bare `REAL` with no
  currency column. Changing region silently re-denominates every threshold
  already in the database.
- Steam's region is one global setting — all users see one region's prices.
  This is a known, documented limitation, not a bug to fix casually; per-user
  regions would multiply every fetch by the number of distinct regions.

## Configuration

`config.py` is the only module that reads `os.getenv`; handlers and services
take values off the frozen `Config` dataclass. Plan limits (`Limits`) and Stars
pricing (`Pricing`) are code, not env — only `PREMIUM_STARS_MONTH` is
overridable.

`.env` is gitignored and holds a live `BOT_TOKEN`. `.env.example` is the
documented template; keep new keys in sync with it.

Premium is capped (100 trackers), not unlimited — an unbounded plan lets one
user exhaust the provider rate budget for everyone.
