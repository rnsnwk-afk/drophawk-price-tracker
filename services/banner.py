"""Banner image attached to the greeting.

The thing that matters here is `file_id` caching. Sending a local file uploads
the whole image to Telegram *every time* — at a thousand /start per day that is
a thousand pointless uploads and a visibly slower first screen. Telegram
returns a `file_id` after the first upload; every send after that is just a
string, and it is instant.

The cache is in memory, so one re-upload happens per restart. That is a fair
trade for not needing a migration; move it into the DB if you start restarting
often.
"""
from __future__ import annotations

import asyncio
import logging
from pathlib import Path

from aiogram import Bot
from aiogram.exceptions import TelegramBadRequest, TelegramForbiddenError
from aiogram.types import FSInputFile, InlineKeyboardMarkup, Message

logger = logging.getLogger(__name__)

# Telegram truncates photo captions past this.
CAPTION_LIMIT = 1024


class BannerCache:
    def __init__(self, path: str | None) -> None:
        self._path: Path | None = Path(path) if path else None
        self._file_id: str | None = None
        self._lock = asyncio.Lock()
        self._disabled = False

        if self._path is None:
            logger.info("BANNER_PATH not set — greeting will be plain text")
            self._disabled = True
        elif not self._path.is_file():
            logger.warning("Banner file not found at %s — falling back to text", self._path)
            self._disabled = True
        else:
            logger.info("Banner ready: %s", self._path)

    @property
    def enabled(self) -> bool:
        return not self._disabled

    async def send(
        self,
        bot: Bot,
        chat_id: int,
        caption: str = "",
        reply_markup: InlineKeyboardMarkup | None = None,
    ) -> Message | None:
        """Send the banner with a caption.

        Returns None when the banner is unavailable — the caller is expected to
        fall back to a plain text message rather than showing the user nothing.
        """
        if self._disabled or self._path is None:
            return None

        if len(caption) > CAPTION_LIMIT:
            logger.warning("Caption is %s chars, over the %s limit — truncating",
                           len(caption), CAPTION_LIMIT)
            caption = caption[: CAPTION_LIMIT - 1] + "…"

        photo = self._file_id or FSInputFile(self._path)

        try:
            message = await bot.send_photo(
                chat_id,
                photo=photo,
                caption=caption or None,
                reply_markup=reply_markup,
            )
        except TelegramBadRequest as e:
            # A cached file_id can go stale (bot token revoked, file expired).
            # Drop it and retry once from disk before giving up.
            if self._file_id:
                logger.warning("Cached banner file_id rejected (%s) — re-uploading", e)
                self._file_id = None
                return await self.send(bot, chat_id, caption, reply_markup)
            logger.error("Banner send failed, disabling banner: %s", e)
            self._disabled = True
            return None
        except TelegramForbiddenError:
            # User blocked the bot — not a banner problem, let the caller know.
            raise
        except Exception:
            logger.exception("Unexpected error sending banner")
            return None

        if self._file_id is None:
            await self._remember(message)
        return message

    async def _remember(self, message: Message) -> None:
        async with self._lock:
            if self._file_id is not None:
                return
            if message.photo:
                # Last entry is the highest resolution Telegram stored.
                self._file_id = message.photo[-1].file_id
                logger.info("Banner cached as file_id, no more uploads")
