"""Channel subscription check.

Two decisions here that matter more than the check itself:

**Caching.** Without it, every button tap costs a `getChatMember` call. At any
real traffic that is the first thing to hit Telegram's rate limit, and the
punishment lands on the whole bot, not just the gate.

**Failing open.** If the bot loses admin rights in the channel, or Telegram
errors, the check cannot succeed — and a closed failure locks every user out of
a product they already paid for. So an unanswerable check counts as subscribed
and gets logged loudly. A gate that occasionally lets someone through is a much
smaller problem than a gate that bricks the bot.
"""
from __future__ import annotations

import logging
import time

from aiogram import Bot
from aiogram.exceptions import TelegramAPIError, TelegramBadRequest

logger = logging.getLogger(__name__)

# Statuses that count as "in the channel".
# `restricted` is included only when the user is still a member.
SUBSCRIBED = {"creator", "administrator", "member"}

CACHE_TTL = 600          # 10 min for a positive result
NEGATIVE_TTL = 20        # short, so "I subscribed" feels instant
MAX_CACHE = 50_000


class SubscriptionGate:
    def __init__(self, channel: str | None, invite_url: str | None = None) -> None:
        self._channel = (channel or "").strip()
        self._invite_url = invite_url
        self._cache: dict[int, tuple[bool, float]] = {}
        self._warned_misconfig = False

        if not self._channel:
            logger.info("CHANNEL_ID not set — subscription gate disabled")

    @property
    def enabled(self) -> bool:
        return bool(self._channel)

    @property
    def channel(self) -> str:
        return self._channel

    @property
    def invite_url(self) -> str:
        if self._invite_url:
            return self._invite_url
        if self._channel.startswith("@"):
            return f"https://t.me/{self._channel[1:]}"
        return ""

    def forget(self, user_id: int) -> None:
        """Drop the cached answer — used when the user taps "I subscribed",
        so they are not told to wait out a TTL they cannot see."""
        self._cache.pop(user_id, None)

    async def is_subscribed(self, bot: Bot, user_id: int) -> bool:
        if not self.enabled:
            return True

        cached = self._cache.get(user_id)
        if cached is not None:
            value, expires = cached
            if time.time() < expires:
                return value

        try:
            member = await bot.get_chat_member(self._channel, user_id)
        except TelegramBadRequest as e:
            text = str(e).lower()
            if "user not found" in text:
                self._store(user_id, False)
                return False
            # chat not found / bot is not a member / not enough rights
            if not self._warned_misconfig:
                logger.error(
                    "Subscription gate misconfigured (%s). Add the bot to %s as an "
                    "admin. Letting everyone through until this is fixed.",
                    e, self._channel,
                )
                self._warned_misconfig = True
            return True
        except TelegramAPIError as e:
            logger.warning("get_chat_member failed for %s: %s — allowing", user_id, e)
            return True

        status = getattr(member, "status", None)
        ok = status in SUBSCRIBED
        if status == "restricted":
            ok = bool(getattr(member, "is_member", False))

        self._store(user_id, ok)
        return ok

    def _store(self, user_id: int, value: bool) -> None:
        ttl = CACHE_TTL if value else NEGATIVE_TTL
        self._cache[user_id] = (value, time.time() + ttl)
        if len(self._cache) > MAX_CACHE:
            self._prune()

    def _prune(self) -> None:
        now = time.time()
        stale = [uid for uid, (_, exp) in self._cache.items() if exp < now]
        for uid in stale:
            self._cache.pop(uid, None)
        # Still oversized after dropping expired entries: drop everything
        # rather than grow without bound.
        if len(self._cache) > MAX_CACHE:
            self._cache.clear()
