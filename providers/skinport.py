"""CS2 item prices from the Skinport marketplace.

**This is Skinport's price, not Steam's**, and the vertical is named after the
marketplace for that reason. The two disagree, sometimes widely, and a bot that
says "skin price" while quoting one of them is doing the same thing as
comparing a rouble threshold against dollars — presenting one number as another.

Steam's own market is not an option from here, and not because of the batching
rule: `steamcommunity.com/market/priceoverview` and `/search/render` both
answer HTTP 429 on the first request from this phone, before any rate is
established. That is a closed door, like `card.wb.ru` and its 498, and
`deploy/skinport_probe.sh` documents the check.

**One request holds the whole vertical** — around 22 000 items with prices, the
same shape as MOEX. There is no "only these items" filter, so the snapshot is
all-or-nothing, and it is the one fetch in this project measured in megabytes:
~1 MB brotli, ~9 MB of JSON. That cost, not freshness, is what sets
`SNAPSHOT_TTL` to an hour — skins do not move like shares, and re-downloading a
megabyte because somebody opened the wizard is not a trade worth making on a
phone.

Three things about the feed that are not guessable and each break something
different:

**It serves brotli and nothing else.** Any other `Accept-Encoding`, including
none, gets HTTP 406 with a JSON error body — which reads exactly like being
blocked, and is not. aiohttp only advertises `br` when the `brotli` package is
installed, so that package is a hard dependency of this vertical and is in
`requirements.txt` for that reason alone.

**`market_hash_name` is not unique.** Doppler knives repeat the same name once
per phase — Ruby, Sapphire, Phase 1-4 — as separate items with separate prices.
Keying by name alone silently collapses them and prices a Ruby at whatever the
last Phase happened to cost. Identity here is name *and* `version`.

**Half the catalogue has no price at all.** ~10 400 of the items carry
`min_price: null` with `quantity: 0` — nothing is listed right now. That is an
absent key, never a zero, and never `suggested_price`: the suggestion is
Skinport's own estimate, not a price anything can be bought at, and substituting
it would put a threshold on a number nobody can transact.

Asset ids are a hash rather than the name because Telegram's callback data caps
at 64 bytes: `new:pick:skinport:` leaves 46, and 22% of the catalogue is longer
than that, up to 79 bytes. The hash is derived from name and version, so it is
stable across restarts and snapshots. `resolve()` still accepts a plain
`market_hash_name`, which is what keeps `popular` readable in source.
"""
from __future__ import annotations

import asyncio
import hashlib
import logging
import re
import time

import aiohttp

from .base import Asset, PriceProvider, ProviderError

logger = logging.getLogger(__name__)

ITEMS = "https://api.skinport.com/v1/items"
CS2_APP_ID = "730"

# What the ids look like once hashed, so a pick can be told from a typed name.
ASSET_ID_RE = re.compile(r"^[0-9a-f]{12}$")

# Item names are punctuation-heavy ("AK-47 | Redline (Field-Tested)"), so words
# are what a query can be matched against — see _match.
WORD_RE = re.compile(r"[^\W_]+", re.UNICODE)

# An hour, matching the intended fetch cadence. This is a traffic budget, not a
# freshness one: the worker refills the snapshot every cycle anyway, and every
# wizard step in between rides on it for free instead of pulling another
# megabyte.
SNAPSHOT_TTL = 3600.0

CURRENCY_SYMBOLS = {
    "USD": "$", "EUR": "€", "GBP": "£", "RUB": "₽", "PLN": "zł",
    "CHF": "CHF", "CAD": "C$", "AUD": "A$", "SEK": "kr", "NOK": "kr",
}


class SkinportProvider(PriceProvider):
    slug = "skinport"
    title_key = "provider.skinport"
    prompt_key = "provider.skinport.prompt"
    no_price_key = "provider.skinport.no_price"
    unit = "$"
    precision = 2

    # Readable names, not hashes: resolve() takes either, and a hash hardcoded
    # here would be unreviewable and would rot without anyone noticing.
    popular = (
        ("AK-47 | Redline (Field-Tested)", "🔫 AK-47 Redline FT"),
        ("AWP | Asiimov (Field-Tested)", "🎯 AWP Asiimov FT"),
        ("M4A1-S | Printstream (Field-Tested)", "💧 M4A1-S Printstream"),
        ("Desert Eagle | Blaze (Factory New)", "🔥 Deagle Blaze FN"),
        ("USP-S | Kill Confirmed (Minimal Wear)", "🗡 USP-S Kill Confirmed"),
        ("Glock-18 | Fade (Factory New)", "🌈 Glock Fade FN"),
    )

    def __init__(self, currency: str = "USD", timeout: int = 30) -> None:
        self._currency = (currency or "USD").upper()
        # A megabyte over a phone connection is not a 15-second request; the
        # shared http_timeout is sized for endpoints that answer in kilobytes.
        self._timeout = aiohttp.ClientTimeout(total=max(timeout, 30))
        self._session: aiohttp.ClientSession | None = None
        self._by_id: dict[str, dict] = {}
        self._index: tuple[tuple[str, tuple[str, ...], str], ...] = ()
        self._fetched_at = 0.0
        self._lock = asyncio.Lock()

        self.unit = CURRENCY_SYMBOLS.get(self._currency, self._currency)

    async def _get_session(self) -> aiohttp.ClientSession:
        if self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession(timeout=self._timeout)
        return self._session

    async def close(self) -> None:
        if self._session and not self._session.closed:
            await self._session.close()

    # ----------------------------------------------------------------- snapshot

    @staticmethod
    def _asset_id(name: str, version: str | None) -> str:
        """Stable short id for one item.

        Includes `version` because the name alone is not an identity: the
        Doppler phases share a name and cost different money.
        """
        seed = f"{name}\x00{version or ''}".encode()
        return hashlib.sha1(seed).hexdigest()[:12]

    @staticmethod
    def _title(name: str, version: str | None) -> str:
        # Without the phase two buttons read identically and price differently,
        # which is a coin flip presented as a choice.
        return f"{name} · {version}" if version else name

    async def _load(self) -> dict[str, dict]:
        async with self._lock:
            if self._by_id and time.monotonic() - self._fetched_at < SNAPSHOT_TTL:
                return self._by_id

            params = {
                "app_id": CS2_APP_ID,
                "currency": self._currency,
                # Untradable copies are a different market with different
                # prices; mixing them in would answer a question nobody asked.
                "tradable": "0",
            }
            session = await self._get_session()
            try:
                async with session.get(ITEMS, params=params) as resp:
                    if resp.status == 406:
                        # Not a block: the request went out without brotli.
                        raise ProviderError(
                            "Skinport answered 406 — the request was not brotli. "
                            "Is the `brotli` package installed in .venv?"
                        )
                    if resp.status == 429:
                        raise ProviderError("Skinport rate limited (429)")
                    if resp.status != 200:
                        raise ProviderError(f"Skinport HTTP {resp.status}")
                    payload = await resp.json(content_type=None)
            except (aiohttp.ClientError, TimeoutError) as e:
                # TimeoutError is not a ClientError, and a megabyte over a phone
                # connection is exactly where that matters.
                raise ProviderError(f"Skinport unreachable: {e!r}") from e
            except ValueError as e:
                raise ProviderError(f"Skinport returned non-JSON: {e}") from e

            if not isinstance(payload, list) or not payload:
                raise ProviderError("Skinport returned an empty catalogue")

            by_id: dict[str, dict] = {}
            wrong_currency = 0
            for item in payload:
                if not isinstance(item, dict):
                    continue
                name = item.get("market_hash_name")
                if not name:
                    continue
                code = (item.get("currency") or "").upper()
                if code and code != self._currency:
                    # Never converted: a threshold means the currency it was
                    # written in, and nothing downstream records which that was.
                    wrong_currency += 1
                    continue
                version = item.get("version")
                price = item.get("min_price")
                by_id[self._asset_id(name, version)] = {
                    "title": self._title(name, version),
                    "name": name,
                    # None is meaningful: the item exists, nothing is listed.
                    "price": float(price) if isinstance(price, (int, float)) and price > 0 else None,
                }

            if not by_id:
                raise ProviderError("Skinport catalogue had no usable items")
            if wrong_currency:
                logger.warning(
                    "Skinport: %s items are not priced in %s — skipped",
                    wrong_currency, self._currency,
                )

            self._by_id = by_id
            # Folded and split once per snapshot rather than once per keystroke.
            self._index = tuple(
                (folded := row["title"].casefold(), tuple(WORD_RE.findall(folded)), asset_id)
                for asset_id, row in by_id.items()
            )
            self._fetched_at = time.monotonic()
            priced = sum(1 for row in by_id.values() if row["price"] is not None)
            logger.info(
                "Skinport snapshot: %s items, %s with a listing, in %s",
                len(by_id), priced, self._currency,
            )
            return self._by_id

    # ------------------------------------------------------------------ helpers

    def _asset(self, asset_id: str, row: dict) -> Asset:
        return Asset(
            asset_id=asset_id,
            title=row["title"],
            price=row["price"],
            unit=self.unit,
        )

    def _match(self, query: str, limit: int) -> list[str]:
        """Item ids a free-text query could mean, best first.

        Matching is by tokens, not by substring: "ak redline" is how people
        write it and "AK-47 | Redline (Field-Tested)" contains neither that
        string nor any prefix of it. A token has to start a *word*, because
        plain containment makes "ak" match "stattrak" and fills the choice with
        AWPs. Ties break towards the item that is actually listed and the
        shorter name — the plain skin before its StatTrak™ and Souvenir cousins.
        """
        folded = query.strip().casefold()
        if not folded:
            return []
        tokens = folded.split()

        scored: list[tuple[int, int, int, str]] = []
        for title, words, asset_id in self._index:
            if title == folded:
                score = 0
            elif title.startswith(folded):
                score = 1
            elif all(any(word.startswith(t) for word in words) for t in tokens):
                score = 2
            else:
                continue
            unlisted = 0 if self._by_id[asset_id]["price"] is not None else 1
            scored.append((score, unlisted, len(title), asset_id))
            if len(scored) > 400:
                # A one-letter query matches thousands; ranking all of them
                # costs more than it can possibly be worth.
                break

        scored.sort()
        return [asset_id for _, _, _, asset_id in scored[:limit]]

    # ------------------------------------------------------------------ resolve

    async def resolve(self, query: str) -> Asset | None:
        snapshot = await self._load()

        raw = query.strip()
        # A pick or a stored id, already canonical.
        if ASSET_ID_RE.match(raw) and raw in snapshot:
            return self._asset(raw, snapshot[raw])

        # A full market_hash_name, which is what `popular` carries.
        folded = raw.casefold()
        for title, _words, asset_id in self._index:
            if title == folded or snapshot[asset_id]["name"].casefold() == folded:
                return self._asset(asset_id, snapshot[asset_id])

        matches = self._match(raw, limit=1)
        if not matches:
            return None
        return self._asset(matches[0], snapshot[matches[0]])

    async def search_candidates(self, query: str, limit: int = 6) -> list[Asset]:
        """Every item a query could mean.

        Not optional on this vertical: wear and StatTrak™ split one skin into a
        dozen assets at a dozen prices, so picking one on the user's behalf is
        picking wrong most of the time.
        """
        term = query.strip()
        if len(term) < 2 or len(term) > 64:
            return []

        snapshot = await self._load()
        if ASSET_ID_RE.match(term) and term in snapshot:
            return []

        return [self._asset(i, snapshot[i]) for i in self._match(term, limit)]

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

        # No try/except: a failure is Skinport refusing us, not these items
        # being unpriceable. Raising backs the worker off, where swallowing it
        # would tell every watcher their item went blind.
        snapshot = await self._load()

        out: dict[str, float] = {}
        for asset_id in asset_ids:
            row = snapshot.get(str(asset_id).strip())
            # Absent covers both "gone from the catalogue" and "nothing listed
            # right now". Neither is a zero.
            if row and row["price"] is not None:
                out[str(asset_id).strip()] = row["price"]
        return out
