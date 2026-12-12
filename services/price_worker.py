"""Price fetch loop.

The load-bearing idea: this iterates the *distinct set of watched assets*, not
the tracker table. A thousand users all watching BTC cost exactly one lookup.
Doing it the naive way — one fetch per tracker — is what kills these bots at
the exact moment they start growing.

The loop never dies. A provider raising, a network blip, a malformed response:
all logged, all survived, next cycle continues.
"""
from __future__ import annotations

import asyncio
import logging

from db.repo import Repo
from providers.base import PriceProvider

logger = logging.getLogger(__name__)

MAX_BACKOFF = 300


class PriceWorker:
    def __init__(
        self,
        repo: Repo,
        provider: PriceProvider,
        interval: int,
        on_prices_updated,
    ) -> None:
        self._repo = repo
        self._provider = provider
        self._interval = interval
        self._on_prices_updated = on_prices_updated
        self._task: asyncio.Task | None = None
        self._running = False
        self._backoff = 0

    def start(self) -> None:
        self._running = True
        self._task = asyncio.create_task(
            self._loop(), name=f"price-worker:{self._provider.slug}"
        )

    async def stop(self) -> None:
        self._running = False
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass

    async def _loop(self) -> None:
        logger.info(
            "Price worker started: %s (every %ss)", self._provider.slug, self._interval
        )
        # Stagger startup so multiple providers don't all fire at t=0.
        await asyncio.sleep(2)
        while self._running:
            try:
                await self._cycle()
                self._backoff = 0
            except asyncio.CancelledError:
                break
            except Exception:
                self._backoff = min(
                    MAX_BACKOFF, (self._backoff or self._interval) * 2
                )
                logger.exception(
                    "Price cycle failed for %s, backing off %ss",
                    self._provider.slug,
                    self._backoff,
                )
            await asyncio.sleep(self._backoff or self._interval)
        logger.info("Price worker stopped: %s", self._provider.slug)

    async def _cycle(self) -> None:
        asset_ids = await self._repo.watched_assets(self._provider.slug)
        if not asset_ids:
            return

        prices = await self._provider.fetch_prices(asset_ids)

        missing = [aid for aid in asset_ids if aid not in prices]
        if missing:
            # Missing is not zero. Recording a fetch failure keeps a broken
            # asset from silently looking like a 100% price crash.
            logger.warning(
                "%s: no price for %s/%s assets (e.g. %s)",
                self._provider.slug,
                len(missing),
                len(asset_ids),
                missing[:3],
            )
            await self._repo.mark_fetch_failures(self._provider.slug, missing)

        if not prices:
            return

        await self._repo.update_prices(self._provider.slug, prices)
        logger.debug("%s: updated %s prices", self._provider.slug, len(prices))
        await self._on_prices_updated(self._provider.slug)
