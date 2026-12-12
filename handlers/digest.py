"""Deal digest settings — a Premium perk.

The premium check lives here for the UI, and again in the subscriber query for
the actual send. Two checks is not redundancy: the UI one gives a useful "this
is Premium" screen, while the query one is what keeps a lapsed subscriber from
quietly continuing to receive it.
"""
from __future__ import annotations

import logging

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.types import CallbackQuery, Message

import keyboards as kb
from config import Config
from db.repo import Repo, User
from handlers.start import _safe_edit
from locales import t

logger = logging.getLogger(__name__)
router = Router(name="digest")


def _settings_text(lang: str, user: User) -> str:
    return t(
        lang,
        "digest.settings",
        status=t(lang, "digest.on" if user.digest_enabled else "digest.off"),
        min_discount=user.digest_min_discount,
    )


async def _render(call: CallbackQuery, user: User, lang: str, config: Config) -> None:
    if not user.is_premium:
        await _safe_edit(
            call,
            t(lang, "digest.premium_only"),
            kb.premium_buy(lang, config.pricing.premium_stars_month),
        )
        return
    await _safe_edit(
        call,
        _settings_text(lang, user),
        kb.digest_settings(lang, user.digest_enabled, user.digest_min_discount),
    )


@router.callback_query(F.data == "digest:show")
async def cb_digest(call: CallbackQuery, user: User, lang: str, config: Config) -> None:
    await call.answer()
    await _render(call, user, lang, config)


@router.callback_query(F.data.startswith("digest:toggle:"))
async def cb_toggle(
    call: CallbackQuery, user: User, lang: str, repo: Repo, config: Config
) -> None:
    if not user.is_premium:
        await call.answer()
        await _render(call, user, lang, config)
        return

    enabled = call.data.split(":")[2] == "1"
    await repo.set_digest(user.id, enabled=enabled)
    user.digest_enabled = enabled
    await call.answer()
    await _render(call, user, lang, config)


@router.callback_query(F.data.startswith("digest:min:"))
async def cb_min(
    call: CallbackQuery, user: User, lang: str, repo: Repo, config: Config
) -> None:
    if not user.is_premium:
        await call.answer()
        await _render(call, user, lang, config)
        return

    try:
        value = int(call.data.split(":")[2])
    except (IndexError, ValueError):
        await call.answer()
        return

    await repo.set_digest(user.id, min_discount=value)
    user.digest_min_discount = value
    await call.answer()
    await _render(call, user, lang, config)
