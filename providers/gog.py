"""GOG game prices via the public store API.

The closest sibling to the Steam provider: two public endpoints, no key, no
anti-bot challenge, and a catalogue search that already carries a price so
listing candidates costs one request rather than one per game.

Three things differ from Steam, and each of them decides whether the numbers
in the database mean anything:

**Currency is chosen, not observed.** Steam answers one price in one currency
and the provider simply reads it back. GOG answers a *list* — `countryCode=PL`
returns PLN, EUR and USD side by side — so somebody has to pick. This provider
picks by currency code and never by position; see `_select_price`.

**The two endpoints disagree about what a wrong currency is.** The prices one
refuses it properly — HTTP 400 with `{"message": "Currency PLN is not supported
in US"}` — so it is raised, not retried; no amount of backoff fixes an env var.
The catalogue one just ignores a `currencyCode` it dislikes and prices
everything in USD with a straight face, HTTP 200, no message. So catalogue
prices are trusted only after their currency code is read back and checked.

**Both parameters are case sensitive.** `countryCode=us&currency=usd` is an
HTTP 400; only `US`/`USD` work. `GOG_CC` defaults to whatever `STEAM_CC` is,
which is lower case, so normalising here is not optional.

Free games and free DLC come back as `0 USD`, exactly the trap Steam sets with
missing `price_overview`: they resolve to an Asset with `price=None`, never to
zero, because a zero makes every "below" tracker fire instantly and forever.
"""
from __future__ import annotations

import asyncio
import logging
import re

import aiohttp

from .base import Asset, PriceProvider, ProviderError

logger = logging.getLogger(__name__)

# Search. Carries title AND price per hit, which is what makes candidate lists
# affordable — the same trick storesearch allows on Steam.
CATALOG = "https://catalog.gog.com/v1/catalog"
# Batch prices by id. Verified to answer 96 ids in one 25KB response.
PRICES = "https://api.gog.com/products/prices"
# Title by id. The catalogue cannot search by id — querying one returns zero
# products — so a bare id needs its own lookup.
PRODUCT = "https://api.gog.com/products"

# GOG product ids are long numerics. Deliberately not a loose \d+: a title like
# "Warhammer 40000" must fall through to the name search instead of being read
# as an id, which is the mistake that tells a user their game does not exist.
ID_RE = re.compile(r"^\d{6,12}$")
# Store links carry a slug, not an id: gog.com/en/game/cyberpunk_2077
STORE_URL_RE = re.compile(r"gog\.com/(?:[a-z]{2}/)?game/([a-z0-9_]+)", re.I)
# "799 USD" — minor units plus the code, in one string.
AMOUNT_RE = re.compile(r"^(\d+)\s+([A-Z]{3})$")

# Kept local rather than imported from the Steam provider: the two stores
# support different currency sets, and a provider that reaches into another
# provider is the first step to the registry meaning nothing.
CURRENCY_SYMBOLS = {
    "USD": "$", "EUR": "€", "GBP": "£", "PLN": "zł", "RUB": "₽",
    "CAD": "C$", "AUD": "A$", "CHF": "CHF", "JPY": "¥", "CNY": "¥",
}

# Well inside what the endpoint tolerates while keeping requests few.
BATCH_SIZE = 50
BATCH_PAUSE = 1.0

# Bundles and DLC are priceable and people do watch them; "extras" (soundtracks
# sold as files) mostly are not, and clutter a six-item candidate list.
PRODUCT_TYPES = "in:game,pack,dlc"

# Words too common to prove a hit is relevant on their own — "the" matches half
# the catalogue.
STOPWORDS = frozenset({"the", "a", "an", "of", "and", "for", "to", "in", "on"})


class GogProvider(PriceProvider):
    slug = "gog"
    title_key = "provider.gog"
    prompt_key = "provider.gog.prompt"
    no_price_key = "provider.gog.no_price"
    unit = "$"
    precision = 2
    supports_digest = True

    def __init__(
        self,
        cc: str = "US",
        currency: str = "USD",
        locale: str = "en-US",
        timeout: int = 15,
    ) -> None:
        # Upper case or HTTP 400 — see the module docstring.
        self._cc = (cc or "US").upper()
        self._currency = (currency or "USD").upper()
        self._locale = locale
        self._timeout = aiohttp.ClientTimeout(total=timeout)
        self._session: aiohttp.ClientSession | None = None

        self.unit = CURRENCY_SYMBOLS.get(self._currency, self._currency)
        self.precision = 0 if self._currency in ("JPY", "KRW", "IDR", "CLP") else 2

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
    def _extract_id(query: str) -> str | None:
        """A bare product id, or None. Store links carry a slug, not an id, so
        they are handled by `_slug_from_url` and go through the search."""
        raw = query.strip()
        return raw if ID_RE.match(raw) else None

    @staticmethod
    def _slug_from_url(query: str) -> str | None:
        """gog.com/en/game/cyberpunk_2077 -> "cyberpunk 2077".

        The slug is not an id and there is no endpoint that trades one for the
        other, but underscores-to-spaces turns it into exactly the search term
        the user would have typed.
        """
        match = STORE_URL_RE.search(query.strip())
        if not match:
            return None
        return match.group(1).replace("_", " ").strip()

    def _select_price(self, prices: list, product_id: str) -> float | None:
        """Pick the entry whose currency code matches the configured one.

        By code, deliberately, never `prices[0]`. GOG returns several currencies
        for one product — countryCode=PL answers PLN, EUR and USD together — and
        the order is the API's business, not a contract. Thresholds in
        `trackers` are a bare REAL with no currency column, so the day GOG
        reorders that list every stored threshold silently changes meaning:
        "alert me under 60" was written about dollars and would start being
        judged against złoty. Nothing would error, no alert would look wrong,
        and the bot would simply fire at the wrong prices forever.

        A missing match returns None rather than falling back to another
        currency, for the same reason: a price in the wrong currency is worse
        than no price, because only one of the two is visible as a problem.
        """
        for entry in prices or []:
            if not isinstance(entry, dict):
                continue
            code = ((entry.get("currency") or {}).get("code") or "").upper()
            if code != self._currency:
                continue
            amount = self._parse_amount(entry.get("finalPrice"))
            if amount is None:
                logger.info(
                    "GOG product %s is free or unpriced in %s", product_id, self._currency
                )
            return amount

        if prices:
            logger.warning(
                "GOG product %s priced in %s, not the configured %s — skipped",
                product_id,
                [((p.get("currency") or {}).get("code")) for p in prices],
                self._currency,
            )
        return None

    @staticmethod
    def _parse_amount(raw) -> float | None:
        """"799 USD" -> 7.99. Zero and unparseable both mean "no price".

        Free games and free DLC are priced `0 USD` here. Returning 0.0 would
        arm every "below" tracker permanently; None says "exists, not
        priceable", which is a different answer the caller renders differently.
        """
        if not isinstance(raw, str):
            return None
        match = AMOUNT_RE.match(raw.strip())
        if not match:
            return None
        minor = int(match.group(1))
        return minor / 100 if minor > 0 else None

    def _money_from_catalog(self, price_block: dict, product_id: str) -> float | None:
        """Price out of a catalogue hit, trusted only if the currency matches.

        The catalogue silently ignores a `currencyCode` it does not support for
        the country and prices in USD instead — HTTP 200, no message, no hint.
        Reading `amount` without checking `currency` is how a threshold set from
        a search result ends up denominated differently from the one the price
        worker later compares it against.
        """
        money = (price_block or {}).get("finalMoney") or {}
        code = (money.get("currency") or "").upper()
        if code != self._currency:
            if code:
                logger.warning(
                    "GOG catalogue answered %s for product %s, expected %s — "
                    "check GOG_CC/GOG_CURRENCY",
                    code, product_id, self._currency,
                )
            return None
        try:
            amount = float(money.get("amount"))
        except (TypeError, ValueError):
            return None
        return amount if amount > 0 else None

    @staticmethod
    def _relevant(term: str, product: dict) -> bool:
        """Does this hit have anything to do with what was typed?

        GOG's `like:` search never says "no". Asked for "half-life" it answers
        328 products led by Vampyr; asked for pure nonsense it still returns ten
        games it thinks you might like. Steam's search returns an empty list and
        the wizard says "no such game" — here that answer has to be produced
        locally, or a typo silently becomes a tracker on an unrelated game and
        the user finds out when an alert arrives about something they never
        watched.

        The bar: one word of the query, three letters or longer and not a
        stopword, has to actually occur in the title or slug. Deliberately
        forgiving about word order and punctuation, deliberately unforgiving
        about hits sharing nothing with the query. A typo now reads as "not
        found", which is a worse search than Steam's but an honest one.
        """
        haystack = re.sub(r"[^a-z0-9]+", " ", (
            f"{product.get('title') or ''} {product.get('slug') or ''}"
        ).lower())
        words = [w for w in re.split(r"[^a-z0-9]+", term.lower()) if len(w) >= 3]
        meaningful = [w for w in words if w not in STOPWORDS]
        # A query made of nothing but stopwords has no strong word to test, so
        # fall back to the weak ones rather than refusing everything.
        return any(w in haystack for w in (meaningful or words))

    async def _catalog_search(self, term: str, limit: int) -> list[dict]:
        session = await self._get_session()
        params = {
            "limit": str(max(1, min(limit, 48))),
            "query": f"like:{term}",
            "order": "desc:score",
            "productType": PRODUCT_TYPES,
            "page": "1",
            "countryCode": self._cc,
            "locale": self._locale,
            "currencyCode": self._currency,
        }
        # A search that could not run raises rather than returning nothing.
        # GOG has one search endpoint and no fallback, so an empty list here is
        # read by every caller as "no such game" — which is a different thing
        # from "the request failed", and the user is told something different
        # for each. This is the mistake the Steam provider documents at length.
        try:
            async with session.get(CATALOG, params=params) as resp:
                if resp.status != 200:
                    raise ProviderError(f"GOG catalogue HTTP {resp.status}")
                payload = await resp.json(content_type=None)
        except (aiohttp.ClientError, TimeoutError) as e:
            raise ProviderError(f"GOG catalogue unreachable: {e!r}") from e
        except ValueError as e:
            raise ProviderError(f"GOG catalogue returned non-JSON: {e}") from e

        products = (payload or {}).get("products") or []
        relevant = [p for p in products if self._relevant(term, p)]
        if not relevant:
            logger.info(
                "GOG catalogue found nothing for %r (%s irrelevant hits discarded)",
                term, len(products),
            )
        return relevant

    # ----------------------------------------------------------------- specials

    async def get_specials(self, min_discount: int = 0) -> list[dict]:
        """The deepest discounts in the store, in one request.

        `discounted=eq:true` with `order=desc:discount` means the page that
        arrives first is already the interesting one — no scanning the 4000+
        discounted products to find the good ones, which is what would make this
        too expensive to run daily. One page is one request and covers any
        threshold a user would set.

        Prices are read through the same currency check as everywhere else in
        this provider: the catalogue answers 200 and silently switches to USD
        when it dislikes the configured currency, and a digest quoting the
        wrong currency is a worse lie than a digest that did not arrive.
        """
        session = await self._get_session()
        params = {
            "limit": "48",
            "order": "desc:discount",
            "discounted": "eq:true",
            # Games and bundles only. Nobody sets an alert on a discounted
            # soundtrack, and DLC would crowd out the games in a ten-item list.
            "productType": "in:game,pack",
            "page": "1",
            "countryCode": self._cc,
            "locale": self._locale,
            "currencyCode": self._currency,
        }
        try:
            async with session.get(CATALOG, params=params) as resp:
                if resp.status != 200:
                    raise ProviderError(f"GOG specials HTTP {resp.status}")
                payload = await resp.json(content_type=None)
        except (aiohttp.ClientError, TimeoutError) as e:
            raise ProviderError(f"GOG specials unreachable: {e!r}") from e
        except ValueError as e:
            raise ProviderError(f"GOG specials returned non-JSON: {e}") from e

        products = (payload or {}).get("products") or []
        if not products:
            logger.warning("GOG specials feed came back empty")

        out: list[dict] = []
        for product in products:
            product_id = str(product.get("id") or "")
            if not product_id:
                continue
            price_block = product.get("price") or {}
            price = self._money_from_catalog(price_block, product_id)
            if price is None:
                continue

            # "-95%" -> 95. A product in the discounted list with no readable
            # discount is not worth guessing about.
            discount = 0
            raw = (price_block.get("discount") or "").strip()
            if raw:
                digits = re.sub(r"[^\d]", "", raw)
                discount = int(digits) if digits else 0
            if discount < min_discount or discount <= 0:
                continue

            base = (price_block.get("baseMoney") or {}).get("amount")
            try:
                old_price = float(base) if base is not None else None
            except (TypeError, ValueError):
                old_price = None

            out.append(
                {
                    "asset_id": product_id,
                    "name": (product.get("title") or "").strip() or f"Product {product_id}",
                    "price": price,
                    "old_price": old_price,
                    "discount": discount,
                    "url": (product.get("storeLink") or "").strip()
                    or f"https://www.gog.com/game/{product.get('slug', '')}",
                }
            )

        out.sort(key=lambda item: item["discount"], reverse=True)
        return out

    # ------------------------------------------------------------------ resolve

    async def search_candidates(self, query: str, limit: int = 6) -> list[Asset]:
        """Everything the query could mean, priced, in one request.

        GOG's catalogue is full of near-identical names — "Cyberpunk 2077", the
        Ultimate Edition, Phantom Liberty and a free REDmod tool all answer to
        "cyberpunk" — so picking one silently is exactly the guess the base
        class warns about. Unpriced hits are dropped: a button that cannot
        become a tracker is worse than one fewer option.
        """
        if self._extract_id(query):
            return []
        term = self._slug_from_url(query) or query.strip()
        if len(term) < 2 or len(term) > 64:
            return []

        out: list[Asset] = []
        for product in await self._catalog_search(term, limit * 2):
            product_id = str(product.get("id") or "")
            if not product_id:
                continue
            price = self._money_from_catalog(product.get("price") or {}, product_id)
            if price is None:
                continue
            out.append(
                Asset(
                    asset_id=product_id,
                    title=(product.get("title") or "").strip() or f"Product {product_id}",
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
        product_id = self._extract_id(query)
        if product_id:
            return await self._resolve_by_id(product_id)

        term = self._slug_from_url(query) or query.strip()
        if len(term) < 2 or len(term) > 64:
            return None

        products = [p for p in await self._catalog_search(term, 8) if p.get("id")]
        if not products:
            return None

        # Prefer a hit that can actually carry a threshold. GOG ranks free
        # tooling alongside the game it belongs to — "The Witcher 3" comes back
        # led by the free REDkit editor — and resolving to that means telling
        # someone their game has no price while the game is right there in the
        # same response.
        priced = [
            (p, self._money_from_catalog(p.get("price") or {}, str(p["id"])))
            for p in products
        ]
        product, price = next(
            ((p, v) for p, v in priced if v is not None),
            # Nothing priced: keep the top hit and let it through without a
            # price. The game exists, which is a different answer from "no such
            # game" and the caller renders it differently.
            (products[0], None),
        )
        product_id = str(product["id"])
        return Asset(
            asset_id=product_id,
            title=(product.get("title") or "").strip() or f"Product {product_id}",
            price=price,
            unit=self.unit,
        )

    async def _resolve_by_id(self, product_id: str) -> Asset | None:
        """Title and price for a bare id, which the catalogue cannot search."""
        session = await self._get_session()
        try:
            async with session.get(f"{PRODUCT}/{product_id}") as resp:
                if resp.status == 404:
                    return None
                if resp.status == 429:
                    raise ProviderError("GOG rate limited")
                if resp.status != 200:
                    raise ProviderError(f"GOG HTTP {resp.status}")
                payload = await resp.json(content_type=None)
        except (aiohttp.ClientError, TimeoutError) as e:
            # TimeoutError is the builtin one on a total timeout and is not a
            # ClientError, so it has to be named or a slow network reaches the
            # handler as an unclassified failure and reads as "no such game".
            raise ProviderError(f"GOG unreachable: {e!r}") from e
        except ValueError as e:
            raise ProviderError(f"GOG returned non-JSON: {e}") from e

        title = ((payload or {}).get("title") or "").strip() or f"Product {product_id}"
        prices = await self.fetch_prices([product_id])
        return Asset(
            asset_id=product_id,
            title=title,
            price=prices.get(product_id),
            unit=self.unit,
        )

    # ------------------------------------------------------------------- prices

    async def fetch_prices(self, asset_ids: list[str]) -> dict[str, float]:
        if not asset_ids:
            return {}

        session = await self._get_session()
        out: dict[str, float] = {}

        for i in range(0, len(asset_ids), BATCH_SIZE):
            chunk = asset_ids[i : i + BATCH_SIZE]
            params = {
                "ids": ",".join(chunk),
                "countryCode": self._cc,
                # Required: an empty currency is an HTTP 500, and an omitted one
                # leaves the choice to GOG, which is the choice this provider
                # exists to make explicitly.
                "currency": self._currency,
            }
            try:
                async with session.get(PRICES, params=params) as resp:
                    if resp.status == 429:
                        logger.warning("GOG rate limited, backing off")
                        await asyncio.sleep(30)
                        continue
                    if resp.status == 400:
                        # How an unsupported region/currency pair arrives, and
                        # the body says which of the two is wrong. Raised rather
                        # than logged: retrying a configuration error just makes
                        # it quieter.
                        detail = ""
                        try:
                            detail = ((await resp.json(content_type=None)) or {}).get(
                                "message", ""
                            )
                        except ValueError:
                            pass
                        raise ProviderError(
                            f"GOG rejected countryCode={self._cc} with "
                            f"currency={self._currency}"
                            + (f": {detail}" if detail else " (HTTP 400)")
                            + " — check GOG_CC/GOG_CURRENCY"
                        )
                    if resp.status != 200:
                        logger.warning("GOG batch HTTP %s", resp.status)
                        continue
                    payload = await resp.json(content_type=None)
            except (aiohttp.ClientError, TimeoutError, ValueError) as e:
                # One bad chunk, not one bad cycle: the ids already collected
                # stay, the rest come back absent and count as fetch failures.
                logger.warning("GOG batch failed: %r", e)
                continue

            items = ((payload or {}).get("_embedded") or {}).get("items")
            if not items:
                # HTTP 200 and nothing in it. Not a shape GOG produces today,
                # but it is the shape a store-wide outage would most likely
                # take, and swallowing it would report every watched game as
                # individually broken — telling each of their watchers the
                # price source went blind. One raise costs one log line and a
                # backoff instead.
                message = (payload or {}).get("message")
                raise ProviderError(
                    f"GOG returned no prices for {len(chunk)} ids"
                    + (f": {message}" if message else "")
                )

            for item in items:
                embedded = (item or {}).get("_embedded") or {}
                product_id = str((embedded.get("product") or {}).get("id") or "")
                if not product_id:
                    continue
                price = self._select_price(embedded.get("prices") or [], product_id)
                if price is not None:
                    out[product_id] = price

            if i + BATCH_SIZE < len(asset_ids):
                await asyncio.sleep(BATCH_PAUSE)

        return out
