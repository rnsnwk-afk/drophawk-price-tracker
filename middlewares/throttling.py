"""Per-user rate limiting.

Cheap in-memory sliding window. Callback spam is answered silently rather than
with an error message, because the alert text itself would become the spam.
"""
from __future__ import annotations

import time
from collections import defaultdict, deque
from typing import Any, Awaitable, Callable

from aiogram import BaseMiddleware
from aiogram.types import CallbackQuery, Message, TelegramObject

from locales import t

WINDOW = 3.0
MAX_EVENTS = 6


class ThrottlingMiddleware(BaseMiddleware):
    def __init__(self) -> None:
        self._hits: dict[int, deque[float]] = defaultdict(deque)
        self._warned: dict[int, float] = {}

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        tg_user = data.get("event_from_user")
        if tg_user is None:
            return await handler(event, data)

        now = time.monotonic()
        hits = self._hits[tg_user.id]
        while hits and now - hits[0] > WINDOW:
            hits.popleft()

        if len(hits) >= MAX_EVENTS:
            lang = data.get("lang", "en")
            if isinstance(event, CallbackQuery):
                await event.answer(t(lang, "error.throttled"), show_alert=False)
            elif isinstance(event, Message) and now - self._warned.get(tg_user.id, 0) > WINDOW:
                self._warned[tg_user.id] = now
                await event.answer(t(lang, "error.throttled"))
            return None

        hits.append(now)
        if len(self._hits) > 20_000:
            self._prune(now)
        return await handler(event, data)

    def _prune(self, now: float) -> None:
        stale = [uid for uid, hits in self._hits.items() if not hits or now - hits[-1] > 60]
        for uid in stale:
            self._hits.pop(uid, None)
            self._warned.pop(uid, None)
