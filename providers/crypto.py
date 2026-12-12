"""Crypto prices.

`/api/v3/ticker/price` returns every symbol in a single response, which makes
the batch contract trivially cheap: one request per cycle covers every asset
any user is watching. The whole ticker is cached in memory and refreshed on the
worker cadence.

Two exchanges serve that endpoint identically, so the second is a true mirror
rather than an adapter — see TICKER_SOURCES for why that matters and why a coin
database is NOT an acceptable substitute.

CoinGecko covers the long tail Binance does not list, under `cg:` asset ids. Its
free tier is rate limited (roughly 10-30 requests per minute), so it is touched
only for those and only in batches.
"""
from __future__ import annotations

import asyncio
import logging
import time

import aiohttp

from .base import Asset, PriceProvider, ProviderError

logger = logging.getLogger(__name__)

# Ticker mirrors, tried in order. Both return the SAME shape —
# [{"symbol": "SOLUSDT", "price": "..."}] — and, crucially, the same symbol
# names, so a mirror needs no translation table and no guessing: SOLUSDT on
# either exchange is the same pair.
#
# The mirror is not a nicety. Binance answers HTTP 451 from some countries —
# a legal block, not an outage, so retrying it forever gets nowhere and every
# tracker on the crypto vertical goes quiet.
#
# Resist the temptation to fall back to a coin DATABASE keyed by ticker.
# Tried that: CoinGecko's search reports the ticker of `the-open-network` as
# GRAM, so GRAM/USDT got priced at TON's price. Tickers are not unique and the
# directories disagree about them; an exchange pair is unambiguous by
# construction.
TICKER_SOURCES = (
    ("binance", "https://api.binance.com/api/v3/ticker/price"),
    ("mexc", "https://api.mexc.com/api/v3/ticker/price"),
)
COINGECKO_SIMPLE = "https://api.coingecko.com/api/v3/simple/price"
COINGECKO_SEARCH = "https://api.coingecko.com/api/v3/search"

QUOTES = ("USDT", "USDC", "FDUSD", "BUSD")
TICKER_TTL = 30  # seconds; the worker runs at 60s, so this is never stale in practice

# Coins offered as buttons in the wizard. Every symbol here was checked against
# the live Binance ticker — a button that leads to "not found" is worse than no
# button, and a delisted pair fails exactly that way. Recheck after editing:
#
#   curl -s https://api.binance.com/api/v3/ticker/price | grep -o '"BTCUSDT"'
#
# Ordered roughly by how often people actually track them, because the first
# page is the only one most users will look at. Anything absent is still
# reachable by typing the ticker.
POPULAR = (
    "BTC", "ETH", "SOL", "XRP", "TON", "DOGE",
    "BNB", "ADA", "TRX", "AVAX", "LINK", "DOT",
    "SUI", "LTC", "BCH", "NEAR", "APT", "UNI",
    "ATOM", "ARB", "OP", "PEPE", "SHIB", "INJ",
    "ICP", "ETC", "XLM", "HBAR", "FIL", "TAO",
    "SEI", "RENDER",
)


class CryptoProvider(PriceProvider):
    slug = "crypto"
    title_key = "provider.crypto"
    prompt_key = "provider.crypto.prompt"
    unit = "$"
    precision = 4
    # The button shows the bare coin; the asset id keeps the quote, because that
    # is what Binance and every downstream fetch are keyed on.
    popular = tuple((f"{coin}USDT", coin) for coin in POPULAR)

    def __init__(self, timeout: int = 15) -> None:
        self._timeout = aiohttp.ClientTimeout(total=timeout)
        self._session: aiohttp.ClientSession | None = None
        self._ticker: dict[str, float] = {}
        self._ticker_at: float = 0.0
        self._lock = asyncio.Lock()
        self._source = ""

    async def _get_session(self) -> aiohttp.ClientSession:
        if self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession(timeout=self._timeout)
        return self._session

    async def close(self) -> None:
        if self._session and not self._session.closed:
            await self._session.close()

    # ------------------------------------------------------------------- ticker

    async def _refresh_ticker(self, force: bool = False) -> dict[str, float]:
        """The whole ticker from the first mirror that answers.

        One lock, so a burst of concurrent resolves triggers one HTTP call.
        Sources are tried in order and the first usable one wins; which one is
        in use is logged whenever it changes, because "prices are stale" and
        "we are on the backup exchange" look identical from the outside.
        """
        async with self._lock:
            if not force and self._ticker and time.time() - self._ticker_at < TICKER_TTL:
                return self._ticker

            session = await self._get_session()
            problems: list[str] = []

            for name, url in TICKER_SOURCES:
                try:
                    async with session.get(url) as resp:
                        if resp.status != 200:
                            problems.append(f"{name} HTTP {resp.status}")
                            continue
                        data = await resp.json(content_type=None)
                except (aiohttp.ClientError, ValueError) as e:
                    problems.append(f"{name} unreachable: {e}")
                    continue

                ticker: dict[str, float] = {}
                for item in data or []:
                    try:
                        ticker[item["symbol"]] = float(item["price"])
                    except (KeyError, TypeError, ValueError):
                        continue
                if not ticker:
                    problems.append(f"{name} returned an empty ticker")
                    continue

                if name != self._source:
                    logger.warning(
                        "Crypto ticker source is now %s (%s symbols). Earlier: %s",
                        name, len(ticker), "; ".join(problems) or "-",
                    )
                    self._source = name
                self._ticker = ticker
                self._ticker_at = time.time()
                return ticker

            raise ProviderError("; ".join(problems) or "no ticker source answered")

    # ------------------------------------------------------------------ resolve

    async def resolve(self, query: str) -> Asset | None:
        raw = query.strip().upper().replace(" ", "").replace("/", "").replace("-", "")
        if not raw or len(raw) > 24 or not raw.isalnum():
            return None

        try:
            ticker = await self._refresh_ticker()
        except ProviderError as e:
            logger.warning("No exchange ticker, trying CoinGecko: %s", e)
            return await self._resolve_coingecko(query)

        # Exact symbol, e.g. the user typed BTCUSDT
        if raw in ticker:
            return Asset(asset_id=raw, title=self._pretty(raw), price=ticker[raw])

        # Bare coin, e.g. BTC -> first listed quote pair
        for quote in QUOTES:
            candidate = f"{raw}{quote}"
            if candidate in ticker:
                return Asset(
                    asset_id=candidate,
                    title=self._pretty(candidate),
                    price=ticker[candidate],
                )

        return await self._resolve_coingecko(query)

    async def suggest(self, query: str, limit: int = 5) -> list[Asset]:
        raw = query.strip().upper().replace(" ", "")
        if len(raw) < 2:
            return []
        try:
            ticker = await self._refresh_ticker()
        except ProviderError:
            return []
        matches = [
            s for s in ticker
            if s.startswith(raw) and any(s.endswith(q) for q in QUOTES)
        ]
        matches.sort(key=len)
        return [
            Asset(asset_id=s, title=self._pretty(s), price=ticker[s])
            for s in matches[:limit]
        ]

    @staticmethod
    def _pretty(symbol: str) -> str:
        for quote in QUOTES:
            if symbol.endswith(quote):
                return f"{symbol[: -len(quote)]}/{quote}"
        return symbol

    # ---------------------------------------------------------------- coingecko

    async def _resolve_coingecko(self, query: str) -> Asset | None:
        session = await self._get_session()
        try:
            async with session.get(COINGECKO_SEARCH, params={"query": query.strip()}) as resp:
                if resp.status != 200:
                    return None
                data = await resp.json()
        except (aiohttp.ClientError, ValueError):
            return None

        coins = data.get("coins") or []
        if not coins:
            return None
        coin = coins[0]
        coin_id = coin.get("id")
        if not coin_id:
            return None
        prices = await self._coingecko_prices([f"cg:{coin_id}"])
        symbol = (coin.get("symbol") or coin_id).upper()
        return Asset(
            asset_id=f"cg:{coin_id}",
            title=f"{symbol} ({coin.get('name', coin_id)})",
            price=prices.get(f"cg:{coin_id}"),
        )

    async def _coingecko_prices(self, asset_ids: list[str]) -> dict[str, float]:
        ids = [aid[3:] for aid in asset_ids if aid.startswith("cg:")]
        if not ids:
            return {}
        out: dict[str, float] = {}
        session = await self._get_session()
        # Chunked to keep the URL short and stay inside the free rate limit.
        for i in range(0, len(ids), 100):
            chunk = ids[i : i + 100]
            try:
                async with session.get(
                    COINGECKO_SIMPLE,
                    params={"ids": ",".join(chunk), "vs_currencies": "usd"},
                ) as resp:
                    if resp.status == 429:
                        logger.warning("CoinGecko rate limited, backing off")
                        await asyncio.sleep(5)
                        continue
                    if resp.status != 200:
                        continue
                    data = await resp.json()
            except (aiohttp.ClientError, ValueError) as e:
                logger.warning("CoinGecko batch failed: %s", e)
                continue
            for coin_id, payload in data.items():
                usd = payload.get("usd")
                if usd is not None:
                    out[f"cg:{coin_id}"] = float(usd)
            if i + 100 < len(ids):
                await asyncio.sleep(2)
        return out

    # ------------------------------------------------------------------- prices

    async def fetch_prices(self, asset_ids: list[str]) -> dict[str, float]:
        if not asset_ids:
            return {}
        binance_ids = [a for a in asset_ids if not a.startswith("cg:")]
        gecko_ids = [a for a in asset_ids if a.startswith("cg:")]

        out: dict[str, float] = {}
        if binance_ids:
            try:
                ticker = await self._refresh_ticker(force=True)
                out.update({aid: ticker[aid] for aid in binance_ids if aid in ticker})
            except ProviderError as e:
                logger.error("Binance fetch failed: %s", e)

        if gecko_ids:
            out.update(await self._coingecko_prices(gecko_ids))
        return out
