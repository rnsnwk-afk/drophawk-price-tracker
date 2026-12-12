"""Epic Games Store prices via the storefront's own GraphQL endpoint.

Public in the sense that the store's web client calls it with no key, not in
the sense that Epic documents it or promises anything. That distinction sets
every decision here.

**It sits behind Cloudflare, and the only thing standing between this bot and
a challenge page is the User-Agent.** Without a browser one the endpoint
answers HTTP 403 with an interstitial; with one it answers JSON. A GET with the
query in the URL is challenged even with the header, so everything goes by
POST. That is the whole trick, it is not clever, and it can stop working the
day Epic decides to look harder. If it does, the answer is to disable the
vertical, not to escalate — the Wildberries provider is what escalating looks
like a year later.

**Five queries per request. Not a tuning choice — a server-side cap.** There is
no endpoint that takes a list of offers, so a batch here is N aliased
`catalogOffer` queries in one POST, and asking for a sixth returns HTTP 500
"Allowed number of queries has been exceeded (max: 5)". So `BATCH_SIZE` is 5
and cannot be raised. A hundred watched games cost twenty requests per cycle,
which is why the fetch interval wants to stay in the minutes.

**A price is per country, in that country's currency, one currency per
answer** — unlike GOG, which returns several at once. That makes the currency
easy to get right and just as easy to get wrong silently, so it is checked
against the configured one on every read rather than trusted: thresholds in
`trackers` are a bare REAL with no currency column, so a price arriving in
another currency would be compared against a number that meant something else.

One genuine advantage over the GOG provider: Epic's search actually says no.
Nonsense returns an empty list and "gta" finds Grand Theft Auto, so there is no
need for the local relevance guard that `providers/gog.py` has to apply.

Free-to-play and unreleased offers come back as `0`, which is `None` here —
never zero, or every "below" tracker fires forever.
"""
from __future__ import annotations

import asyncio
import logging
import re
from datetime import datetime, timezone

import aiohttp

from .base import Asset, PriceProvider, ProviderError

logger = logging.getLogger(__name__)

GRAPHQL = "https://store.epicgames.com/graphql"
# The weekly giveaway feed. A different host, static, and — unlike the GraphQL
# endpoint — not behind Cloudflare: it answers a plain GET with no browser
# User-Agent. That makes it the one part of this vertical that survives Epic
# tightening the screws, which is worth knowing before it happens.
FREE_GAMES = "https://store-site-backend-static.ak.epicgames.com/freeGamesPromotions"
STORE_PAGE = "https://store.epicgames.com/p/"

# Not decoration: without a browser User-Agent this endpoint is HTTP 403 and a
# Cloudflare challenge page. See the module docstring.
BROWSER_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)

SEARCH_QUERY = """
query($k:String!,$c:String!,$l:String!,$n:Int!){
  Catalog{
    searchStore(keywords:$k,country:$c,locale:$l,count:$n){
      elements{
        title id namespace offerType
        price(country:$c){totalPrice{discountPrice originalPrice currencyCode}}
      }
    }
  }
}
"""

# An asset id is "<namespace>:<offerId>" — one offer is only addressable by the
# pair, and both halves are 32 hex chars, so a colon can never appear inside
# either and splitting stays unambiguous.
ASSET_ID_RE = re.compile(r"^([0-9a-f]{32}):([0-9a-f]{32})$", re.I)
# store.epicgames.com/en-US/p/cyberpunk-2077 -> "cyberpunk 2077"
STORE_URL_RE = re.compile(r"store\.epicgames\.com/(?:[a-z]{2}-[A-Z]{2}/)?p/([a-z0-9\-]+)", re.I)

# What the store sells that is not a game: shop currency, soundtrack bundles and
# whatever "OTHERS" means this week. Searching "witcher" returns three of them
# above the actual game, and a candidate list is six slots wide.
TRACKABLE_OFFER_TYPES = frozenset(
    {"BASE_GAME", "DLC", "ADD_ON", "BUNDLE", "EDITION"}
)

# Server cap, verified: a sixth alias is HTTP 500. Do not raise it.
BATCH_SIZE = 5
BATCH_PAUSE = 1.0

CURRENCY_SYMBOLS = {
    "USD": "$", "EUR": "€", "GBP": "£", "PLN": "zł", "BRL": "R$",
    "CAD": "C$", "AUD": "A$", "JPY": "¥", "MXN": "MX$", "TRY": "₺",
}


class EpicProvider(PriceProvider):
    slug = "epic"
    title_key = "provider.epic"
    prompt_key = "provider.epic.prompt"
    no_price_key = "provider.epic.no_price"
    unit = "$"
    precision = 2
    supports_digest = True
    # Not "deals of the day": everything in this feed is 100% off, and calling
    # a giveaway a discount buries the only thing the user cares about.
    digest_header_key = "digest.header.free"

    def __init__(
        self,
        cc: str = "US",
        currency: str = "USD",
        locale: str = "en-US",
        timeout: int = 15,
    ) -> None:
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
                headers={
                    "Content-Type": "application/json",
                    "Accept": "application/json",
                    "User-Agent": BROWSER_UA,
                },
            )
        return self._session

    async def close(self) -> None:
        if self._session and not self._session.closed:
            await self._session.close()

    # ------------------------------------------------------------------ helpers

    async def _post(self, query: str, variables: dict) -> dict:
        """One POST. Returns the payload; GraphQL-level errors are the caller's
        problem because a partial answer is still useful — a batch where one
        offer 404s carries the other four."""
        session = await self._get_session()
        try:
            async with session.post(
                GRAPHQL, json={"query": query, "variables": variables}
            ) as resp:
                if resp.status == 403:
                    # The Cloudflare interstitial. Not a rate limit and not
                    # something a retry fixes: say what it is, once, instead of
                    # letting it read as "Epic is down".
                    raise ProviderError(
                        "Epic returned a Cloudflare challenge (HTTP 403) — the "
                        "store is refusing this client, not failing"
                    )
                if resp.status == 429:
                    raise ProviderError("Epic rate limited (429)")
                if resp.status != 200:
                    raise ProviderError(f"Epic HTTP {resp.status}")
                return await resp.json(content_type=None) or {}
        except (aiohttp.ClientError, TimeoutError) as e:
            # TimeoutError explicitly: aiohttp raises the builtin one on a total
            # timeout and it is NOT a ClientError, so leaving it out lets a slow
            # network escape as a bare exception. The handler catches that too,
            # but it renders as "no such game" — telling someone their game does
            # not exist because the request took too long.
            raise ProviderError(f"Epic unreachable: {e!r}") from e
        except ValueError as e:
            raise ProviderError(f"Epic returned non-JSON: {e}") from e

    @staticmethod
    def _asset_id(namespace: str, offer_id: str) -> str:
        return f"{namespace}:{offer_id}"

    @staticmethod
    def _split_asset_id(asset_id: str) -> tuple[str, str] | None:
        match = ASSET_ID_RE.match(asset_id.strip())
        return (match.group(1), match.group(2)) if match else None

    @staticmethod
    def _slug_from_url(query: str) -> str | None:
        match = STORE_URL_RE.search(query.strip())
        return match.group(1).replace("-", " ").strip() if match else None

    def _price_from_total(self, total: dict, label: str) -> float | None:
        """`discountPrice` in minor units, discount already applied.

        Checked against the configured currency rather than believed. Epic
        answers one currency per country, so a mismatch means the country and
        the currency in the config disagree — and quietly recording a złoty
        price against a threshold somebody wrote in dollars is the kind of bug
        that produces alerts nobody can explain.
        """
        if not isinstance(total, dict):
            return None
        code = (total.get("currencyCode") or "").upper()
        if code and code != self._currency:
            logger.warning(
                "Epic priced %s in %s, expected %s — check EPIC_CC/EPIC_CURRENCY",
                label, code, self._currency,
            )
            return None
        value = total.get("discountPrice")
        if not isinstance(value, (int, float)) or value <= 0:
            # Free-to-play, unreleased, or given away this week.
            return None
        return float(value) / 100

    # ------------------------------------------------------------------ resolve

    async def _search(self, term: str, count: int) -> list[dict]:
        """Raw hits, addressable ones only. Offer types are NOT filtered here.

        Callers want different things from the same list: a candidate list has
        six slots and cannot spend them on shop currency, while `resolve` would
        rather name a game it cannot price than claim the game does not exist.
        Filtering here would serve the first and break the second — Fortnite is
        offerType OTHERS, so a type filter turns "this game is free" into "no
        such game".
        """
        payload = await self._post(
            SEARCH_QUERY,
            {"k": term, "c": self._cc, "l": self._locale, "n": max(1, min(count, 20))},
        )
        if payload.get("errors"):
            logger.warning("Epic search errors for %r: %s", term, payload["errors"][:1])
        elements = (
            ((payload.get("data") or {}).get("Catalog") or {}).get("searchStore") or {}
        ).get("elements") or []
        return [
            e for e in elements
            if isinstance(e, dict) and e.get("id") and e.get("namespace")
        ]

    @staticmethod
    def _trackable(elements: list[dict]) -> list[dict]:
        """Hits somebody could plausibly want a price alert on.

        Drops shop currency, subscriptions and the loose "OTHERS" bucket that
        holds free clients and duplicate listings of games that also appear
        properly typed.
        """
        return [
            e for e in elements
            if (e.get("offerType") or "BASE_GAME") in TRACKABLE_OFFER_TYPES
        ]

    async def search_candidates(self, query: str, limit: int = 6) -> list[Asset]:
        """Named games, priced, in one request.

        The search already carries a price per hit, so a list of candidates
        costs exactly what resolving one would. Unpriced hits are dropped: a
        button that cannot become a tracker is worse than one fewer option.
        """
        if self._split_asset_id(query):
            return []
        term = self._slug_from_url(query) or query.strip()
        if len(term) < 2 or len(term) > 64:
            return []

        out: list[Asset] = []
        for element in self._trackable(await self._search(term, limit * 2)):
            total = (element.get("price") or {}).get("totalPrice") or {}
            price = self._price_from_total(total, element.get("title") or "?")
            if price is None:
                continue
            out.append(
                Asset(
                    asset_id=self._asset_id(element["namespace"], element["id"]),
                    title=(element.get("title") or "").strip() or "Epic offer",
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
        pair = self._split_asset_id(query)
        if pair:
            return await self._resolve_by_id(*pair)

        term = self._slug_from_url(query) or query.strip()
        if len(term) < 2 or len(term) > 64:
            return None

        elements = await self._search(term, 8)
        if not elements:
            # Epic's search returns nothing rather than something adjacent, so
            # an empty list really does mean "no such game" here.
            return None

        trackable = self._trackable(elements)
        if not trackable:
            # Nothing here can carry a threshold — a free client like Fortnite,
            # or shop currency. Naming it without a price is the honest answer;
            # picking the priced subscription that shares its name is not.
            element = elements[0]
            return Asset(
                asset_id=self._asset_id(element["namespace"], element["id"]),
                title=(element.get("title") or "").strip() or "Epic offer",
                price=None,
                unit=self.unit,
            )

        priced = [
            (
                e,
                self._price_from_total(
                    (e.get("price") or {}).get("totalPrice") or {},
                    e.get("title") or "?",
                ),
            )
            for e in trackable
        ]
        # Prefer something that can carry a threshold. Free tools and editions
        # rank alongside the game they belong to, and resolving to one of those
        # would report "no price" while the game sits in the same response.
        element, price = next(
            ((e, v) for e, v in priced if v is not None), (trackable[0], None)
        )
        return Asset(
            asset_id=self._asset_id(element["namespace"], element["id"]),
            title=(element.get("title") or "").strip() or "Epic offer",
            price=price,
            unit=self.unit,
        )

    async def _resolve_by_id(self, namespace: str, offer_id: str) -> Asset | None:
        query, variables = self._build_batch([(namespace, offer_id)])
        payload = await self._post(query, variables)
        offer = ((payload.get("data") or {}).get("a0") or {}).get("catalogOffer")
        if not offer:
            # 404 from the catalogue service arrives as a GraphQL error with a
            # null alias, which is "no such offer", not a transport failure.
            return None
        asset_id = self._asset_id(namespace, offer_id)
        return Asset(
            asset_id=asset_id,
            title=(offer.get("title") or "").strip() or "Epic offer",
            price=self._price_from_total(
                (offer.get("price") or {}).get("totalPrice") or {}, asset_id
            ),
            unit=self.unit,
        )

    # ------------------------------------------------------------------- prices

    def _build_batch(self, pairs: list[tuple[str, str]]) -> tuple[str, dict]:
        """N offers as N aliased queries in one POST.

        Ids travel as GraphQL variables rather than being pasted into the query
        text. They come back from Epic and are shape-checked before ever
        reaching here, but building a query by string concatenation is a habit
        that outlives the assumptions that made it safe.
        """
        declarations = ["$c:String!", "$l:String!"]
        selections = []
        variables: dict[str, str] = {"c": self._cc, "l": self._locale}
        for i, (namespace, offer_id) in enumerate(pairs):
            declarations.append(f"$n{i}:String!")
            declarations.append(f"$i{i}:String!")
            variables[f"n{i}"] = namespace
            variables[f"i{i}"] = offer_id
            selections.append(
                f"a{i}:Catalog{{catalogOffer(namespace:$n{i},id:$i{i},locale:$l)"
                f"{{title price(country:$c){{totalPrice"
                f"{{discountPrice originalPrice currencyCode}}}}}}}}"
            )
        return f"query({' '.join(declarations)}){{{' '.join(selections)}}}", variables

    async def fetch_prices(self, asset_ids: list[str]) -> dict[str, float]:
        if not asset_ids:
            return {}

        pairs: list[tuple[str, str]] = []
        for asset_id in asset_ids:
            pair = self._split_asset_id(asset_id)
            if pair is None:
                logger.warning("Epic asset id %r is malformed, skipped", asset_id)
                continue
            pairs.append(pair)

        out: dict[str, float] = {}
        for i in range(0, len(pairs), BATCH_SIZE):
            chunk = pairs[i : i + BATCH_SIZE]
            query, variables = self._build_batch(chunk)
            try:
                payload = await self._post(query, variables)
            except ProviderError as e:
                # One failed chunk must not lose the ones already collected, and
                # must not look like "these five games have no price" either —
                # they stay absent, which the worker records as a fetch failure.
                logger.warning("Epic batch failed: %s", e)
                continue

            if payload.get("errors"):
                # Per-offer 404s land here while the rest of the batch still
                # carries data, so this is a log line and not a raise.
                logger.info(
                    "Epic batch returned %s error(s), first: %s",
                    len(payload["errors"]),
                    (payload["errors"][0] or {}).get("message"),
                )

            data = payload.get("data") or {}
            for index, (namespace, offer_id) in enumerate(chunk):
                offer = ((data.get(f"a{index}") or {}).get("catalogOffer")) or {}
                asset_id = self._asset_id(namespace, offer_id)
                price = self._price_from_total(
                    (offer.get("price") or {}).get("totalPrice") or {}, asset_id
                )
                if price is not None:
                    out[asset_id] = price

            if i + BATCH_SIZE < len(pairs):
                await asyncio.sleep(BATCH_PAUSE)

        return out

    # ------------------------------------------------------------------ giveaways

    @staticmethod
    def _parse_epic_date(raw) -> datetime | None:
        if not isinstance(raw, str) or not raw:
            return None
        try:
            # "2026-08-13T15:00:00.000Z" — fromisoformat handles the Z only from
            # 3.11, and this has to survive the field being something else.
            return datetime.fromisoformat(raw.replace("Z", "+00:00"))
        except ValueError:
            return None

    @staticmethod
    def _store_url(element: dict) -> str:
        """The one field of four that reliably holds a usable page slug.

        `productSlug` is often null and `urlSlug` is often a 32-char blob that
        does not resolve, while `catalogNs.mappings[].pageSlug` carries the real
        one ("beacon-pines-629fc3"). Falling through all four beats linking
        people to a 404 in a message whose whole point is "go and claim this".
        """
        for source in (
            ((element.get("catalogNs") or {}).get("mappings") or []),
            (element.get("offerMappings") or []),
        ):
            for mapping in source:
                slug = (mapping or {}).get("pageSlug")
                if slug:
                    return STORE_PAGE + slug
        slug = element.get("productSlug") or element.get("urlSlug")
        return STORE_PAGE + slug if slug else "https://store.epicgames.com/free-games"

    async def get_specials(self, min_discount: int = 0) -> list[dict]:
        """This week's giveaways — the games that are free RIGHT NOW.

        The feed also carries next week's line-up and last week's leftovers, all
        at full price with the promotion window attached, so "is it free" is a
        question about dates and not about the list. Announcing an upcoming
        giveaway as if it were live sends people to a store page that still
        wants money for it.

        Discount is reported as 100 rather than computed: it is a giveaway, and
        the digest's per-user minimum then lets it through whatever the user set
        their bar to.
        """
        session = await self._get_session()
        params = {"locale": self._locale, "country": self._cc}
        try:
            async with session.get(FREE_GAMES, params=params) as resp:
                if resp.status != 200:
                    raise ProviderError(f"Epic free-games feed HTTP {resp.status}")
                payload = await resp.json(content_type=None)
        except (aiohttp.ClientError, TimeoutError) as e:
            raise ProviderError(f"Epic free-games feed unreachable: {e!r}") from e
        except ValueError as e:
            raise ProviderError(f"Epic free-games feed returned non-JSON: {e}") from e

        elements = (
            (((payload or {}).get("data") or {}).get("Catalog") or {}).get("searchStore")
            or {}
        ).get("elements") or []
        if not elements:
            logger.warning("Epic free-games feed came back empty")

        now = datetime.now(timezone.utc)
        out: list[dict] = []
        for element in elements:
            if not isinstance(element, dict) or not element.get("id"):
                continue

            ends_at = None
            for block in ((element.get("promotions") or {}).get("promotionalOffers") or []):
                for offer in (block or {}).get("promotionalOffers") or []:
                    starts = self._parse_epic_date(offer.get("startDate"))
                    ends = self._parse_epic_date(offer.get("endDate"))
                    # A window with no end is not a giveaway anyone can act on,
                    # and one that has not opened yet is next week's news.
                    if ends is None or ends <= now:
                        continue
                    if starts is not None and starts > now:
                        continue
                    ends_at = ends
            if ends_at is None:
                continue

            total = (element.get("price") or {}).get("totalPrice") or {}
            current = total.get("discountPrice")
            if not isinstance(current, (int, float)) or current > 0:
                # An active promotion that still costs money is a discount on a
                # feed built for giveaways — leave it to the price trackers.
                continue

            original = total.get("originalPrice")
            code = (total.get("currencyCode") or "").upper()
            if code and code != self._currency:
                logger.warning(
                    "Epic free-games feed priced %s in %s, expected %s",
                    element.get("title"), code, self._currency,
                )
                original = None

            out.append(
                {
                    "asset_id": self._asset_id(element["namespace"], element["id"]),
                    "name": (element.get("title") or "").strip() or "Epic offer",
                    "price": 0.0,
                    "old_price": (
                        float(original) / 100
                        if isinstance(original, (int, float)) and original > 0
                        else None
                    ),
                    "discount": 100,
                    "url": self._store_url(element),
                    "ends_at": ends_at,
                }
            )

        out.sort(key=lambda item: item["ends_at"])
        return out
