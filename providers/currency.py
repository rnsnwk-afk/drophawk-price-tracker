"""Official exchange rates from a central bank.

One class, two sources, one registered vertical per source: the Bank of Russia
(rates against RUB) and the National Bank of Kazakhstan (against KZT). They
differ only in URL and parsing, and both answer the whole table in a single
request, so a hundred watched currencies cost exactly one fetch.

**These are daily fixings, not market quotes, and that changes what the bot can
honestly promise.** The number moves once per day. Everything else in this
project assumes a price that wanders between polls: the hysteresis band, the
per-plan evaluation intervals, the whole idea of catching a crossing. Here a
threshold is crossed at most once a day, at whatever hour the bank publishes.

Two consequences, both accepted deliberately rather than papered over:

1. The fetch interval is hourly. Polling a once-a-day number every minute is
   pure waste, and the fixing appears at a time the bank chooses, so hourly is
   what "as soon as it lands" costs.
2. `Limits.premium_eval_interval` buys a Premium user nothing on this vertical.
   They are re-evaluated every minute against a number that changed at
   breakfast. What Premium actually buys here is *more currencies at once* —
   the tracker cap — and the prompt says so rather than implying a speed that
   does not exist.

The Bank of Russia's own host (`cbr.ru`) is unreachable from the deployment
phone — the TLS connection is cut mid-handshake — so the RUB source is
`cbr-xml-daily.ru`, a third-party mirror of the same daily XML. That is a real
dependency on somebody else's server, stated here because there is nothing to
be done about it from this side: if the mirror goes, so does the RUB source.

Rates are quoted per nominal — the Bank of Russia prices JPY per 100 and the
National Bank prices AMD per 10 — so every value is divided by that nominal.
Skipping it publishes a yen at 52 roubles and every threshold built on it is
wrong by two orders of magnitude.
"""
from __future__ import annotations

import json
import logging
import re
import xml.etree.ElementTree as ET

import aiohttp

from .base import Asset, PriceProvider, ProviderError

logger = logging.getLogger(__name__)

# Third-party mirror; the bank's own host does not answer from here. Same daily
# fixing, republished hourly.
CBR_URL = "https://www.cbr-xml-daily.ru/daily_json.js"
NBK_URL = "https://nationalbank.kz/rss/rates_all.xml"

CODE_RE = re.compile(r"^[A-Za-z]{3}$")

# Enough to cover what people type instead of a code. Not a translation table:
# anything missing still resolves by its three-letter code, and the source's own
# names are searched too where it publishes them.
ALIASES = {
    "доллар": "USD", "долар": "USD", "бакс": "USD", "dollar": "USD", "usd": "USD",
    "евро": "EUR", "euro": "EUR",
    "рубль": "RUB", "рубли": "RUB", "руб": "RUB", "rouble": "RUB", "ruble": "RUB",
    "тенге": "KZT", "тг": "KZT", "tenge": "KZT",
    "юань": "CNY", "yuan": "CNY", "cny": "CNY",
    "фунт": "GBP", "pound": "GBP",
    "иена": "JPY", "йена": "JPY", "yen": "JPY",
    "гривна": "UAH", "hryvnia": "UAH",
    "лира": "TRY", "lira": "TRY",
    "франк": "CHF", "franc": "CHF",
    "дирхам": "AED", "dirham": "AED",
}


class CurrencySource:
    """Everything that differs between the two banks, in one place."""

    def __init__(
        self,
        slug: str,
        url: str,
        base: str,
        unit: str,
        popular: tuple[tuple[str, str], ...],
    ) -> None:
        self.slug = slug
        self.url = url
        self.base = base
        self.unit = unit
        self.popular = popular


SOURCES = {
    "cbr": CurrencySource(
        slug="cbr",
        url=CBR_URL,
        base="RUB",
        unit="₽",
        popular=(
            ("USD", "🇺🇸 Доллар"), ("EUR", "🇪🇺 Евро"), ("CNY", "🇨🇳 Юань"),
            ("KZT", "🇰🇿 Тенге"), ("GBP", "🇬🇧 Фунт"), ("TRY", "🇹🇷 Лира"),
        ),
    ),
    "nbk": CurrencySource(
        slug="nbk",
        url=NBK_URL,
        base="KZT",
        unit="₸",
        popular=(
            ("USD", "🇺🇸 Доллар"), ("EUR", "🇪🇺 Евро"), ("RUB", "🇷🇺 Рубль"),
            ("CNY", "🇨🇳 Юань"), ("GBP", "🇬🇧 Фунт"), ("AED", "🇦🇪 Дирхам"),
        ),
    ),
}


class CurrencyProvider(PriceProvider):
    # Set per instance: the two banks are two verticals sharing an
    # implementation, not one vertical with a setting.
    unit = "₽"
    # Rates like 12.8412 need the digits; the base class strips trailing zeros
    # for precisions above 2, so an ordinary 82.61 still reads as money.
    precision = 4

    def __init__(self, source: str, timeout: int = 15) -> None:
        try:
            self._source = SOURCES[source]
        except KeyError:
            raise ValueError(
                f"Unknown currency source {source!r}, expected one of {sorted(SOURCES)}"
            ) from None

        self.slug = self._source.slug
        self.title_key = f"provider.{self.slug}"
        self.prompt_key = f"provider.{self.slug}.prompt"
        self.no_price_key = f"provider.{self.slug}.no_price"
        self.unit = self._source.unit
        self.popular = self._source.popular

        self._timeout = aiohttp.ClientTimeout(total=timeout)
        self._session: aiohttp.ClientSession | None = None
        # Names as the source publishes them, for resolving "доллар США".
        self._names: dict[str, str] = {}

    async def _get_session(self) -> aiohttp.ClientSession:
        if self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession(timeout=self._timeout)
        return self._session

    async def close(self) -> None:
        if self._session and not self._session.closed:
            await self._session.close()

    # ------------------------------------------------------------------ fetching

    async def _load(self) -> dict[str, float]:
        """The whole table, one request, already divided by nominal."""
        session = await self._get_session()
        try:
            async with session.get(self._source.url) as resp:
                if resp.status != 200:
                    raise ProviderError(
                        f"{self.slug} rates HTTP {resp.status}"
                    )
                body = await resp.text()
        except (aiohttp.ClientError, TimeoutError) as e:
            raise ProviderError(f"{self.slug} rates unreachable: {e!r}") from e

        rates = (
            self._parse_cbr(body) if self.slug == "cbr" else self._parse_nbk(body)
        )
        if not rates:
            # An empty table is not "every currency is gone", it is a source
            # that changed shape or a mirror serving something else. Raising
            # keeps the worker from marking every watched currency as failed.
            raise ProviderError(f"{self.slug} returned no rates at all")
        return rates

    def _parse_cbr(self, body: str) -> dict[str, float]:
        try:
            payload = json.loads(body)
        except ValueError as e:
            raise ProviderError(f"cbr mirror returned non-JSON: {e}") from e

        out: dict[str, float] = {}
        for code, entry in (payload.get("Valute") or {}).items():
            if not isinstance(entry, dict):
                continue
            value = entry.get("Value")
            nominal = entry.get("Nominal") or 1
            if not isinstance(value, (int, float)) or value <= 0:
                continue
            try:
                out[code.upper()] = float(value) / float(nominal)
            except (TypeError, ValueError, ZeroDivisionError):
                continue
            name = (entry.get("Name") or "").strip()
            if name:
                self._names[code.upper()] = name
        logger.debug("cbr: %s rates for %s", len(out), payload.get("Date"))
        return out

    def _parse_nbk(self, body: str) -> dict[str, float]:
        try:
            root = ET.fromstring(body)
        except ET.ParseError as e:
            raise ProviderError(f"nbk returned malformed XML: {e}") from e

        out: dict[str, float] = {}
        for item in root.iter("item"):
            code = (item.findtext("title") or "").strip().upper()
            raw = (item.findtext("description") or "").strip()
            quant = (item.findtext("quant") or "1").strip()
            if not CODE_RE.match(code) or not raw:
                continue
            try:
                value = float(raw.replace(",", "."))
                nominal = float(quant.replace(",", ".")) or 1.0
            except ValueError:
                continue
            if value <= 0:
                continue
            out[code] = value / nominal
        return out

    # ------------------------------------------------------------------ resolve

    def _normalise(self, query: str) -> str | None:
        raw = query.strip().lower()
        if not raw:
            return None
        if raw in ALIASES:
            return ALIASES[raw]
        code = raw.upper()
        return code if CODE_RE.match(code) else None

    async def resolve(self, query: str) -> Asset | None:
        rates = await self._load()

        code = self._normalise(query)
        if code is None:
            # Last resort: the source's own names, where it publishes them.
            needle = query.strip().lower()
            if len(needle) >= 3:
                for candidate, name in self._names.items():
                    if needle in name.lower():
                        code = candidate
                        break
        if code is None:
            return None

        if code == self._source.base:
            # "Track RUB in roubles" is not a question with an answer, and it is
            # a thing people type. Saying nothing found beats charting a
            # constant 1.
            logger.info("%s: %s is the base currency, nothing to track",
                        self.slug, code)
            return None

        rate = rates.get(code)
        if rate is None:
            return None
        return Asset(
            asset_id=code,
            title=self._title(code),
            price=rate,
            unit=self.unit,
        )

    def _title(self, code: str) -> str:
        return f"{code}/{self._source.base}"

    async def search_candidates(self, query: str, limit: int = 6) -> list[Asset]:
        """A query here names one currency or none — offering a choice of one
        is a pointless extra tap, so this stays empty as the base class
        intends."""
        return []

    # ------------------------------------------------------------------- prices

    async def fetch_prices(self, asset_ids: list[str]) -> dict[str, float]:
        if not asset_ids:
            return {}
        rates = await self._load()
        wanted = {code.strip().upper() for code in asset_ids}
        # Absent codes stay absent: a currency the bank stopped publishing is a
        # fetch failure for that asset, never a zero.
        return {code: rate for code, rate in rates.items() if code in wanted}
