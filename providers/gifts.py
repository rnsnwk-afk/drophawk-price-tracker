"""Floor prices for Telegram collectible gifts.

READ THIS BEFORE ENABLING.

Unlike Binance, the gift marketplaces (Portals, Tonnel, MRKT, Getgems) do not
publish a stable, documented public price API. Whatever endpoint you point this
at, you are relying on an undocumented interface that can change without notice
and may or may not be intended for third-party use.

So this provider is deliberately built as a thin adapter with one job you must
finish yourself:

  1. Point `GIFTS_API_BASE` at a source you have actually verified by hand.
  2. Adjust `_parse_floor` to that source's response shape.
  3. Confirm the number you extract is the *floor* for the collection you think
     it is. A "price" field on a marketplace can mean last sale, average, or a
     single listing — three different numbers, and users will notice if you
     alert on the wrong one.

Until GIFTS_API_BASE is set the provider stays unregistered and the bot runs
crypto-only. That is the intended default: shipping a vertical that silently
reports wrong prices is worse than shipping one vertical.

The legitimate alternative, if no usable HTTP source exists: read floor prices
from the marketplaces' own *public* channels with a userbot and parse the posts.
That stays inside "reading public data" and avoids hammering an API that was
never offered to you. Subclass this and override `fetch_prices` if you go that
route.
"""
from __future__ import annotations

import asyncio
import logging
import re
from typing import Any

import aiohttp

from .base import Asset, PriceProvider, ProviderError

logger = logging.getLogger(__name__)

SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9\-_]{1,48}$")
BATCH_SIZE = 25
BATCH_PAUSE = 1.0  # be a good citizen; undocumented endpoints have no published limits


class GiftsProvider(PriceProvider):
    slug = "gifts"
    title_key = "provider.gifts"
    prompt_key = "provider.gifts.prompt"
    unit = "TON"
    precision = 2

    def __init__(self, api_base: str, timeout: int = 15) -> None:
        if not api_base:
            raise ProviderError("GiftsProvider requires GIFTS_API_BASE")
        self._base = api_base.rstrip("/")
        self._timeout = aiohttp.ClientTimeout(total=timeout)
        self._session: aiohttp.ClientSession | None = None
        self._titles: dict[str, str] = {}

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

    # ------------------------------------------------------------------ adapter

    def _floor_url(self, collection_slug: str) -> str:
        """CHANGE ME to match your source."""
        return f"{self._base}/collections/{collection_slug}"

    @staticmethod
    def _parse_floor(payload: Any) -> float | None:
        """CHANGE ME to match your source's response shape.

        Returns None rather than guessing. A provider that invents a number
        when it cannot find one produces alerts that are worse than silence.
        """
        if not isinstance(payload, dict):
            return None
        for key in ("floor_price", "floorPrice", "floor", "min_price", "minPrice"):
            value = payload.get(key)
            if value is None and isinstance(payload.get("data"), dict):
                value = payload["data"].get(key)
            if value is None:
                continue
            try:
                price = float(value)
            except (TypeError, ValueError):
                continue
            # Many APIs return nanoton integers. 1 TON = 1e9 nanoton.
            if price > 1_000_000:
                price /= 1_000_000_000
            if price > 0:
                return price
        return None

    @staticmethod
    def _parse_title(payload: Any, fallback: str) -> str:
        if isinstance(payload, dict):
            for key in ("name", "title", "collection_name"):
                value = payload.get(key)
                if isinstance(value, str) and value.strip():
                    return value.strip()
        return fallback

    # ------------------------------------------------------------------ resolve

    @staticmethod
    def _normalise(query: str) -> str | None:
        raw = query.strip().lower()
        raw = raw.replace("https://", "").replace("http://", "")
        raw = raw.replace("t.me/nft/", "").replace("@", "")
        raw = raw.split("?")[0].split("/")[0]
        raw = re.sub(r"[^a-z0-9\-_ ]", "", raw).strip().replace(" ", "-")
        return raw if SLUG_RE.match(raw) else None

    async def resolve(self, query: str) -> Asset | None:
        slug = self._normalise(query)
        if not slug:
            return None
        session = await self._get_session()
        try:
            async with session.get(self._floor_url(slug)) as resp:
                if resp.status == 404:
                    return None
                if resp.status != 200:
                    logger.warning("Gifts resolve HTTP %s for %s", resp.status, slug)
                    return None
                payload = await resp.json(content_type=None)
        except (aiohttp.ClientError, ValueError) as e:
            logger.warning("Gifts resolve failed for %s: %s", slug, e)
            return None

        price = self._parse_floor(payload)
        if price is None:
            logger.warning("No floor price found for %s — check _parse_floor", slug)
            return None
        title = self._parse_title(payload, slug.replace("-", " ").title())
        self._titles[slug] = title
        return Asset(asset_id=slug, title=title, price=price, unit=self.unit)

    # ------------------------------------------------------------------- prices

    async def fetch_prices(self, asset_ids: list[str]) -> dict[str, float]:
        """No bulk endpoint is assumed, so this fans out with throttling.
        If your source does offer a bulk call, replace this whole method —
        the interface exists precisely so the rest of the bot does not care.
        """
        if not asset_ids:
            return {}
        session = await self._get_session()
        out: dict[str, float] = {}

        for i in range(0, len(asset_ids), BATCH_SIZE):
            chunk = asset_ids[i : i + BATCH_SIZE]
            results = await asyncio.gather(
                *(self._fetch_one(session, slug) for slug in chunk),
                return_exceptions=True,
            )
            for slug, result in zip(chunk, results):
                if isinstance(result, Exception):
                    logger.warning("Gift floor fetch failed for %s: %s", slug, result)
                elif result is not None:
                    out[slug] = result
            if i + BATCH_SIZE < len(asset_ids):
                await asyncio.sleep(BATCH_PAUSE)

        return out

    async def _fetch_one(self, session: aiohttp.ClientSession, slug: str) -> float | None:
        async with session.get(self._floor_url(slug)) as resp:
            if resp.status != 200:
                return None
            payload = await resp.json(content_type=None)
        return self._parse_floor(payload)
