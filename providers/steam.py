"""Steam game prices via the official Store API.

A pleasant contrast to the marketplace provider: this endpoint is public,
stable, and meant to be called. No anti-bot challenge, no header guessing.

Two details that decide whether this scales:

**Batching.** `appdetails` accepts many appids in one call when you narrow the
response with `filters=price_overview`. Without that filter it returns the full
store page payload per app — hundreds of KB each — and Steam rate limits you
into the ground. With it, every watched game costs one slot in a single
request.

**Region.** Prices differ per country, and Steam decides which to return from
the `cc` parameter. It is one global setting for the whole bot, which means
everyone sees the same region's prices. That is a real limitation, stated
plainly rather than hidden: a user in another country will see numbers that do
not match their own store page. Per-user regions would mean tracking each
user's `cc` and multiplying every fetch by the number of distinct regions.

Not every region is usable. `cc=ru` answers HTTP 200 with
`{"<appid>":{"success":false}}` for most of the catalogue — no error, no
status code to check, just no data, so resolve() returns None and the user is
told the game does not exist. `cc=us` prices the same ids fine, so that is the
default. Verify with `deploy/steam_probe.sh` before changing it; note that
`cc` also picks the currency, so changing it re-denominates every threshold
already stored in the database.

Free-to-play and unreleased titles carry no `price_overview` at all. `resolve()`
returns them as an `Asset` whose `price` is None — found, but not priceable —
never as zero, and never as None. A zero makes a tracker that thinks the game
costs nothing fire instantly and forever; a None makes the bot claim a game that
plainly exists cannot be found, which is what Dota 2 looked like.
"""
from __future__ import annotations

import asyncio
import logging
import re
from urllib.parse import quote

import aiohttp

from .base import Asset, PriceProvider, ProviderError

logger = logging.getLogger(__name__)

APPDETAILS = "https://store.steampowered.com/api/appdetails"
# Maps a title to an appid without downloading Valve's full app list.
SEARCH = "https://steamcommunity.com/actions/SearchApps"
# Valve's public specials feed. It is the FEATURED sale set, not every
# discount in the store — scanning the whole catalogue would blow the rate
# limit within the first hundred requests and still be incomplete.
FEATURED = "https://store.steampowered.com/api/featuredcategories"
# Second name-lookup route. The community endpoint is older and sometimes
# unreachable where the store itself is fine, so neither is trusted alone.
STORESEARCH = "https://store.steampowered.com/api/storesearch/"

APPID_RE = re.compile(r"^\d{1,8}$")

# Comfortably inside Steam's tolerance while keeping requests few.
BATCH_SIZE = 50
BATCH_PAUSE = 1.5

CURRENCY_SYMBOLS = {
    "USD": "$", "EUR": "€", "RUB": "₽", "GBP": "£", "UAH": "₴",
    "KZT": "₸", "PLN": "zł", "TRY": "₺", "BRL": "R$", "JPY": "¥",
}


class SteamProvider(PriceProvider):
    slug = "steam"
    title_key = "provider.steam"
    prompt_key = "provider.steam.prompt"
    no_price_key = "provider.steam.no_price"
    unit = "$"
    precision = 2
    supports_digest = True

    def __init__(self, cc: str = "us", lang: str = "english", timeout: int = 15) -> None:
        self._cc = (cc or "us").lower()
        self._lang = lang
        self._timeout = aiohttp.ClientTimeout(total=timeout)
        self._session: aiohttp.ClientSession | None = None
        self._currency: str | None = None

    async def _get_session(self) -> aiohttp.ClientSession:
        if self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession(
                timeout=self._timeout,
                headers={"Accept": "application/json"},
            )
        return self._session

    async def close(self) -> None:
        if self._session and not self._session.closed:
            await self._session.close()

    # ------------------------------------------------------------------ helpers

    @staticmethod
    def _extract_appid(query: str) -> str | None:
        """Accepts a bare appid or any Steam store URL, and nothing else.

        Anything that is not already an id must fall through to the name
        search, so this has to reject titles rather than salvage digits from
        them. Stripping non-digits looks harmless until "Cyberpunk 2077"
        becomes appid 2077 and "Half-Life 2" becomes appid 2: the lookup then
        runs against an unrelated app, fails, and the user is told their game
        does not exist while the search that would have found it never runs.
        """
        raw = query.strip()
        match = re.search(r"/app/(\d+)", raw)
        if match:
            raw = match.group(1)
        return raw if APPID_RE.match(raw) else None

    def _remember_currency(self, code: str | None) -> None:
        if not code or self._currency == code:
            return
        self._currency = code
        # `unit` is read by format_price, so setting it per instance keeps the
        # displayed symbol honest for whatever region cc resolves to.
        self.unit = CURRENCY_SYMBOLS.get(code, code)
        # Currencies without minor units look wrong with two decimals.
        self.precision = 0 if code in ("JPY", "KRW", "IDR", "CLP") else 2
        logger.info("Steam currency for cc=%s is %s (%s)", self._cc, code, self.unit)

    @staticmethod
    def _parse_price(block: dict) -> float | None:
        """`final` is the current price in minor units, discount already applied.

        Returns None when there is no price at all — free, unreleased or
        region-locked. Treating that as 0 would make every 'below' tracker fire
        immediately and never stop.
        """
        if not isinstance(block, dict):
            return None
        value = block.get("final")
        if not isinstance(value, (int, float)) or value <= 0:
            return None
        return float(value) / 100

    # ------------------------------------------------------------------ resolve

    async def _search(self, term: str) -> str | None:
        """Title -> appid, over two independent endpoints.

        Both are public and neither needs a key, but they fail in different
        places: the community one is older and sometimes unreachable from
        networks where the store answers fine. Trying one and giving up is how
        "Cyberpunk 2077" comes back as "not found" for a game that is right
        there.

        Failures are logged with their reason. A silent `return None` here is
        indistinguishable from "no such game", which makes it undebuggable.
        """
        term = term.strip()
        if len(term) < 2 or len(term) > 64:
            return None

        appid = await self._search_store(term)
        if appid:
            return appid
        return await self._search_community(term)

    async def _search_store(self, term: str) -> str | None:
        session = await self._get_session()
        params = {"term": term, "cc": self._cc, "l": self._lang}
        try:
            async with session.get(STORESEARCH, params=params) as resp:
                if resp.status != 200:
                    logger.warning("Steam storesearch HTTP %s for %r", resp.status, term)
                    return None
                payload = await resp.json(content_type=None)
        except (aiohttp.ClientError, ValueError) as e:
            logger.warning("Steam storesearch failed for %r: %s", term, e)
            return None

        items = (payload or {}).get("items") or []
        if not items:
            logger.info("Steam storesearch found nothing for %r", term)
            return None
        appid = items[0].get("id")
        return str(appid) if appid else None

    async def _search_community(self, term: str) -> str | None:
        session = await self._get_session()
        # quote() matters: a raw space in the path is what turns
        # "Cyberpunk 2077" into a malformed request.
        url = f"{SEARCH}/{quote(term)}"
        try:
            async with session.get(url) as resp:
                if resp.status != 200:
                    logger.warning("Steam community search HTTP %s for %r", resp.status, term)
                    return None
                results = await resp.json(content_type=None)
        except (aiohttp.ClientError, ValueError) as e:
            logger.warning("Steam community search failed for %r: %s", term, e)
            return None

        if not isinstance(results, list) or not results:
            logger.info("Steam community search found nothing for %r", term)
            return None
        appid = results[0].get("appid")
        return str(appid) if appid else None

    async def suggest(self, query: str, limit: int = 5) -> list[Asset]:
        appid = await self._search(query)
        if appid is None:
            return []
        asset = await self.resolve(appid)
        return [asset] if asset else []

    async def search_candidates(self, query: str, limit: int = 6) -> list[Asset]:
        """Games matching a name, priced, in one request.

        storesearch already returns a price block per item, so listing six
        candidates costs exactly what resolving one did — no appdetails call per
        game. That is what makes offering a choice affordable here.

        Unpriced hits are dropped rather than shown: they are free-to-play,
        unreleased or region-locked, and a button that cannot become a tracker
        is worse than one fewer option. A bare appid is not searched at all —
        there is nothing ambiguous about it.
        """
        if self._extract_appid(query):
            return []
        term = query.strip()
        if len(term) < 2 or len(term) > 64:
            return []

        session = await self._get_session()
        params = {"term": term, "cc": self._cc, "l": self._lang}
        try:
            async with session.get(STORESEARCH, params=params) as resp:
                if resp.status != 200:
                    logger.warning("Steam storesearch HTTP %s for %r", resp.status, term)
                    return []
                payload = await resp.json(content_type=None)
        except (aiohttp.ClientError, ValueError) as e:
            logger.warning("Steam storesearch failed for %r: %s", term, e)
            return []

        out: list[Asset] = []
        for item in (payload or {}).get("items") or []:
            appid = item.get("id")
            price = self._parse_price(item.get("price") or {})
            if not appid or price is None:
                continue
            self._remember_currency((item.get("price") or {}).get("currency"))
            out.append(
                Asset(
                    asset_id=str(appid),
                    title=(item.get("name") or "").strip() or f"App {appid}",
                    price=price,
                    unit=self.unit,
                )
            )
            if len(out) >= limit:
                break
        return out

    async def resolve(self, query: str) -> Asset | None:
        appid = self._extract_appid(query)
        if not appid:
            appid = await self._search(query)
        if not appid:
            return None

        session = await self._get_session()
        params = {"appids": appid, "cc": self._cc, "l": self._lang}
        try:
            async with session.get(APPDETAILS, params=params) as resp:
                if resp.status == 429:
                    raise ProviderError("Steam rate limited")
                if resp.status != 200:
                    raise ProviderError(f"Steam HTTP {resp.status}")
                payload = await resp.json(content_type=None)
        except aiohttp.ClientError as e:
            raise ProviderError(f"Steam unreachable: {e}") from e
        except ValueError as e:
            raise ProviderError(f"Steam returned non-JSON: {e}") from e

        entry = (payload or {}).get(appid) or {}
        if not entry.get("success"):
            return None

        data = entry.get("data") or {}
        title = (data.get("name") or "").strip() or f"App {appid}"

        price_block = data.get("price_overview")
        if price_block:
            self._remember_currency(price_block.get("currency"))
            price = self._parse_price(price_block)
        else:
            # Free-to-play, unreleased, or not sold in this region. The app
            # EXISTS — it just has no price, so it comes back as an Asset with
            # price=None. Returning None here instead is what told a Dota 2 user
            # their game does not exist, sending them off to re-check a spelling
            # that was already right. Inventing a 0 would be worse: every
            # "below" tracker would fire instantly and forever.
            logger.info("Steam app %s has no price in cc=%s", appid, self._cc)
            price = None

        return Asset(asset_id=appid, title=title, price=price, unit=self.unit)

    # ------------------------------------------------------------------- prices

    async def fetch_prices(self, asset_ids: list[str]) -> dict[str, float]:
        if not asset_ids:
            return {}

        session = await self._get_session()
        out: dict[str, float] = {}

        for i in range(0, len(asset_ids), BATCH_SIZE):
            chunk = asset_ids[i : i + BATCH_SIZE]
            params = {
                "appids": ",".join(chunk),
                # Without this filter Steam returns the whole store payload per
                # app and rate limits kick in almost immediately.
                "filters": "price_overview",
                "cc": self._cc,
            }
            try:
                async with session.get(APPDETAILS, params=params) as resp:
                    if resp.status == 429:
                        logger.warning("Steam rate limited, backing off")
                        await asyncio.sleep(30)
                        continue
                    if resp.status != 200:
                        logger.warning("Steam batch HTTP %s", resp.status)
                        continue
                    payload = await resp.json(content_type=None)
            except (aiohttp.ClientError, ValueError) as e:
                logger.warning("Steam batch failed: %s", e)
                continue

            for appid, entry in (payload or {}).items():
                if not isinstance(entry, dict) or not entry.get("success"):
                    continue
                block = (entry.get("data") or {}).get("price_overview")
                if not block:
                    continue
                self._remember_currency(block.get("currency"))
                price = self._parse_price(block)
                if price is not None:
                    out[str(appid)] = price

            if i + BATCH_SIZE < len(asset_ids):
                await asyncio.sleep(BATCH_PAUSE)

        return out


    # ------------------------------------------------------------------ specials

    async def get_specials(self, min_discount: int = 0) -> list[dict]:
        """Current featured discounts.

        One request covers the whole feed, so this is cheap enough to poll
        daily regardless of how many users subscribe to the digest — the result
        is fetched once and fanned out, never fetched per user.

        Returns the dicts documented on PriceProvider.get_specials.
        """
        session = await self._get_session()
        params = {"cc": self._cc, "l": self._lang}
        try:
            async with session.get(FEATURED, params=params) as resp:
                if resp.status == 429:
                    raise ProviderError("Steam rate limited (429)")
                if resp.status != 200:
                    raise ProviderError(f"Steam specials HTTP {resp.status}")
                payload = await resp.json(content_type=None)
        except aiohttp.ClientError as e:
            raise ProviderError(f"Steam unreachable: {e}") from e
        except ValueError as e:
            raise ProviderError(f"Steam returned non-JSON: {e}") from e

        items = ((payload or {}).get("specials") or {}).get("items") or []
        if not items:
            logger.warning("Steam specials feed came back empty")

        out: list[dict] = []
        for item in items:
            try:
                discount = int(item.get("discount_percent") or 0)
                final = item.get("final_price")
                original = item.get("original_price")
                appid = item.get("id")
            except (TypeError, ValueError):
                continue
            if not appid or discount < min_discount:
                continue
            if not isinstance(final, (int, float)) or final <= 0:
                # Free-to-play or a giveaway — nothing to report a % off.
                continue
            self._remember_currency(item.get("currency"))
            out.append(
                {
                    "asset_id": str(appid),
                    "name": (item.get("name") or "").strip() or f"App {appid}",
                    "url": f"https://store.steampowered.com/app/{appid}/",
                    # Smallest currency unit again: 199900 -> 1999.00
                    "price": float(final) / 100,
                    "old_price": (
                        float(original) / 100
                        if isinstance(original, (int, float)) and original > 0
                        else None
                    ),
                    "discount": discount,
                }
            )

        out.sort(key=lambda x: x["discount"], reverse=True)
        return out
