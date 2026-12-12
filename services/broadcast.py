"""Admin broadcast.

Three constraints shape this, and skipping any of them breaks something real:

**It must not block the bot.** A broadcast to ten thousand users takes minutes.
Doing it inside the handler freezes every other user's interaction for that
whole time, so it runs as a background task and reports back when done.

**It must not share the alert queue.** Alerts are time-critical — a price
crossing a threshold is worthless five minutes late. Putting a broadcast in
front of them in the same queue does exactly that, so this has its own pacing.

**It must record who blocked the bot.** A broadcast is the one moment you learn
the truth about your user list. Users who blocked you raise TelegramForbidden;
marking them inactive keeps the next broadcast honest and stops the alert
worker wasting sends on them.

Delivery uses `copy_message`, not a text re-send: the admin composes the post
once in the chat, with whatever formatting, photo or buttons they want, and it
goes out exactly as written.
"""
from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass, field

from aiogram import Bot
from aiogram.exceptions import (
    TelegramBadRequest,
    TelegramForbiddenError,
    TelegramRetryAfter,
)

from db.repo import Repo

logger = logging.getLogger(__name__)

# ~25 msg/sec. Telegram's practical ceiling is around 30 across different
# chats; leaving headroom keeps normal traffic responsive during a broadcast.
SEND_DELAY = 0.04
PROGRESS_EVERY = 200


@dataclass
class BroadcastResult:
    total: int = 0
    sent: int = 0
    blocked: int = 0
    failed: int = 0
    started_at: float = field(default_factory=time.monotonic)

    @property
    def elapsed(self) -> int:
        return int(time.monotonic() - self.started_at)

    @property
    def done(self) -> int:
        return self.sent + self.blocked + self.failed


class Broadcaster:
    def __init__(self, bot: Bot, repo: Repo) -> None:
        self._bot = bot
        self._repo = repo
        self._task: asyncio.Task | None = None
        self._cancel = False

    @property
    def running(self) -> bool:
        return self._task is not None and not self._task.done()

    def cancel(self) -> None:
        self._cancel = True

    async def stop(self) -> None:
        self._cancel = True
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass

    def start(
        self,
        from_chat_id: int,
        message_id: int,
        admin_id: int,
        on_progress,
        on_done,
    ) -> bool:
        """Kick off a broadcast. False if one is already running — two
        concurrent broadcasts would double every user's inbox and blow the
        rate limit at the same time."""
        if self.running:
            return False
        self._cancel = False
        self._task = asyncio.create_task(
            self._run(from_chat_id, message_id, admin_id, on_progress, on_done),
            name="broadcast",
        )
        return True

    async def _run(
        self,
        from_chat_id: int,
        message_id: int,
        admin_id: int,
        on_progress,
        on_done,
    ) -> None:
        result = BroadcastResult()
        try:
            recipients = await self._repo.broadcast_recipients()
            result.total = len(recipients)
            logger.info("Broadcast starting: %s recipients", result.total)

            for user_id in recipients:
                if self._cancel:
                    logger.info("Broadcast cancelled at %s/%s", result.done, result.total)
                    break
                await self._deliver(from_chat_id, message_id, user_id, result)
                if result.done % PROGRESS_EVERY == 0:
                    try:
                        await on_progress(result)
                    except Exception:
                        logger.exception("Broadcast progress callback failed")
                await asyncio.sleep(SEND_DELAY)

        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Broadcast crashed")
        finally:
            logger.info(
                "Broadcast finished: sent=%s blocked=%s failed=%s in %ss",
                result.sent, result.blocked, result.failed, result.elapsed,
            )
            try:
                await on_done(result)
            except Exception:
                logger.exception("Broadcast completion callback failed")

    async def _deliver(
        self, from_chat_id: int, message_id: int, user_id: int, result: BroadcastResult
    ) -> None:
        try:
            await self._bot.copy_message(
                chat_id=user_id, from_chat_id=from_chat_id, message_id=message_id
            )
            result.sent += 1
        except TelegramRetryAfter as e:
            # Wait it out and retry this one user. Skipping would silently drop
            # them from a broadcast the admin believes went out in full.
            logger.warning("Broadcast rate limited, sleeping %ss", e.retry_after)
            await asyncio.sleep(min(e.retry_after, 60))
            try:
                await self._bot.copy_message(
                    chat_id=user_id, from_chat_id=from_chat_id, message_id=message_id
                )
                result.sent += 1
            except Exception:
                result.failed += 1
        except TelegramForbiddenError:
            # Blocked the bot or deleted their account.
            result.blocked += 1
            await self._repo.set_active(user_id, False)
        except TelegramBadRequest as e:
            logger.warning("Broadcast failed for %s: %s", user_id, e)
            result.failed += 1
        except Exception:
            logger.exception("Unexpected broadcast error for %s", user_id)
            result.failed += 1
