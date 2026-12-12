"""Admin panel: stats, system health, user lookup and broadcast.

Gated by an explicit filter on the router, not by an `if` inside each handler —
a check you have to remember to write is a check you will eventually forget.
That filter covers callbacks too, so every `adm:` button is protected without
each handler re-checking.

The panel exists because the alternative is SSHing into a phone. What it shows
is chosen the same way `Repo.stats` was: the numbers an operator acts on,
including the unflattering ones. A dashboard that only reports growth is how
you miss a dead price source for a week.
"""
from __future__ import annotations

import logging
import os
import time

from aiogram import F, Router
from aiogram.filters import BaseFilter, Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, Message

import keyboards as kb
from config import Config
from db.repo import Repo
from handlers.start import _safe_edit
from locales import t
from providers.base import ProviderRegistry
from services.broadcast import BroadcastResult, Broadcaster
from services.sender import Sender

logger = logging.getLogger(__name__)
router = Router(name="admin")

# Throughput of services/broadcast.py, used only for the ETA shown to the admin.
MSGS_PER_SECOND = 25

STARTED_AT = time.monotonic()


class Broadcast(StatesGroup):
    waiting_message = State()
    waiting_confirm = State()


class AdminLookup(StatesGroup):
    waiting_user_id = State()


class IsAdmin(BaseFilter):
    def __init__(self, admin_ids: set[int]) -> None:
        self._admin_ids = admin_ids

    async def __call__(self, event: Message | CallbackQuery) -> bool:
        return bool(event.from_user and event.from_user.id in self._admin_ids)


def setup_admin(config: Config) -> Router:
    admin = IsAdmin(config.admin_ids)
    router.message.filter(admin)
    router.callback_query.filter(admin)
    return router


@router.message(Command("admin"))
async def cmd_admin(
    message: Message, state: FSMContext, lang: str, repo: Repo
) -> None:
    await state.clear()
    await message.answer(
        t(lang, "admin.panel"),
        reply_markup=kb.admin_menu(lang),
    )


@router.callback_query(F.data == "adm:menu")
async def cb_admin_menu(
    call: CallbackQuery, state: FSMContext, lang: str, repo: Repo
) -> None:
    await state.clear()
    await call.answer()
    await _safe_edit(
        call, t(lang, "admin.panel"), kb.admin_menu(lang)
    )


# -------------------------------------------------------------------- stats


async def _stats_text(lang: str, repo: Repo) -> str:
    text = t(lang, "admin.stats", **await repo.stats())
    top = await repo.top_assets()
    if top:
        rows = "\n".join(
            f"{i}. {title} - {count}" for i, (title, count) in enumerate(top, 1)
        )
        text += t(lang, "admin.top_assets", rows=rows)
    return text


@router.message(Command("stats"))
async def cmd_stats(message: Message, lang: str, repo: Repo) -> None:
    await message.answer(
        await _stats_text(lang, repo), reply_markup=kb.admin_back(lang, "adm:stats")
    )


@router.callback_query(F.data == "adm:stats")
async def cb_stats(call: CallbackQuery, lang: str, repo: Repo) -> None:
    await call.answer()
    await _safe_edit(
        call, await _stats_text(lang, repo), kb.admin_back(lang, "adm:stats")
    )


# ------------------------------------------------------------------- health


def _uptime(seconds: float) -> str:
    seconds = int(seconds)
    days, rem = divmod(seconds, 86400)
    hours, rem = divmod(rem, 3600)
    minutes = rem // 60
    if days:
        return f"{days}d {hours}h"
    if hours:
        return f"{hours}h {minutes}m"
    return f"{minutes}m"


@router.callback_query(F.data == "adm:health")
async def cb_health(
    call: CallbackQuery,
    lang: str,
    repo: Repo,
    config: Config,
    registry: ProviderRegistry,
    sender: Sender,
) -> None:
    """Is the machine actually working right now.

    Deliberately live numbers rather than stored ones: a queue that is backing
    up and a source that stopped answering are both invisible in the stats
    screen, and both mean nobody is getting alerts.
    """
    await call.answer()

    lines = []
    for row in await repo.provider_health():
        failing = row["failing"] or 0
        mark = "⚠️" if failing else "✅"
        lines.append(
            t(
                lang, "admin.health_provider",
                mark=mark, provider=row["provider"], assets=row["assets"],
                failing=failing, newest=(row["newest"] or "-")[:16],
            )
        )
    if not lines:
        lines.append(t(lang, "admin.health_idle"))

    try:
        db_mb = os.path.getsize(config.db_path) / (1024 * 1024)
    except OSError:
        db_mb = 0.0

    await _safe_edit(
        call,
        t(
            lang, "admin.health",
            uptime=_uptime(time.monotonic() - STARTED_AT),
            providers="\n".join(lines),
            queue=sender.pending,
            db=f"{db_mb:.1f}",
            enabled=", ".join(registry.slugs) or "-",
        ),
        kb.admin_back(lang, "adm:health"),
    )


# --------------------------------------------------------------- user lookup


@router.callback_query(F.data == "adm:user")
async def cb_user_ask(call: CallbackQuery, state: FSMContext, lang: str) -> None:
    await state.set_state(AdminLookup.waiting_user_id)
    await call.answer()
    await _safe_edit(call, t(lang, "admin.user_ask"), kb.admin_back(lang))


@router.message(AdminLookup.waiting_user_id, F.text)
async def on_user_id(
    message: Message, state: FSMContext, lang: str, repo: Repo
) -> None:
    raw = (message.text or "").strip().lstrip("#")
    if not raw.isdigit():
        await message.answer(t(lang, "admin.user_bad_id"), reply_markup=kb.admin_back(lang))
        return

    await state.clear()
    card = await repo.user_card(int(raw))
    if card is None:
        await message.answer(
            t(lang, "admin.user_not_found", user_id=raw), reply_markup=kb.admin_back(lang)
        )
        return
    await message.answer(
        _card_text(lang, card),
        reply_markup=kb.admin_user_actions(lang, int(raw), card["user"].is_premium),
    )


def _card_text(lang: str, card: dict) -> str:
    user = card["user"]
    return t(
        lang,
        "admin.user_card",
        user_id=user.id,
        lang_code=user.lang,
        status=t(lang, "admin.user_active" if user.is_active else "admin.user_blocked"),
        premium=(
            t(lang, "admin.user_premium_until", until=(user.premium_until or "")[:10])
            if user.is_premium
            else t(lang, "admin.user_free")
        ),
        trackers=card["trackers"],
        paused=card["paused"],
        bonus=user.bonus_slots,
        referrals=card["referrals"],
        referrals_pending=card["referrals_pending"],
        stars=card["stars"],
        payments=card["payments"],
    )


@router.callback_query(F.data.startswith("adm:card:"))
async def cb_user_card(call: CallbackQuery, lang: str, repo: Repo) -> None:
    try:
        user_id = int(call.data.split(":")[2])
    except (IndexError, ValueError):
        await call.answer()
        return
    card = await repo.user_card(user_id)
    if card is None:
        await call.answer(t(lang, "admin.user_gone"), show_alert=True)
        return
    await call.answer()
    await _safe_edit(
        call,
        _card_text(lang, card),
        kb.admin_user_actions(lang, user_id, card["user"].is_premium),
    )


@router.callback_query(F.data.startswith("adm:grant:"))
async def cb_grant(call: CallbackQuery, lang: str, repo: Repo, sender: Sender) -> None:
    """Comp someone Premium.

    Reuses add_premium_days, the same call the referral ladder makes, so a
    hand-granted month extends an existing subscription instead of truncating
    it — and the recipient is told, because a silent upgrade looks like a bug.
    """
    try:
        _, _, raw_id, raw_days = call.data.split(":")
        user_id, days = int(raw_id), int(raw_days)
    except ValueError:
        await call.answer()
        return

    until = await repo.add_premium_days(user_id, days)
    if until is None:
        await call.answer(t(lang, "admin.user_gone"), show_alert=True)
        return

    logger.info("Admin %s granted %s days of premium to %s",
                call.from_user.id, days, user_id)
    card = await repo.user_card(user_id)
    target_lang = card["user"].lang if card else "en"
    await sender.enqueue(
        user_id, t(target_lang, "premium.gifted", days=days, until=until[:10])
    )

    await call.answer(t(lang, "admin.granted", days=days))
    if card:
        await _safe_edit(
            call,
            _card_text(lang, card),
            kb.admin_user_actions(lang, user_id, card["user"].is_premium),
        )


@router.callback_query(F.data.startswith("adm:revoke:"))
async def cb_revoke(call: CallbackQuery, lang: str, repo: Repo) -> None:
    try:
        user_id = int(call.data.split(":")[2])
    except (IndexError, ValueError):
        await call.answer()
        return

    revoked = await repo.revoke_premium(user_id)
    logger.info("Admin %s revoked premium from %s (changed=%s)",
                call.from_user.id, user_id, revoked)
    card = await repo.user_card(user_id)
    if card is None:
        await call.answer(t(lang, "admin.user_gone"), show_alert=True)
        return
    await call.answer(t(lang, "admin.revoked" if revoked else "admin.nothing_to_do"))
    await _safe_edit(
        call,
        _card_text(lang, card),
        kb.admin_user_actions(lang, user_id, card["user"].is_premium),
    )


# ----------------------------------------------------------------- broadcast


@router.message(Command("broadcast"))
async def cmd_broadcast(
    message: Message, state: FSMContext, lang: str, broadcaster: Broadcaster
) -> None:
    if broadcaster.running:
        await message.answer(t(lang, "bc.running"), reply_markup=kb.broadcast_stop(lang))
        return
    await state.set_state(Broadcast.waiting_message)
    await message.answer(t(lang, "bc.ask"))


@router.callback_query(F.data == "adm:bc")
async def cb_broadcast_start(
    call: CallbackQuery, state: FSMContext, lang: str, broadcaster: Broadcaster
) -> None:
    if broadcaster.running:
        await call.answer()
        await _safe_edit(call, t(lang, "bc.running"), kb.broadcast_stop(lang))
        return
    await state.set_state(Broadcast.waiting_message)
    await call.answer()
    await _safe_edit(call, t(lang, "bc.ask"), kb.admin_back(lang))


@router.message(Broadcast.waiting_message)
async def on_broadcast_message(
    message: Message, state: FSMContext, lang: str, repo: Repo
) -> None:
    """Store the message *id*, not its content.

    Delivery uses copy_message, so whatever the admin composed — formatting,
    photo, buttons — goes out byte-identical. Re-serialising it by hand is how
    broadcasts end up with broken markup.
    """
    count = len(await repo.broadcast_recipients())
    await state.update_data(from_chat_id=message.chat.id, message_id=message.message_id)
    await state.set_state(Broadcast.waiting_confirm)

    minutes = max(1, round(count / MSGS_PER_SECOND / 60))
    await message.answer(
        t(lang, "bc.preview", count=count, minutes=minutes),
        reply_markup=kb.broadcast_confirm(lang),
    )


@router.callback_query(Broadcast.waiting_confirm, F.data == "bc:cancel")
async def cb_broadcast_cancel(call: CallbackQuery, state: FSMContext, lang: str) -> None:
    await state.clear()
    await call.answer()
    await call.message.edit_text(t(lang, "cancelled"))


@router.callback_query(Broadcast.waiting_confirm, F.data == "bc:go")
async def cb_broadcast_go(
    call: CallbackQuery, state: FSMContext, lang: str, broadcaster: Broadcaster
) -> None:
    data = await state.get_data()
    await state.clear()

    from_chat_id = data.get("from_chat_id")
    message_id = data.get("message_id")
    if not from_chat_id or not message_id:
        await call.answer(t(lang, "error.generic"), show_alert=True)
        return

    status = await call.message.edit_text(
        t(lang, "bc.started"), reply_markup=kb.broadcast_stop(lang)
    )

    async def on_progress(result: BroadcastResult) -> None:
        try:
            await status.edit_text(
                t(
                    lang,
                    "bc.progress",
                    done=result.done,
                    total=result.total,
                    blocked=result.blocked,
                ),
                reply_markup=kb.broadcast_stop(lang),
            )
        except Exception:
            # A failed progress update must never abort the broadcast itself.
            logger.debug("Could not update broadcast progress")

    async def on_done(result: BroadcastResult) -> None:
        try:
            await status.edit_text(
                t(
                    lang,
                    "bc.done",
                    sent=result.sent,
                    blocked=result.blocked,
                    failed=result.failed,
                    elapsed=result.elapsed,
                )
            )
        except Exception:
            logger.exception("Could not report broadcast completion")

    started = broadcaster.start(
        from_chat_id=from_chat_id,
        message_id=message_id,
        admin_id=call.from_user.id,
        on_progress=on_progress,
        on_done=on_done,
    )
    if not started:
        await call.answer(t(lang, "bc.running"), show_alert=True)
    else:
        await call.answer()


@router.callback_query(F.data == "bc:stop")
async def cb_broadcast_stop(call: CallbackQuery, lang: str, broadcaster: Broadcaster) -> None:
    broadcaster.cancel()
    await call.answer(t(lang, "bc.cancelled"), show_alert=True)
