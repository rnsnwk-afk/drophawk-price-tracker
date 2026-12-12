"""Russian shares and ETFs from the Moscow Exchange ISS API.

The opposite of `providers/stocks.py` in every way that matters. ISS is
documented, needs no key, no browser User-Agent and no crumb, and answers a
plain aiohttp session — so unlike Yahoo and Epic this is granted access, not
borrowed, and a hiccup here is a hiccup rather than a sign to switch the
vertical off.

**One request holds the entire vertical.** The board endpoint returns every
security on TQBR — around 500 rows, ~45 KB — with prices attached. So batching
is not something this provider arranges, it is the only shape the source has:
`fetch_prices` for one ticker and for four hundred is the same HTTP call. That
snapshot also backs `resolve` and `search_candidates`, which is why it is
cached for `SNAPSHOT_TTL` instead of being fetched three times while a user
walks through the wizard.

**The name search is done here, not by ISS.** There is a global
`/iss/securities.json?q=` endpoint and it is a trap: `q=сбер` comes back with
INAV and INPF instruments — fixings and unit-price calculations for funds — and
not the share anybody meant. Matching against the board snapshot cannot make
that mistake, because everything in it is a thing that actually trades on the
board we price from.

**Everything on TQBR is quoted in roubles, and that is verified per row rather
than assumed.** `trackers.threshold` has no currency column, so the rule the
other providers follow applies here too: check `CURRENCYID`, skip what is not
SUR/RUB. Today the board is uniformly SUR — this costs nothing and is what
keeps a future foreign-currency board from silently corrupting thresholds.

**A closed market is not a broken feed.** MOEX nulls `LAST` out of hours, and
about a fifth of the board has no `LAST` even mid-session because nothing
traded. Read naively that is a missing key, which `PriceWorker` turns into
`mark_fetch_failures` and a "the source went blind" notice for every watched
share every single evening and all weekend. So the price falls back
LAST -> LCLOSEPRICE -> PREVPRICE, and only a row with none of the three is
genuinely absent.
"""
from __future__ import annotations

import asyncio
import logging
import re
import time

import aiohttp

from .base import Asset, PriceProvider, ProviderError

logger = logging.getLogger(__name__)

ISS = "https://iss.moex.com/iss"

# MOEX tickers are latin and upper case: SBER, GAZP, YDEX, and the longer
# shapes bonds use (SU26238RMFS4).
SECID_RE = re.compile(r"^[A-Z0-9]{1,16}$")

# The board list changes on the scale of minutes, and one wizard step can ask
# for it three times. Long enough to collapse those, far shorter than any fetch
# interval, so a price is never served stale to the matcher.
SNAPSHOT_TTL = 30.0

# SUR is what ISS actually returns for rouble boards; RUB is accepted because
# some blocks use the ISO code and a mismatch here would skip the whole board.
ROUBLE = frozenset({"SUR", "RUB"})


class MoexProvider(PriceProvider):
    slug = "moex"
    title_key = "provider.moex"
    prompt_key = "provider.moex.prompt"
    no_price_key = "provider.moex.no_price"
    unit = "₽"
    precision = 2

    popular = (
        ("SBER", "🏦 Сбербанк"), ("GAZP", "🔥 Газпром"), ("LKOH", "🛢 Лукойл"),
        ("YDEX", "🔎 Яндекс"), ("T", "🟡 Т-Технологии"), ("VTBR", "🏛 ВТБ"),
    )

    def __init__(self, board: str = "TQBR", timeout: int = 15) -> None:
        self._board = (board or "TQBR").strip().upper()
        self._timeout = aiohttp.ClientTimeout(total=timeout)
        self._session: aiohttp.ClientSession | None = None
        self._snapshot: dict[str, dict] = {}
        self._fetched_at = 0.0
        self._lock = asyncio.Lock()

    async def _get_session(self) -> aiohttp.ClientSession:
        if self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession(timeout=self._timeout)
        return self._session

    async def close(self) -> None:
        if self._session and not self._session.closed:
            await self._session.close()

    # ----------------------------------------------------------------- snapshot

    async def _load(self) -> dict[str, dict]:
        """The whole board, cached briefly.

        The lock is what makes the cache worth having: a cycle that starts
        several coroutines at once would otherwise send that many identical
        45 KB requests and then throw all but one away.
        """
        async with self._lock:
            if self._snapshot and time.monotonic() - self._fetched_at < SNAPSHOT_TTL:
                return self._snapshot

            url = f"{ISS}/engines/stock/markets/shares/boards/{self._board}/securities.json"
            params = {
                "iss.meta": "off",
                "securities.columns": "SECID,SHORTNAME,PREVPRICE,CURRENCYID",
                "marketdata.columns": "SECID,LAST,LCLOSEPRICE",
            }
            session = await self._get_session()
            try:
                async with session.get(url, params=params) as resp:
                    if resp.status != 200:
                        raise ProviderError(f"MOEX ISS HTTP {resp.status}")
                    payload = await resp.json(content_type=None)
            except (aiohttp.ClientError, TimeoutError) as e:
                # TimeoutError is not a ClientError, and letting it escape would
                # reach the wizard's catch-all as "no such share".
                raise ProviderError(f"MOEX unreachable: {e!r}") from e
            except ValueError as e:
                raise ProviderError(f"MOEX returned non-JSON: {e}") from e

            try:
                securities = self._rows(payload, "securities")
                marketdata = {r["SECID"]: r for r in self._rows(payload, "marketdata")}
            except (KeyError, TypeError) as e:
                raise ProviderError(f"MOEX response shape changed: {e!r}") from e

            snapshot: dict[str, dict] = {}
            skipped = 0
            for sec in securities:
                secid = sec.get("SECID")
                if not secid:
                    continue
                currency = (sec.get("CURRENCYID") or "").upper()
                if currency and currency not in ROUBLE:
                    # Never converted: a threshold written about roubles compared
                    # against another currency is wrong in a way nothing
                    # downstream can detect.
                    skipped += 1
                    continue
                snapshot[secid] = {**sec, **marketdata.get(secid, {})}

            if not snapshot:
                raise ProviderError(f"MOEX board {self._board} came back empty")
            if skipped:
                logger.warning(
                    "MOEX: %s securities on %s are not quoted in roubles — skipped",
                    skipped, self._board,
                )

            self._snapshot = snapshot
            self._fetched_at = time.monotonic()
            logger.debug("MOEX snapshot: %s securities on %s", len(snapshot), self._board)
            return snapshot

    @staticmethod
    def _rows(payload: dict, block: str) -> list[dict]:
        section = (payload or {})[block]
        columns = section["columns"]
        return [dict(zip(columns, row)) for row in section["data"]]

    # ------------------------------------------------------------------ helpers

    @staticmethod
    def _price_of(row: dict) -> float | None:
        """Last trade, or the last price there was.

        Out of hours LAST is null for everything and mid-session it is null for
        whatever has not traded today. Neither means the feed failed, so the
        close stands in — the number a user sees on the exchange site in the
        same situation.
        """
        for field in ("LAST", "LCLOSEPRICE", "PREVPRICE"):
            value = row.get(field)
            if isinstance(value, (int, float)) and value > 0:
                return float(value)
        return None

    @staticmethod
    def _title(row: dict) -> str:
        secid = row.get("SECID") or "?"
        name = (row.get("SHORTNAME") or "").strip()
        return f"{secid} · {name}" if name else str(secid)

    def _asset(self, row: dict) -> Asset:
        return Asset(
            asset_id=str(row.get("SECID")),
            title=self._title(row),
            price=self._price_of(row),
            unit=self.unit,
        )

    def _match(self, snapshot: dict[str, dict], query: str, limit: int) -> list[dict]:
        """Board rows a free-text query could mean, best first.

        Ranked rather than filtered: "газ" matches Газпром, Газпром нефть and
        РусГаз, and the one whose name *starts* with the query is the one the
        user meant more often than not.
        """
        term = query.strip().casefold()
        if not term:
            return []

        exact: list[dict] = []
        prefix: list[dict] = []
        inside: list[dict] = []
        for row in snapshot.values():
            secid = str(row.get("SECID") or "").casefold()
            name = str(row.get("SHORTNAME") or "").casefold()
            if term in (secid, name):
                exact.append(row)
            elif secid.startswith(term) or name.startswith(term):
                prefix.append(row)
            elif term in name:
                inside.append(row)

        return (exact + prefix + inside)[:limit]

    # ------------------------------------------------------------------ resolve

    async def resolve(self, query: str) -> Asset | None:
        snapshot = await self._load()

        symbol = query.strip().upper()
        if SECID_RE.match(symbol) and symbol in snapshot:
            return self._asset(snapshot[symbol])

        matches = self._match(snapshot, query, limit=1)
        if not matches:
            return None
        return self._asset(matches[0])

    async def search_candidates(self, query: str, limit: int = 6) -> list[Asset]:
        """Everything on the board a name could mean.

        Free, unlike the Yahoo equivalent: the snapshot is already in memory, so
        offering the user a choice costs no request at all.
        """
        term = query.strip()
        if len(term) < 2 or len(term) > 48:
            return []

        snapshot = await self._load()
        # A ticker typed exactly is not ambiguous — one candidate is a pointless
        # extra tap.
        if term.upper() in snapshot:
            return []

        return [self._asset(row) for row in self._match(snapshot, term, limit)]

    async def suggest(self, query: str, limit: int = 5) -> list[Asset]:
        candidates = await self.search_candidates(query, limit)
        if candidates:
            return candidates
        asset = await self.resolve(query)
        return [asset] if asset else []

    # ------------------------------------------------------------------- prices

    async def fetch_prices(self, asset_ids: list[str]) -> dict[str, float]:
        if not asset_ids:
            return {}

        # No try/except: a failure is ISS refusing the request, not these
        # particular tickers being unpriceable. Raising backs the worker off;
        # swallowing it would report every watched share as individually blind.
        snapshot = await self._load()

        out: dict[str, float] = {}
        for asset_id in asset_ids:
            secid = str(asset_id).strip().upper()
            row = snapshot.get(secid)
            if row is None:
                # Delisted, or moved to another board. Absent, never zero.
                continue
            price = self._price_of(row)
            if price is not None:
                out[secid] = price
        return out
