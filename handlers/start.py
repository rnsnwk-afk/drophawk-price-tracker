"""Start, menu, referral deep links, language switching."""
from __future__ import annotations

import logging

from aiogram import F, Router
from aiogram.filters import Command, CommandObject, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.exceptions import TelegramBadRequest
from aiogram.types import CallbackQuery, Message

import keyboards as kb
from config import Config
from db.repo import Repo, User
from locales import t
from services.banner import CAPTION_LIMIT, BannerCache
from services.sender import Sender
from services.subscription import SubscriptionGate
from services.formatting import tracker_limit

logger = logging.getLogger(__name__)
router = Router(name="start")


def _parse_ref(payload: str | None) -> int | None:
    if not payload or not payload.startswith("ref_"):
        return None
    raw = payload[4:]
    if not raw.isdigit() or len(raw) > 20:
        return None
    return int(raw)


@router.message(CommandStart(deep_link=True))
@router.message(CommandStart())
async def cmd_start(
    message: Message,
    command: CommandObject,
    state: FSMContext,
    user: User,
    lang: str,
    repo: Repo,
    config: Config,
    banner: BannerCache,
    gate: SubscriptionGate,
    sender: Sender,
) -> None:
    await state.clear()

    referred_now = False
    referrer_id = _parse_ref(command.args if command else None)
    # Only credit a referral if this user has never been referred before.
    if referrer_id and user.referred_by is None:
        referred_now = await repo.register_referral(referrer_id, user.id)
        if referred_now:
            logger.info("Referral: %s -> %s", referrer_id, user.id)
            refreshed = await repo.get_user(user.id)
            if refreshed:
                user = refreshed
            await _notify_referrer(message, repo, referrer_id, config)

    used = await repo.count_trackers(user.id)
    limit = tracker_limit(user, config.limits)

    text = t(lang, "start.greeting", used=used, limit=limit)
    if referred_now:
        text += "\n\n" + t(lang, "start.referred")

    # The gate is checked HERE, not in the middleware, so /start still runs.
    # That ordering is load-bearing: the referral deep link is registered above,
    # and blocking /start outright would silently drop it — the invitee would
    # subscribe, and the person who invited them would never get credited.
    #
    # Only invited users see it. Subscribing is what makes their referral count,
    # so it is the deal they arrived with; someone who found the bot on their
    # own agreed to nothing, and walling them costs a user to gain a follower.
    #
    # Nothing is sent before this check: a welcome banner sitting above a "you
    # cannot use this yet" wall reads as a broken screen, not as a pitch.
    if user.referred_by is not None and not await gate.is_subscribed(
        message.bot, user.id
    ):
        await message.answer(
            t(lang, "gate.required"),
            reply_markup=kb.subscribe_gate(lang, gate.invite_url),
        )
        return

    # Past the gate means subscribed, which is exactly what a referral needs.
    await _settle_own_referral(user, repo, sender)
    await _send_menu(message, banner, text, kb.main_menu(lang))


async def _settle_own_referral(user: User, repo: Repo, sender: Sender) -> None:
    """Credit the inviter the moment this user proves they subscribed.

    The hourly sweep would get there eventually, but "eventually" is up to an
    hour of silence right after the one action the programme asks for — long
    enough for both people to conclude it did not work. This runs at the exact
    moment subscription is confirmed, and the sweep stays as the safety net for
    anyone who subscribes without touching the bot again.

    Cheap to call unconditionally: confirm_referrals only matches rows that are
    still unrewarded, so for everyone else it is one indexed lookup.
    """
    try:
        for progress in await repo.confirm_referrals([user.id]):
            await sender.enqueue(
                progress.user_id,
                t(
                    progress.lang, "referral.confirmed",
                    added=progress.added, balance=progress.balance,
                ),
            )
    except Exception:
        # A referral that fails to settle must never block the invitee's own
        # first screen — the sweep will pick it up.
        logger.exception("Could not settle referral for %s", user.id)


async def _send_menu(message: Message, banner: BannerCache, text: str, markup) -> None:
    """The main menu as ONE message: the banner with the text as its caption.

    The banner belongs to this screen and no other, so nothing else in the bot
    sends it. Falls back to plain text when there is no banner file or the text
    outgrows a caption — the menu still has to arrive either way.
    """
    if banner.enabled and len(text) <= CAPTION_LIMIT:
        sent = await banner.send(
            message.bot, message.chat.id, caption=text, reply_markup=markup
        )
        if sent is not None:
            return
    await message.answer(text, reply_markup=markup)


async def _notify_referrer(
    message: Message, repo: Repo, referrer_id: int, config: Config
) -> None:
    """Tell the inviter someone arrived — and that the bonus is pending.

    Saying only "someone joined" while no slots appear reads as a bug, and the
    user comes back convinced the referral did not count. Stating the condition
    up front is cheaper than answering that question later.

    Best effort throughout: an inviter who blocked the bot must never break the
    new user's onboarding.
    """
    referrer = await repo.get_user(referrer_id)
    if not referrer or not referrer.is_active:
        return
    try:
        await message.bot.send_message(
            referrer_id,
            t(
                referrer.lang,
                "referral.new_joined",
                balance=referrer.referral_balance,
                pending=await repo.pending_referrals(referrer_id),
            ),
        )
    except Exception as e:
        logger.info("Could not notify referrer %s: %s", referrer_id, e)


async def _ref_link(message: Message, user_id: int) -> str:
    me = await message.bot.me()
    return f"https://t.me/{me.username}?start=ref_{user_id}"


@router.message(Command("menu"))
async def cmd_menu(
    message: Message, state: FSMContext, lang: str, banner: BannerCache
) -> None:
    await state.clear()
    await _send_menu(message, banner, t(lang, "menu.title"), kb.main_menu(lang))


@router.message(Command("help"))
async def cmd_help(message: Message, lang: str, config: Config) -> None:
    """The subscription middleware has always let /help through — there just
    was no handler behind it, so it fell to the bottom of the chain."""
    await message.answer(
        t(
            lang,
            "help.body",
            free=config.limits.free_trackers,
            premium=config.limits.premium_trackers,
            first_at=sorted(config.limits.referral_prices)[0][0],
        ),
        reply_markup=kb.main_menu(lang),
    )


@router.message(Command("cancel"))
async def cmd_cancel(message: Message, state: FSMContext, lang: str) -> None:
    await state.clear()
    await message.answer(t(lang, "cancelled"), reply_markup=kb.main_menu(lang))


@router.callback_query(F.data == "nav:menu")
async def cb_menu(
    call: CallbackQuery, state: FSMContext, lang: str, banner: BannerCache
) -> None:
    await state.clear()
    await call.answer()
    await _safe_edit(call, t(lang, "menu.title"), kb.main_menu(lang), banner)


@router.callback_query(F.data == "sub:check")
async def cb_sub_check(
    call: CallbackQuery,
    user: User,
    lang: str,
    repo: Repo,
    config: Config,
    banner: BannerCache,
    gate: SubscriptionGate,
    sender: Sender,
) -> None:
    """Re-check on demand, then deliver the real first screen.

    The cached answer is dropped first, otherwise the user is silently made to
    wait out a TTL they cannot see and concludes the button is broken.

    On success this is the user's actual arrival, so it gets the full greeting —
    banner included. They never saw it: the wall is shown before the banner, so
    a "you cannot use this yet" screen is never dressed up with a welcome image.
    """
    gate.forget(user.id)

    if not await gate.is_subscribed(call.bot, user.id):
        await call.answer(t(lang, "gate.not_yet"), show_alert=True)
        return

    await call.answer(t(lang, "gate.ok"))

    # This is THE moment a referral qualifies: the invitee just proved they
    # subscribed. Settling here rather than waiting for the hourly sweep is the
    # difference between the inviter hearing about it now and up to an hour of
    # silence right after the one action the programme asks for.
    await _settle_own_referral(user, repo, sender)

    # Drop the wall rather than editing it: the menu is a photo message and
    # Telegram will not turn the text wall into one.
    try:
        await call.message.delete()
    except TelegramBadRequest:
        logger.debug("Could not delete the gate message for %s", user.id)

    used = await repo.count_trackers(user.id)
    limit = tracker_limit(user, config.limits)

    await _send_menu(
        call.message,
        banner,
        t(lang, "start.greeting", used=used, limit=limit),
        kb.main_menu(lang),
    )


@router.callback_query(F.data == "lang:show")
async def cb_lang(call: CallbackQuery, lang: str) -> None:
    await call.answer()
    await _safe_edit(call, t(lang, "lang.choose"), kb.language_choice())


@router.callback_query(F.data.startswith("lang:set:"))
async def cb_lang_set(
    call: CallbackQuery, user: User, repo: Repo, banner: BannerCache
) -> None:
    new_lang = call.data.split(":")[2]
    if new_lang not in ("ru", "en"):
        await call.answer()
        return
    await repo.set_lang(user.id, new_lang)
    await call.answer(t(new_lang, "lang.set"))
    await _safe_edit(call, t(new_lang, "menu.title"), kb.main_menu(new_lang), banner)


async def _safe_edit(
    call: CallbackQuery, text: str, markup, banner: BannerCache | None = None
) -> int | None:
    """Keep the bot to one live screen, and return the id that screen now has.

    Pass `banner` for screens that ARE the main menu — they render as the photo
    with the text as its caption. Every other screen passes nothing and renders
    as plain text.

    Telegram cannot convert a message between media and text, so switching
    between those two kinds costs a delete plus a send rather than an edit. That
    is the price of having the banner live inside the menu message instead of
    above it; within one kind, navigation is still a plain in-place edit.

    Returns the message id now showing the screen, or None if it could not be
    delivered. Callers that keep editing one screen across steps must store it —
    a replaced message takes a new id, and writing to the old one silently
    stacks a second screen.
    """
    message = call.message
    is_media = bool(message.photo or message.video or message.animation)
    want_media = bool(banner and banner.enabled and len(text) <= CAPTION_LIMIT)

    if want_media == is_media:
        try:
            if is_media:
                await message.edit_caption(caption=text, reply_markup=markup)
            else:
                await message.edit_text(text, reply_markup=markup)
            return message.message_id
        except TelegramBadRequest as e:
            if "message is not modified" in str(e):
                return message.message_id
            logger.debug("Edit failed, replacing message: %s", e)

    return await _replace_screen(call, text, markup, banner if want_media else None)


async def _replace_screen(
    call: CallbackQuery, text: str, markup, banner: BannerCache | None
) -> int | None:
    """Swap the live screen for a message of the other kind."""
    try:
        await call.message.delete()
    except TelegramBadRequest:
        logger.debug("Could not delete the old screen for %s", call.from_user.id)

    if banner is not None:
        sent = await banner.send(
            call.bot, call.message.chat.id, caption=text, reply_markup=markup
        )
        if sent is not None:
            return sent.message_id
        # Banner unavailable — the screen still has to arrive, as text.

    try:
        sent = await call.message.answer(text, reply_markup=markup)
        return sent.message_id
    except TelegramBadRequest:
        logger.warning("Could not deliver screen to %s", call.from_user.id)
        return None


async def show_screen(bot, chat_id: int, message_id: int | None, text: str, markup):
    """Edit the wizard's screen in place, or create it.

    Returns the message id to keep using. Used by handlers that receive a text
    Message (and therefore have no callback to edit), so a multi-step wizard
    does not leave one message per step behind it.
    """
    if message_id:
        try:
            await bot.edit_message_text(
                chat_id=chat_id, message_id=message_id, text=text, reply_markup=markup
            )
            return message_id
        except TelegramBadRequest as e:
            if "message is not modified" in str(e):
                return message_id
            try:
                await bot.edit_message_caption(
                    chat_id=chat_id,
                    message_id=message_id,
                    caption=text,
                    reply_markup=markup,
                )
                return message_id
            except TelegramBadRequest:
                logger.debug("Screen %s unusable, creating a new one: %s", message_id, e)

    sent = await bot.send_message(chat_id, text, reply_markup=markup)
    return sent.message_id


async def drop_user_message(message: Message) -> None:
    """Remove the user's wizard input so the flow leaves no trail.

    Best effort: bots can only delete messages in a private chat for 48 hours,
    and a failure here must never break the step itself.
    """
    try:
        await message.delete()
    except TelegramBadRequest as e:
        logger.debug("Could not delete user message: %s", e)
