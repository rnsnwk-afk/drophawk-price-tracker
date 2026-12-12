"""Stock and ETF prices from Yahoo Finance.

The least official source in this project. There is no documented API, no key,
no terms that cover this use — the endpoints are the ones the Yahoo Finance web
app calls, and they are defended accordingly:

**A browser User-Agent is mandatory.** The default aiohttp one gets HTTP 429 on
every request, immediately, regardless of rate.

**Quotes need a crumb and the cookie that goes with it.** `/v7/finance/quote`
answers HTTP 401 without them. The crumb is fetched once, cached, and re-fetched
exactly once when a request comes back unauthorised — a crumb expires, and
treating that as a hard failure would blind the vertical until a restart.

What this buys is the only real batch endpoint of the four price sources here:
one request covers every watched symbol, and an unknown symbol is simply absent
from the response, which is the semantics the worker already wants.

**Quotes come in the exchange's own currency**, and one request can mix them —
AAPL in USD, BMW.DE in EUR, SBER.ME in RUB, side by side. Thresholds are a bare
REAL with no currency column, so anything not in the configured currency is
skipped with a warning rather than recorded. The alternative is a threshold
written about dollars being compared against roubles, which nothing downstream
could detect.

**A closed market is not a broken feed.** This was the thing I expected to have
to build around and did not: outside trading hours Yahoo keeps returning the
last close with `marketState` set to POST/PREPRE/CLOSED. The price is present,
so nothing is missing, so `mark_fetch_failures` never fires and nobody gets told
the source went blind over a weekend. The only real failure mode left is Yahoo
refusing us wholesale — which is why an auth or transport failure raises
ProviderError for the whole batch instead of quietly returning a short dict that
would mark every symbol as individually broken.
"""
from __future__ import annotations

import asyncio
import logging
import re

import aiohttp

from .base import Asset, PriceProvider, ProviderError

logger = logging.getLogger(__name__)

QUOTE = "https://query1.finance.yahoo.com/v7/finance/quote"
SEARCH = "https://query1.finance.yahoo.com/v1/finance/search"
CRUMB = "https://query1.finance.yahoo.com/v1/test/getcrumb"
# Visiting this is what plants the cookie the crumb is bound to. It answers 404;
# the status is irrelevant, the Set-Cookie header is the point.
COOKIE_SEED = "https://fc.yahoo.com"

BROWSER_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)

# Tickers, including the suffixed and prefixed shapes Yahoo uses for non-US
# listings and indices: BMW.DE, SBER.ME, BRK-B, ^GSPC.
SYMBOL_RE = re.compile(r"^[A-Z0-9][A-Z0-9.\-=^]{0,11}$")

# Yahoo takes long symbol lists; this is well inside what it answers in one go.
BATCH_SIZE = 50
BATCH_PAUSE = 1.0

# Instruments with a price worth tracking. Currencies and crypto are excluded on
# purpose: this bot has verticals for both, and letting them in here would mean
# the same asset priced two different ways depending on which menu was used.
TRACKABLE_TYPES = frozenset({"EQUITY", "ETF", "MUTUALFUND", "INDEX"})

CURRENCY_SYMBOLS = {
    "USD": "$", "EUR": "€", "GBP": "£", "RUB": "₽", "JPY": "¥",
    "CHF": "CHF", "CAD": "C$", "HKD": "HK$", "KZT": "₸",
}


class StocksProvider(PriceProvider):
    slug = "stocks"
    title_key = "provider.stocks"
    prompt_key = "provider.stocks.prompt"
    no_price_key = "provider.stocks.no_price"
    unit = "$"
    precision = 2

    popular = (
        ("AAPL", "🍎 Apple"), ("MSFT", "🪟 Microsoft"), ("NVDA", "🟩 NVIDIA"),
        ("TSLA", "🚗 Tesla"), ("SPY", "📈 S&P 500 ETF"), ("QQQ", "📊 Nasdaq ETF"),
    )

    def __init__(self, currency: str = "USD", timeout: int = 15) -> None:
        self._currency = (currency or "USD").upper()
        self._timeout = aiohttp.ClientTimeout(total=timeout)
        self._session: aiohttp.ClientSession | None = None
        self._crumb: str | None = None
        self._crumb_lock = asyncio.Lock()

        self.unit = CURRENCY_SYMBOLS.get(self._currency, self._currency)
        self.precision = 0 if self._currency in ("JPY", "KRW", "IDR", "CLP") else 2

    async def _get_session(self) -> aiohttp.ClientSession:
        if self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession(
                timeout=self._timeout,
                # Accept stays wide open: the crumb endpoint answers plain text
                # and returns HTTP 406 to a session that demands JSON, which
                # then reads as "Yahoo is blocking us" when it is our own header.
                headers={"User-Agent": BROWSER_UA, "Accept": "*/*"},
                # The crumb is only valid alongside the cookie handed out with
                # it, so the jar has to outlive a single request.
                cookie_jar=aiohttp.CookieJar(),
            )
        return self._session

    async def close(self) -> None:
        if self._session and not self._session.closed:
            await self._session.close()

    # -------------------------------------------------------------------- crumb

    async def _get_crumb(self, force: bool = False) -> str:
        """Fetch and cache the crumb, under a lock.

        The lock matters: without it a cycle that starts several batches at once
        would race a dozen crumb fetches, and Yahoo answers that with a rate
        limit rather than a dozen crumbs.
        """
        async with self._crumb_lock:
            if self._crumb and not force:
                return self._crumb

            session = await self._get_session()
            try:
                # Status ignored on purpose: this 404s and still sets the cookie.
                async with session.get(COOKIE_SEED) as resp:
                    await resp.read()
                async with session.get(CRUMB) as resp:
                    if resp.status != 200:
                        raise ProviderError(f"Yahoo crumb HTTP {resp.status}")
                    crumb = (await resp.text()).strip()
            except (aiohttp.ClientError, TimeoutError) as e:
                raise ProviderError(f"Yahoo unreachable while getting crumb: {e!r}") from e

            if not crumb or len(crumb) > 32 or "<" in crumb:
                # A challenge page or an error body instead of the token.
                raise ProviderError("Yahoo returned no usable crumb")
            self._crumb = crumb
            logger.info("Yahoo crumb acquired")
            return crumb

    async def _quote(self, symbols: list[str]) -> list[dict]:
        """One batched quote request, with a single retry on a stale crumb."""
        session = await self._get_session()

        for attempt in (1, 2):
            crumb = await self._get_crumb(force=attempt == 2)
            params = {"symbols": ",".join(symbols), "crumb": crumb}
            try:
                async with session.get(QUOTE, params=params) as resp:
                    if resp.status in (401, 403) and attempt == 1:
                        # Expired crumb. One forced refresh, then give up —
                        # retrying forever against a source that is refusing us
                        # is how a provider turns into a rate-limit generator.
                        logger.info("Yahoo rejected the crumb, refreshing once")
                        continue
                    if resp.status == 429:
                        raise ProviderError("Yahoo rate limited (429)")
                    if resp.status != 200:
                        raise ProviderError(f"Yahoo quote HTTP {resp.status}")
                    payload = await resp.json(content_type=None)
            except (aiohttp.ClientError, TimeoutError) as e:
                raise ProviderError(f"Yahoo unreachable: {e!r}") from e
            except ValueError as e:
                raise ProviderError(f"Yahoo returned non-JSON: {e}") from e

            response = (payload or {}).get("quoteResponse") or {}
            if response.get("error"):
                raise ProviderError(f"Yahoo quote error: {response['error']}")
            return [q for q in (response.get("result") or []) if isinstance(q, dict)]

        raise ProviderError("Yahoo kept rejecting the crumb")

    # ------------------------------------------------------------------ helpers

    @staticmethod
    def _normalise(query: str) -> str | None:
        """Anything that could be a ticker, for cleaning stored ids."""
        symbol = query.strip().upper()
        return symbol if SYMBOL_RE.match(symbol) else None

    @staticmethod
    def _looks_like_symbol(query: str) -> str | None:
        """Anything a human plainly MEANT as a ticker.

        Upper-casing whatever fits the character class is not enough: "tesla"
        and "apple" both pass it, and treating them as tickers means the name
        search never runs and the user is told their company does not exist.
        The distinguishing evidence is how it was typed — a ticker is written
        in capitals, or carries an exchange suffix or index prefix that a plain
        word never does.
        """
        raw = query.strip()
        if not raw or " " in raw:
            return None
        symbol = raw.upper()
        if not SYMBOL_RE.match(symbol):
            return None
        if raw.isupper() or any(char in raw for char in ".^-="):
            return symbol
        return None

    def _price_of(self, quote: dict, warn: bool = True) -> float | None:
        """The last trade, checked against the configured currency.

        Yahoo prices each listing on its own exchange, so one batch legitimately
        contains three currencies. Converting would mean inventing a rate; the
        honest options are to record it or to skip it, and only skipping keeps
        an existing threshold meaning what it meant when it was set.
        """
        code = (quote.get("currency") or "").upper()
        if code and code != self._currency:
            # A warning when it happens to something already being tracked —
            # that tracker will never update. Only a note when it happens while
            # filtering search results, where foreign listings are the normal
            # case and every query would otherwise log five of them.
            logger.log(
                logging.WARNING if warn else logging.DEBUG,
                "Yahoo prices %s in %s, expected %s — skipped",
                quote.get("symbol"), code, self._currency,
            )
            return None
        value = quote.get("regularMarketPrice")
        if not isinstance(value, (int, float)) or value <= 0:
            return None
        return float(value)

    @staticmethod
    def _title(quote: dict) -> str:
        symbol = quote.get("symbol") or "?"
        name = (quote.get("shortName") or quote.get("longName") or "").strip()
        return f"{symbol} · {name}" if name else str(symbol)

    # ------------------------------------------------------------------ resolve

    async def _search(self, term: str) -> list[dict]:
        session = await self._get_session()
        params = {"q": term, "quotesCount": "10", "newsCount": "0"}
        try:
            async with session.get(SEARCH, params=params) as resp:
                if resp.status == 400:
                    # Yahoo rejects some non-Latin queries outright rather than
                    # returning an empty list.
                    logger.info("Yahoo search rejected %r", term)
                    return []
                if resp.status == 429:
                    raise ProviderError("Yahoo rate limited (429)")
                if resp.status != 200:
                    raise ProviderError(f"Yahoo search HTTP {resp.status}")
                payload = await resp.json(content_type=None)
        except (aiohttp.ClientError, TimeoutError) as e:
            raise ProviderError(f"Yahoo unreachable: {e!r}") from e
        except ValueError as e:
            raise ProviderError(f"Yahoo search returned non-JSON: {e}") from e

        return [
            q for q in ((payload or {}).get("quotes") or [])
            if isinstance(q, dict)
            and q.get("symbol")
            and (q.get("quoteType") or "") in TRACKABLE_TYPES
        ]

    async def search_candidates(self, query: str, limit: int = 6) -> list[Asset]:
        """Listings matching a name, priced.

        Search returns symbols but not prices, so this costs two requests: one
        to find the symbols and one batched quote for all of them. Two, not one
        per candidate — the batch endpoint is what makes offering a choice
        affordable at all.
        """
        term = query.strip()
        if len(term) < 2 or len(term) > 48:
            return []
        # A ticker typed as a ticker is not ambiguous; resolving it directly is
        # one request instead of two.
        if self._looks_like_symbol(term):
            return []

        hits = await self._search(term)
        if not hits:
            return []

        symbols = [h["symbol"] for h in hits[: limit * 2]]
        quotes = await self._quote(symbols)

        out: list[Asset] = []
        for quote in quotes:
            price = self._price_of(quote, warn=False)
            if price is None:
                continue
            out.append(
                Asset(
                    asset_id=str(quote.get("symbol")),
                    title=self._title(quote),
                    price=price,
                    unit=self.unit,
                )
            )
            if len(out) >= limit:
                break
        return out

    async def suggest(self, query: str, limit: int = 5) -> list[Asset]:
        candidates = await self.search_candidates(query, limit)
        if candidates:
            return candidates
        asset = await self.resolve(query)
        return [asset] if asset else []

    async def resolve(self, query: str) -> Asset | None:
        quotes: list[dict] = []

        symbol = self._looks_like_symbol(query)
        if symbol:
            quotes = await self._quote([symbol])

        if not quotes:
            # Either it never looked like a ticker, or it did and Yahoo has no
            # such listing — "TESLA" is both. Falling through to the name search
            # costs one extra request in the miss case and saves telling
            # somebody their company does not exist.
            hits = await self._search(query)
            if not hits:
                return None
            quotes = await self._quote([str(hits[0]["symbol"])])
            if not quotes:
                return None

        quote = quotes[0]
        return Asset(
            asset_id=str(quote.get("symbol") or symbol),
            title=self._title(quote),
            # None when the listing is quoted in another currency: it exists,
            # but this bot cannot put a threshold on it.
            price=self._price_of(quote),
            unit=self.unit,
        )

    # ------------------------------------------------------------------- prices

    async def fetch_prices(self, asset_ids: list[str]) -> dict[str, float]:
        if not asset_ids:
            return {}

        symbols = [s for s in (self._normalise(a) for a in asset_ids) if s]
        out: dict[str, float] = {}

        for i in range(0, len(symbols), BATCH_SIZE):
            chunk = symbols[i : i + BATCH_SIZE]
            # No try/except: a failure here is Yahoo refusing the whole request,
            # not these particular symbols being unpriceable. Letting it raise
            # backs the worker off and leaves the trackers alone, where
            # swallowing it would report every watched symbol as blind.
            for quote in await self._quote(chunk):
                symbol = str(quote.get("symbol") or "")
                price = self._price_of(quote)
                if symbol and price is not None:
                    out[symbol] = price

            if i + BATCH_SIZE < len(symbols):
                await asyncio.sleep(BATCH_PAUSE)

        return out
