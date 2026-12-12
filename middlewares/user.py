"""Resolves the DB user once per update and injects it into handler kwargs.

Without this every handler would re-query the user, and the language would be
looked up separately in each one — which is how half-translated bots happen.
"""
from __future__ import annotations

import logging
import time
from typing import Any, Awaitable, Callable

from aiogram import BaseMiddleware
from aiogram.types import CallbackQuery, Message, TelegramObject, User as TgUser

from db.repo import Repo
from locales import normalize_lang

logger = logging.getLogger(__name__)


class UserMiddleware(BaseMiddleware):
    # Writing last_seen on every update would triple DB traffic for a number
    # read once a day. One write per user per this interval is plenty.
    SEEN_INTERVAL = 600

    def __init__(self, repo: Repo) -> None:
        self._repo = repo
        self._seen: dict[int, float] = {}

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        tg_user: TgUser | None = data.get("event_from_user")
        if tg_user is None or tg_user.is_bot:
            return await handler(event, data)

        user = await self._repo.get_user(tg_user.id)
        if user is None:
            user, _ = await self._repo.ensure_user(
                tg_user.id, normalize_lang(tg_user.language_code)
            )
        elif not user.is_active:
            # They came back after blocking the bot.
            await self._repo.set_active(tg_user.id, True)
            user.is_active = True

        await self._touch(tg_user.id)

        data["user"] = user
        data["lang"] = user.lang
        return await handler(event, data)

    async def _touch(self, user_id: int) -> None:
        now = time.monotonic()
        if now - self._seen.get(user_id, 0) < self.SEEN_INTERVAL:
            return
        self._seen[user_id] = now
        if len(self._seen) > 50_000:
            cutoff = now - self.SEEN_INTERVAL
            self._seen = {k: v for k, v in self._seen.items() if v > cutoff}
        try:
            await self._repo.touch_seen(user_id)
        except Exception:
            # Activity tracking is a metric, not a feature — never let it
            # break the update it was riding along with.
            logger.debug("Could not update last_seen for %s", user_id)
