"""The extension point of the whole project.

Adding marketplaces, Steam or flights later means writing one new subclass and
registering it. Nothing in the worker, matcher or handlers should ever name a
concrete provider.

The contract that matters is `fetch_prices` taking a *list* of assets. A
provider that can only answer one asset per HTTP call will hit rate limits the
moment the bot grows, so batching is required at the interface level rather
than left to each implementation to remember.
"""
from __future__ import annotations

import logging
from abc import ABC, abstractmethod
from dataclasses import dataclass

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Asset:
    """A resolved, canonical thing whose price can be tracked."""

    asset_id: str      # provider-scoped stable id, e.g. "BTCUSDT"
    title: str         # what the user sees, e.g. "BTC/USDT"
    price: float | None = None
    unit: str = "$"


class ProviderError(Exception):
    """Raised on unrecoverable provider failure. The worker logs and backs off;
    it never lets this kill the loop."""


class PriceProvider(ABC):
    slug: str = ""
    #: i18n key for the human name of this vertical
    title_key: str = ""
    #: what a price is denominated in, for display
    unit: str = "$"
    #: how many decimals to show
    precision: int = 2
    #: i18n key for the hint shown when the user is asked what to track
    prompt_key: str = ""
    #: i18n key for "found it, but it has no price". Override to explain the
    #: reason in this vertical's own terms — for Steam that is free-to-play
    #: games, which is a large share of the catalogue and worth naming.
    no_price_key: str = "new.asset_no_price"
    #: A curated slice of the catalogue offered as buttons, so the common case
    #: costs a tap instead of typing: (asset_id, button label).
    #:
    #: A shortcut, never a whitelist — the wizard keeps listening for text
    #: behind the buttons, so anything missing here is still reachable. Leave it
    #: empty for a vertical with no stable top slice: Steam has thousands of
    #: games and any twenty of them would be an arbitrary, ageing guess.
    popular: tuple[tuple[str, str], ...] = ()

    @abstractmethod
    async def resolve(self, query: str) -> Asset | None:
        """Turn free-form user input into a canonical asset, or None if unknown.

        Must not trust the input: this is the only place user text reaches an
        external API, so validate and normalise here.

        None means "no such asset". An Asset carrying `price=None` means
        "it exists, but has no price right now" — a free-to-play game, an
        unreleased one, a coin with no quote. The two are different answers and
        the caller tells the user different things, so do not collapse them.
        """

    @abstractmethod
    async def fetch_prices(self, asset_ids: list[str]) -> dict[str, float]:
        """Batch price lookup. Returns only the assets that resolved — missing
        keys are treated as a fetch failure for that asset, not as a zero.
        """

    async def suggest(self, query: str, limit: int = 5) -> list[Asset]:
        """Optional autocomplete. Default: whatever resolve() finds."""
        asset = await self.resolve(query)
        return [asset] if asset else []

    async def search_candidates(self, query: str, limit: int = 6) -> list[Asset]:
        """Everything a free-text query could plausibly mean.

        `resolve` has to pick one, which means guessing — fine when the query
        names exactly one thing ("BTC"), wrong when it does not ("Cyberpunk" is
        a game, an expansion, and several unrelated titles). A provider that can
        list its candidates cheaply should, and the wizard will let the user
        choose instead of silently deciding for them.

        Default empty: for a provider where a query maps to one asset, offering
        a choice of one is a pointless extra tap.
        """
        return []

    #: How often this vertical is actually fetched, in seconds. Set at wiring
    #: time from the interval map in `main.py::main`, because that map is where
    #: the truth lives — a provider cannot know its own cadence.
    #:
    #: It exists because the per-plan *evaluation* interval is not what a user
    #: experiences. Nothing can be noticed sooner than it is fetched, so the
    #: real answer is max(plan interval, this), and telling a Premium user
    #: "checked every minute" on an hourly source is a promise the matcher
    #: cannot keep. 0 means "not wired yet" and falls back to the plan interval.
    fetch_interval: int = 0

    #: Whether this vertical has a whole-store deal feed worth a daily digest.
    #: False means the digest service skips it entirely rather than calling
    #: get_specials() every morning to receive an empty list.
    supports_digest: bool = False
    #: i18n key for the digest headline. Overridable because "deals of the day"
    #: is the wrong sentence for a feed of giveaways.
    digest_header_key: str = "digest.header"

    async def get_specials(self, min_discount: int = 0) -> list[dict]:
        """The whole store's current deals in ONE request, or nothing.

        One request is the entire point: the result is fetched once per run and
        fanned out to every subscriber, so a thousand subscribers cost what one
        does. A provider that would need a request per game must leave this
        alone — the digest is not worth a rate limit.

        Each deal is a dict with:
            asset_id   provider-scoped id, the dedupe key across runs
            name       what the user sees
            price      current price, a float in major units
            old_price  price before the discount, or None
            discount   percent off, an int — 100 for a giveaway
            url        where to go and get it
            ends_at    optional datetime the offer expires, for feeds that say

        Deliberately NOT keyed on anything provider-specific: this dict travels
        into db/repo.py, and a key called "appid" there is how a data layer
        quietly learns the name of one store.
        """
        return []

    async def close(self) -> None:
        """Release HTTP sessions etc."""

    def format_price(self, price: float) -> str:
        if price >= 1000:
            return f"{price:,.2f}".replace(",", " ") + f" {self.unit}"
        if price >= 1:
            text = f"{price:.{self.precision}f}"
            if self.precision > 2:
                # Crypto asks for 4 decimals so sub-cent coins stay readable,
                # which renders an ordinary price as "73.4500". Trailing zeros
                # are noise on every screen and are worst on a button, where
                # the price shares the label with its percentage. Money-like
                # precisions are left alone: "18" is a worse price than "18.00".
                text = text.rstrip("0").rstrip(".")
            return f"{text} {self.unit}"
        return f"{price:.8f}".rstrip("0").rstrip(".") + f" {self.unit}"


class ProviderRegistry:
    """Holds every enabled vertical. Handlers iterate this, never a literal list."""

    def __init__(self) -> None:
        self._providers: dict[str, PriceProvider] = {}

    def register(self, provider: PriceProvider) -> None:
        if not provider.slug:
            raise ValueError("Provider must define a slug")
        self._providers[provider.slug] = provider
        logger.info("Registered price provider: %s", provider.slug)

    def get(self, slug: str) -> PriceProvider | None:
        return self._providers.get(slug)

    def all(self) -> list[PriceProvider]:
        return list(self._providers.values())

    @property
    def slugs(self) -> list[str]:
        return list(self._providers)

    async def close_all(self) -> None:
        for provider in self._providers.values():
            try:
                await provider.close()
            except Exception:
                logger.exception("Error closing provider %s", provider.slug)
