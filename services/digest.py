"""Daily deal digest — a Premium perk.

The shape of this is dictated by one number: the specials feed is a single HTTP
request. So it is fetched **once** per run and fanned out to every subscriber,
rather than fetched per user. A thousand subscribers cost exactly one request.

Two things keep it from becoming spam, which is the failure mode that kills
digests:

**Deduplication.** A Steam sale runs for a fortnight. Announcing the same game
every morning for fourteen days trains people to mute the bot, and they never
unmute. A deal goes out once — and again only if the discount gets deeper.

**A per-user threshold.** "20% off" and "85% off" are different products. The
user sets the floor, so the digest stays worth opening.

Premium is enforced in the subscriber query rather than here, so a lapsed
subscription stops the perk on its own instead of relying on a check somewhere
remembering to run.
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone

from db.repo import Repo
from locales import t
from providers.base import PriceProvider, ProviderError
from services.sender import Sender

logger = logging.getLogger(__name__)

MAX_ITEMS = 8
# Across the whole message, not per store. Three stores at MAX_ITEMS each is a
# wall of text nobody reads to the end of.
MAX_TOTAL_ITEMS = 18
# Telegram rejects anything over 4096 characters, and a digest that fails to
# send is indistinguishable from a digest that had nothing to say.
TEXT_BUDGET = 3800
META_KEY = "digest_last_run"


class DigestService:
    def __init__(
        self,
        repo: Repo,
        providers: list[PriceProvider],
        sender: Sender,
        hour_utc: int = 9,
    ) -> None:
        self._repo = repo
        # A list, and one service rather than one service per vertical: the
        # last-run date is a single row in `meta`, so two services would either
        # need two keys or race each other into skipping the day. Each provider
        # keeps its own dedupe namespace and its own section of the message.
        self._providers = providers
        self._sender = sender
        self._hour = hour_utc

    async def maybe_run(self) -> None:
        """Called from the hourly maintenance loop.

        The last-run date lives in the DB, not in memory: a restart at the
        wrong moment would otherwise either skip the day entirely or send the
        digest twice.
        """
        now = datetime.now(timezone.utc)
        if now.hour != self._hour:
            return

        today = now.date().isoformat()
        if await self._repo.get_meta(META_KEY) == today:
            return

        # Claim the day BEFORE sending. If the send crashes halfway, the worse
        # outcome is a missed digest, not everyone getting it twice.
        await self._repo.set_meta(META_KEY, today)
        await self.run()

    async def run(self) -> int:
        """One fetch per store, then ONE message per subscriber.

        Every store used to send its own message, which meant three pushes in
        the same minute once GOG and Epic joined Steam — the exact behaviour the
        deduplication above exists to avoid, arriving by a different route. A
        digest that buzzes three times at breakfast gets muted, and nobody
        unmutes.
        """
        subscribers = await self._repo.digest_subscribers()
        if not subscribers:
            return 0

        # (provider, its fresh deals), in registry order.
        batches: list[tuple[PriceProvider, list[dict]]] = []
        for provider in self._providers:
            # One store failing is not the digest failing. Steam being rate
            # limited must not cost people the Epic giveaways, which come off a
            # different host entirely.
            try:
                fresh = await self._collect(provider)
            except Exception:
                logger.exception("Digest crashed for %s", provider.slug)
                continue
            if fresh:
                batches.append((provider, fresh))

        if not batches:
            return 0

        sent = 0
        for user_id, lang, min_discount in subscribers:
            text = self._render(lang, batches, min_discount)
            if not text:
                continue
            await self._sender.enqueue(user_id, text)
            sent += 1

        # Marked after fanning out, and marked for everything fresh — not just
        # what one user's threshold let through. Otherwise a user with a low
        # threshold would keep re-receiving deals a stricter user filtered out.
        #
        # Marked even for deals that fell outside MAX_TOTAL_ITEMS: they were
        # offered today, and holding them back would mean tomorrow's digest
        # opens with yesterday's leftovers instead of what is new.
        for provider, fresh in batches:
            await self._repo.mark_deals_sent(provider.slug, fresh)

        logger.info(
            "Digest sent to %s/%s subscribers: %s",
            sent, len(subscribers),
            ", ".join(f"{p.slug}={len(d)}" for p, d in batches),
        )
        return sent

    async def _collect(self, provider: PriceProvider) -> list[dict]:
        """This store's deals that have not been announced before."""
        try:
            deals = await provider.get_specials()
        except ProviderError as e:
            logger.error("Digest skipped for %s, specials unavailable: %s",
                         provider.slug, e)
            return []

        if not deals:
            logger.info("Digest skipped for %s: no specials returned", provider.slug)
            return []

        # Within one run, too. Steam's featured feed lists the same game in more
        # than one section, and the cross-run dedupe in the repo does nothing
        # about two copies inside a single message.
        unique: dict[str, dict] = {}
        for deal in deals:
            previous = unique.get(deal["asset_id"])
            if previous is None or deal["discount"] > previous["discount"]:
                unique[deal["asset_id"]] = deal

        fresh = await self._repo.filter_new_deals(provider.slug, list(unique.values()))
        if not fresh:
            logger.info("Digest skipped for %s: nothing new since last run",
                        provider.slug)
        return fresh

    def _render(
        self,
        lang: str,
        batches: list[tuple[PriceProvider, list[dict]]],
        min_discount: int,
    ) -> str:
        """One message, one section per store, or "" if nothing clears the bar.

        The per-user threshold is applied here rather than at fetch time because
        it differs per subscriber while the fetch is shared — the whole reason
        one request can serve everybody.
        """
        sections: list[str] = []
        budget = TEXT_BUDGET
        remaining = MAX_TOTAL_ITEMS

        for provider, deals in batches:
            if remaining <= 0:
                break
            picked = [d for d in deals if d["discount"] >= min_discount]
            picked = picked[: min(MAX_ITEMS, remaining)]
            if not picked:
                continue

            section = self._section(lang, provider, picked)
            if len(section) > budget:
                # Better a shorter digest than one Telegram refuses outright.
                logger.info(
                    "Digest for %s trimmed: %s section did not fit",
                    lang, provider.slug,
                )
                break
            sections.append(section)
            budget -= len(section)
            remaining -= len(picked)

        return "\n\n".join(sections)

    def _section(
        self, lang: str, provider: PriceProvider, deals: list[dict]
    ) -> str:
        lines = []
        for deal in deals:
            old = (
                f" <s>{provider.format_price(deal['old_price'])}</s>"
                if deal.get("old_price")
                else ""
            )
            if deal["discount"] >= 100:
                # A giveaway priced "0.00 $" reads like a bug. The deadline is
                # the only number that matters here, so it takes that slot.
                price = t(lang, "digest.free")
                ends_at = deal.get("ends_at")
                if ends_at is not None:
                    price += " " + t(
                        lang, "digest.until", date=ends_at.strftime("%d.%m %H:%M")
                    )
            else:
                price = provider.format_price(deal["price"])

            lines.append(
                t(
                    lang,
                    "digest.item",
                    name=deal["name"],
                    discount=deal["discount"],
                    price=price,
                    old=old,
                    # The provider supplies its own link. Building it here from
                    # an appid is what made this service Steam's and nobody
                    # else's for as long as there was only one store.
                    url=deal["url"],
                )
            )
        # The store is named in its own headline: three of them share one
        # message now, and "Today's deals" repeated down the screen is
        # indistinguishable until you read the links.
        return t(
            lang,
            provider.digest_header_key,
            count=len(deals),
            store=t(lang, provider.title_key),
        ) + "\n\n".join(lines)
