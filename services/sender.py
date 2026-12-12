"""Outgoing message queue.

Alerts arrive in bursts — one price move can satisfy hundreds of trackers at
once. Firing those as concurrent send_message calls trips Telegram's global
~30 msg/sec limit, and the resulting 429s cascade into retries that make it
worse. So everything outbound goes through one queue with one worker.

Nothing here uses `except: pass`. A send that fails must either be retried or
change state (marking a user inactive), because the rest of the bot assumes
"we told the user" is true.
"""
from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass

from aiogram import Bot
from aiogram.exceptions import (
    TelegramBadRequest,
    TelegramForbiddenError,
    TelegramRetryAfter,
)
from aiogram.types import InlineKeyboardMarkup

from db.repo import Repo

logger = logging.getLogger(__name__)

# Telegram allows roughly 30 messages/sec across different chats.
# 0.04s leaves headroom for handler traffic sharing the same budget.
SEND_DELAY = 0.04
MAX_QUEUE = 10_000


@dataclass
class Outgoing:
    chat_id: int
    text: str
    attempt: int = 0
    #: Optional inline keyboard. An alert the user cannot act on makes them go
    #: find the tracker by hand, which is the moment they close the bot.
    markup: InlineKeyboardMarkup | None = None


class Sender:
    def __init__(self, bot: Bot, repo: Repo) -> None:
        self._bot = bot
        self._repo = repo
        self._queue: asyncio.Queue[Outgoing] = asyncio.Queue(maxsize=MAX_QUEUE)
        self._task: asyncio.Task | None = None
        self._running = False

    def start(self) -> None:
        self._running = True
        self._task = asyncio.create_task(self._worker(), name="sender")

    async def stop(self) -> None:
        self._running = False
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass

    async def enqueue(
        self, chat_id: int, text: str, markup: InlineKeyboardMarkup | None = None
    ) -> bool:
        try:
            self._queue.put_nowait(
                Outgoing(chat_id=chat_id, text=text, markup=markup)
            )
            return True
        except asyncio.QueueFull:
            # Dropping loudly beats blocking the matcher and stalling every
            # other alert behind one backed-up queue.
            logger.error("Send queue full, dropping alert for %s", chat_id)
            return False

    @property
    def pending(self) -> int:
        return self._queue.qsize()

    async def _worker(self) -> None:
        logger.info("Sender worker started")
        while self._running:
            try:
                item = await self._queue.get()
            except asyncio.CancelledError:
                break
            try:
                await self._deliver(item)
            except asyncio.CancelledError:
                break
            except Exception:
                logger.exception("Unhandled error delivering to %s", item.chat_id)
            finally:
                self._queue.task_done()
            await asyncio.sleep(SEND_DELAY)
        logger.info("Sender worker stopped")

    async def _deliver(self, item: Outgoing) -> None:
        try:
            await self._bot.send_message(
                item.chat_id,
                item.text,
                disable_web_page_preview=True,
                reply_markup=item.markup,
            )
        except TelegramRetryAfter as e:
            # Requeue rather than sleeping inline: sleeping here stalls every
            # other recipient behind one rate-limited chat.
            logger.warning("Rate limited for %s, retry in %ss", item.chat_id, e.retry_after)
            if item.attempt < 3:
                item.attempt += 1
                await asyncio.sleep(min(e.retry_after, 30))
                await self._queue.put(item)
            else:
                logger.error("Giving up on %s after %s retries", item.chat_id, item.attempt)
        except TelegramForbiddenError:
            logger.info("User %s blocked the bot — marking inactive", item.chat_id)
            await self._repo.set_active(item.chat_id, False)
        except TelegramBadRequest as e:
            logger.error("Bad request sending to %s: %s", item.chat_id, e)
