"""Marketplace prices — Wildberries.

READ THIS BEFORE ENABLING.

Wildberries has no public, documented API for reading other sellers' product
prices. The endpoint used below is the one their own web frontend calls. It is
undocumented, unversioned, and can change or start refusing you at any moment.
That is a materially different footing from Binance, and the code treats it
that way: every failure is survivable and nothing is assumed.

What this means in practice:

  1. **Verify the endpoint by hand before trusting it.** Open a product page,
     watch the network tab, confirm the request shape still matches. If it
     doesn't, fix `_price_url` and `_parse_item` — those two methods are the
     entire adapter surface.
  2. **Expect to maintain this.** Unlike the crypto provider, this one WILL
     break eventually. Budget for that rather than being surprised.
  3. **Prices are in kopecks in the raw response.** Reporting a price 100x too
     high is the kind of bug users notice immediately and never forgive.
  4. **Be a good citizen.** Requests are batched and paced. Hammering an
     endpoint that was never offered to you is how it gets closed for everyone.

If it stops working, the honest fallback is to disable the vertical rather than
serve users prices you cannot vouch for. A tracker that alerts on a wrong price
is worse than one that admits it has no data.
"""
from __future__ import annotations

import asyncio
import logging
import re

import aiohttp

from .base import Asset, PriceProvider, ProviderError

logger = logging.getLogger(__name__)

DEFAULT_BASE = "https://card.wb.ru/cards/v2/detail"

# Wildberries article numbers ("nm") are numeric ids of a sane length.
NM_RE = re.compile(r"^\d{5,12}$")

# The endpoint accepts many ids per call, which is what makes the batch
# contract cheap here. Kept conservative on purpose.
BATCH_SIZE = 50
BATCH_PAUSE = 1.0
DEST = "-1257786"  # region code; affects price and availability


class MarketplaceProvider(PriceProvider):
    slug = "wb"
    title_key = "provider.wb"
    prompt_key = "provider.wb.prompt"
    unit = "₽"
    precision = 0

    def __init__(self, api_base: str = "", timeout: int = 15) -> None:
        self._base = (api_base or DEFAULT_BASE).rstrip("/")
        self._timeout = aiohttp.ClientTimeout(total=timeout)
        self._session: aiohttp.ClientSession | None = None
        self._warned_403 = False

    async def _get_session(self) -> aiohttp.ClientSession:
        if self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession(
                timeout=self._timeout,
                headers={
                    "Accept": "*/*",
                    "Accept-Language": "ru-RU,ru;q=0.9",
                    # The endpoint is the site's own frontend API. Without the
                    # full set of browser headers it answers 403 — Origin and
                    # Referer matter as much as the User-Agent.
                    "User-Agent": (
                        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                        "AppleWebKit/537.36 (KHTML, like Gecko) "
                        "Chrome/120.0.0.0 Safari/537.36"
                    ),
                    "Origin": "https://www.wildberries.ru",
                    "Referer": "https://www.wildberries.ru/",
                },
            )
        return self._session

    async def close(self) -> None:
        if self._session and not self._session.closed:
            await self._session.close()

    # ------------------------------------------------------------------ adapter

    def _price_url(self) -> str:
        """CHANGE ME if the endpoint shape changes."""
        return self._base

    @staticmethod
    def _extract_nm(query: str) -> str | None:
        """Accepts a bare article number or any Wildberries product URL."""
        raw = query.strip()
        match = re.search(r"/catalog/(\d+)/", raw) or re.search(r"\bnm=(\d+)", raw)
        if match:
            raw = match.group(1)
        raw = re.sub(r"\D", "", raw)
        return raw if NM_RE.match(raw) else None

    @staticmethod
    def _parse_item(item: dict) -> tuple[float | None, str]:
        """Pull (price, title) out of one product entry.

        Returns None for the price rather than guessing. A provider that
        invents a number produces alerts worse than silence.
        """
        title = (item.get("name") or "").strip() or str(item.get("id", ""))

        # The current shape nests prices under sizes[].price. Older responses
        # put salePriceU on the item itself — both are handled, and neither is
        # assumed present.
        candidates: list[float] = []
        for size in item.get("sizes") or []:
            price_block = size.get("price") or {}
            for key in ("total", "product"):
                value = price_block.get(key)
                if isinstance(value, (int, float)) and value > 0:
                    candidates.append(float(value))
        for key in ("salePriceU", "priceU"):
            value = item.get(key)
            if isinstance(value, (int, float)) and value > 0:
                candidates.append(float(value))

        if not candidates:
            return None, title

        # Raw values are in kopecks. Reporting rubles 100x too high is the kind
        # of bug users notice on the first alert.
        return min(candidates) / 100, title

    # ------------------------------------------------------------------ resolve

    async def resolve(self, query: str) -> Asset | None:
        nm = self._extract_nm(query)
        if not nm:
            return None
        prices = await self._fetch([nm], want_titles=True)
        entry = prices.get(nm)
        if entry is None:
            return None
        price, title = entry
        if price is None:
            return None
        return Asset(asset_id=nm, title=title or nm, price=price, unit=self.unit)

    # ------------------------------------------------------------------- prices

    async def fetch_prices(self, asset_ids: list[str]) -> dict[str, float]:
        if not asset_ids:
            return {}
        out: dict[str, float] = {}
        for i in range(0, len(asset_ids), BATCH_SIZE):
            chunk = asset_ids[i : i + BATCH_SIZE]
            try:
                batch = await self._fetch(chunk)
            except ProviderError as e:
                logger.error("WB batch failed: %s", e)
                continue
            for nm, (price, _) in batch.items():
                if price is not None:
                    out[nm] = price
            if i + BATCH_SIZE < len(asset_ids):
                await asyncio.sleep(BATCH_PAUSE)
        return out

    async def _fetch(
        self, nms: list[str], want_titles: bool = False
    ) -> dict[str, tuple[float | None, str]]:
        session = await self._get_session()
        params = {
            "appType": "1",
            "curr": "rub",
            "dest": DEST,
            "spp": "30",
            "nm": ";".join(nms),
        }
        try:
            async with session.get(self._price_url(), params=params) as resp:
                if resp.status == 403:
                    # The endpoint is refusing us outright. This is not a bad
                    # article number, and telling the user "not found" would
                    # send them hunting for a mistake they did not make.
                    raise ProviderError(
                        "WB refused the request (403). The undocumented endpoint "
                        "has changed or is blocking this host — see the module docstring."
                    )
                if resp.status != 200:
                    raise ProviderError(f"WB HTTP {resp.status}")
                payload = await resp.json(content_type=None)
        except aiohttp.ClientError as e:
            raise ProviderError(f"WB unreachable: {e}") from e
        except ValueError as e:
            raise ProviderError(f"WB returned non-JSON: {e}") from e

        products = (payload.get("data") or {}).get("products") or []
        if not products:
            logger.warning("WB returned no products for %s — check _parse_item", nms[:3])

        result: dict[str, tuple[float | None, str]] = {}
        for item in products:
            nm = str(item.get("id", ""))
            if not nm:
                continue
            result[nm] = self._parse_item(item)
        return result
