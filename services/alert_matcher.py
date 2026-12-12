"""Threshold evaluation.

Two things here are easy to get wrong and expensive to fix in production:

1. **Duplicate alerts.** The matcher can run concurrently with itself (two
   providers finishing a cycle at the same moment, or a restart overlapping a
   running task). Every fire goes through `claim_trigger`, an atomic
   UPDATE ... WHERE armed = 1. Only the caller that actually flipped the row
   sends anything.

2. **Alert spam on a hovering price.** A price sitting exactly on the threshold
   would otherwise fire on every single cycle. A tracker therefore disarms when
   it fires and only re-arms once the price moves back past the threshold by a
   hysteresis margin.
"""
from __future__ import annotations

import asyncio
import logging

import keyboards as kb
from config import Limits
from db.repo import Repo
from locales import t
from providers.base import ProviderRegistry
from services.sender import Sender

logger = logging.getLogger(__name__)


class AlertMatcher:
    def __init__(
        self,
        repo: Repo,
        registry: ProviderRegistry,
        sender: Sender,
        limits: Limits,
    ) -> None:
        self._repo = repo
        self._registry = registry
        self._sender = sender
        self._limits = limits
        # One lock per provider: a slow gifts sweep must not block crypto.
        self._locks: dict[str, asyncio.Lock] = {}

    def _lock_for(self, provider_slug: str) -> asyncio.Lock:
        if provider_slug not in self._locks:
            self._locks[provider_slug] = asyncio.Lock()
        return self._locks[provider_slug]

    async def evaluate(self, provider_slug: str) -> None:
        lock = self._lock_for(provider_slug)
        if lock.locked():
            logger.debug("Skipping overlapping evaluation for %s", provider_slug)
            return
        async with lock:
            try:
                await self._evaluate(provider_slug)
            except Exception:
                logger.exception("Alert evaluation failed for %s", provider_slug)

    async def _evaluate(self, provider_slug: str) -> None:
        provider = self._registry.get(provider_slug)
        if provider is None:
            return

        rows = await self._repo.due_trackers(
            provider_slug,
            {
                False: self._limits.free_eval_interval,
                True: self._limits.premium_eval_interval,
            },
        )
        if not rows:
            return

        checked: list[int] = []
        fired = 0

        for row in rows:
            checked.append(row["id"])
            price = row["last_price"]
            if price is None:
                continue

            met = self._condition_met(row, price)

            if met and row["armed"]:
                if await self._repo.claim_trigger(row["id"]):
                    await self._send_alert(provider, row, price)
                    fired += 1
            elif not met and not row["armed"] and self._can_rearm(row, price):
                await self._repo.rearm(row["id"])

        await self._repo.touch_checked(checked)
        if fired:
            logger.info("%s: fired %s alerts across %s trackers", provider_slug, fired, len(rows))

    # ----------------------------------------------------------------- logic

    @staticmethod
    def _target_price(row: dict) -> float | None:
        direction = row["direction"]
        if direction in ("below", "above"):
            return float(row["threshold"])
        if direction == "pct_drop":
            base = row["base_price"]
            if base is None:
                return None
            return float(base) * (1 - float(row["threshold"]) / 100)
        return None

    def _condition_met(self, row: dict, price: float) -> bool:
        target = self._target_price(row)
        if target is None:
            return False
        if row["direction"] == "above":
            return price >= target
        return price <= target

    def _can_rearm(self, row: dict, price: float) -> bool:
        """Require the price to clear the threshold by the hysteresis margin,
        so a price oscillating by a cent does not re-fire every cycle."""
        target = self._target_price(row)
        if target is None:
            return False
        margin = target * self._limits.rearm_hysteresis
        if row["direction"] == "above":
            return price < target - margin
        return price > target + margin

    # ------------------------------------------------------------------ send

    async def _send_alert(self, provider, row: dict, price: float) -> None:
        lang = row["lang"] or "en"
        direction = row["direction"]
        title = row["asset_title"]
        price_str = provider.format_price(price)

        if direction == "pct_drop":
            base = float(row["base_price"] or price)
            actual_pct = (1 - price / base) * 100 if base else 0
            text = t(
                lang,
                "alert.pct_drop",
                title=title,
                pct=f"{actual_pct:.1f}",
                price=price_str,
                base=provider.format_price(base),
            )
        else:
            text = t(
                lang,
                f"alert.{direction}",
                title=title,
                price=price_str,
                threshold=provider.format_price(float(row["threshold"])),
            )

        # The alert is the one message the user is certain to read, and the
        # moment they most want to retune or drop the tracker. Without buttons
        # they have to go hunt for it, which is where people give up.
        await self._sender.enqueue(
            row["user_id"],
            text + t(lang, "alert.footer"),
            markup=kb.alert_actions(lang, row["id"]),
        )
