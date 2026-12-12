"""Channel subscription, asked of invited users only.

The wall applies to people who arrived through someone's referral link, and to
nobody else. That is not a softening — it is where the requirement actually
earns its keep. A referral only counts once the invitee joins the channel, so
for them subscribing is the deal they walked into. Someone who found the bot on
their own never agreed to anything, and a wall in front of a product they have
not seen yet mostly just loses them.

Within that group the gate still sits on *actions*, not on the first screen:
`/start` renders either way, and the wall comes up the moment they try to use
something.

Admins bypass it: locking yourself out of your own bot at 3am is a rite of
passage worth skipping.
"""
from __future__ import annotations

import logging
from typing import Any, Awaitable, Callable

from aiogram import BaseMiddleware
from aiogram.types import CallbackQuery, Message, TelegramObject

import keyboards as kb
from locales import t
from services.subscription import SubscriptionGate

logger = logging.getLogger(__name__)

# Screens reachable without a subscription.
ALLOWED_COMMANDS = {"/start", "/help"}
ALLOWED_CALLBACKS = {"sub:check", "nav:menu", "lang:show"}


class SubscriptionMiddleware(BaseMiddleware):
    def __init__(self, gate: SubscriptionGate, admin_ids: set[int]) -> None:
        self._gate = gate
        self._admins = admin_ids

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        if not self._gate.enabled:
            return await handler(event, data)

        tg_user = data.get("event_from_user")
        if tg_user is None or tg_user.is_bot or tg_user.id in self._admins:
            return await handler(event, data)

        # Organic arrivals are never walled. `user` comes from UserMiddleware,
        # which is why this one runs after it; if it is somehow absent, let the
        # update through rather than walling someone by accident.
        user = data.get("user")
        if user is None or user.referred_by is None:
            return await handler(event, data)

        if self._is_allowed(event):
            return await handler(event, data)

        bot = data.get("bot") or getattr(event, "bot", None)
        if bot is None:
            return await handler(event, data)

        if await self._gate.is_subscribed(bot, tg_user.id):
            return await handler(event, data)

        await self._show_wall(event, data.get("lang", "en"))
        return None

    def _is_allowed(self, event: TelegramObject) -> bool:
        inner = getattr(event, "event", event)

        if isinstance(inner, CallbackQuery):
            payload = inner.data or ""
            if payload.startswith("lang:set:"):
                return True
            return payload in ALLOWED_CALLBACKS

        if isinstance(inner, Message):
            text = (inner.text or "").split()[0].split("@")[0] if inner.text else ""
            if text in ALLOWED_COMMANDS:
                return True
            # Payment updates must never be blocked — the money already moved.
            if inner.successful_payment:
                return True
            return False

        # Anything else (pre_checkout, etc.) passes: blocking a payment
        # mid-flight is worse than letting an unsubscribed user through.
        return True

    async def _show_wall(self, event: TelegramObject, lang: str) -> None:
        text = t(lang, "gate.required")
        markup = kb.subscribe_gate(lang, self._gate.invite_url)
        inner = getattr(event, "event", event)

        try:
            if isinstance(inner, CallbackQuery):
                await inner.answer()
                await inner.message.answer(text, reply_markup=markup)
            elif isinstance(inner, Message):
                await inner.answer(text, reply_markup=markup)
        except Exception:
            logger.exception("Could not show the subscription wall")
