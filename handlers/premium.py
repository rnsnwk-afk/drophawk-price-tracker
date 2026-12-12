"""Telegram Stars subscription.

Notes that cost time to rediscover:

* Digital goods inside Telegram must be sold in Stars (XTR). `provider_token`
  stays empty — passing one is what produces the confusing CURRENCY_INVALID.
* `subscription_period` only accepts 2592000 (30 days).
* `successful_payment` can be delivered more than once. Every grant is keyed on
  `telegram_payment_charge_id`, so a redelivery is recorded and ignored rather
  than silently stacking another month.
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone

from aiogram import F, Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.types import (
    CallbackQuery,
    LabeledPrice,
    Message,
    PreCheckoutQuery,
)

import keyboards as kb
from config import Config
from db.repo import Repo, User
from handlers.start import _safe_edit
from locales import t
from services.formatting import tracker_limit

logger = logging.getLogger(__name__)
router = Router(name="premium")

PAYLOAD_PREFIX = "premium_month"


async def _invoice_link(bot, user_id: int, lang: str, config: Config) -> str | None:
    """Returns None on failure so the caller can still render the pitch —
    a broken payment button is better than no premium screen at all."""
    stars = config.pricing.premium_stars_month
    try:
        return await bot.create_invoice_link(
            title=t(lang, "premium.invoice_title"),
            description=t(lang, "premium.invoice_desc"),
            payload=f"{PAYLOAD_PREFIX}:{user_id}",
            currency="XTR",
            prices=[LabeledPrice(label=t(lang, "premium.invoice_title"), amount=stars)],
            subscription_period=config.pricing.subscription_period,
        )
    except TelegramBadRequest as e:
        logger.error("create_invoice_link failed for %s: %s", user_id, e)
        return None


@router.callback_query(F.data == "premium:show")
async def cb_premium(
    call: CallbackQuery, user: User, lang: str, repo: Repo, config: Config
) -> None:
    await call.answer()
    if user.is_premium and user.premium_until:
        used = await repo.count_trackers(user.id)
        await _safe_edit(
            call,
            t(
                lang,
                "premium.active",
                until=user.premium_until[:10],
                used=used,
                limit=tracker_limit(user, config.limits),
            ),
            kb.back_to_menu(lang),
        )
        return

    link = await _invoice_link(call.bot, user.id, lang, config)
    await _safe_edit(
        call,
        t(
            lang,
            "premium.pitch",
            premium_limit=config.limits.premium_trackers,
            free_limit=config.limits.free_trackers,
            stars=config.pricing.premium_stars_month,
        ),
        kb.premium_buy(lang, config.pricing.premium_stars_month, invoice_url=link),
    )


@router.callback_query(F.data == "premium:buy")
async def cb_buy(call: CallbackQuery, user: User, lang: str, config: Config) -> None:
    """Fallback path: reached only when link creation failed earlier, or from a
    screen built without one (the tracker limit prompt). Swaps the button for a
    real payment URL instead of dumping the link into the chat as text."""
    link = await _invoice_link(call.bot, user.id, lang, config)
    if link is None:
        await call.answer(t(lang, "error.generic"), show_alert=True)
        return

    await call.answer()
    await _safe_edit(
        call,
        t(
            lang,
            "premium.pitch",
            premium_limit=config.limits.premium_trackers,
            free_limit=config.limits.free_trackers,
            stars=config.pricing.premium_stars_month,
        ),
        kb.premium_buy(lang, config.pricing.premium_stars_month, invoice_url=link),
    )


@router.pre_checkout_query()
async def on_pre_checkout(query: PreCheckoutQuery) -> None:
    """Telegram gives ~10 seconds here. Do no slow work — just approve.
    Validation of what was bought happens in the successful_payment handler."""
    try:
        await query.answer(ok=True)
    except TelegramBadRequest as e:
        logger.error("pre_checkout answer failed: %s", e)


@router.message(F.successful_payment)
async def on_paid(message: Message, user: User, lang: str, repo: Repo, config: Config) -> None:
    payment = message.successful_payment
    charge_id = payment.telegram_payment_charge_id

    is_recurring = bool(getattr(payment, "is_recurring", False))
    expiry = getattr(payment, "subscription_expiration_date", None)
    if isinstance(expiry, datetime):
        until = expiry.astimezone(timezone.utc)
    elif isinstance(expiry, int):
        until = datetime.fromtimestamp(expiry, tz=timezone.utc)
    else:
        until = datetime.now(timezone.utc) + timedelta(
            seconds=config.pricing.subscription_period
        )

    fresh = await repo.record_payment(
        user_id=user.id,
        charge_id=charge_id,
        stars=payment.total_amount,
        is_recurring=is_recurring,
        period_until=until,
    )
    if not fresh:
        logger.info("Duplicate successful_payment %s for user %s, ignoring", charge_id, user.id)
        return

    await repo.grant_premium(user.id, until)
    # Anything a previous lapse paused comes back with the subscription.
    restored = await repo.restore_paused_trackers(user.id)
    logger.info(
        "Premium granted to %s until %s (%s stars, recurring=%s)",
        user.id, until.date(), payment.total_amount, is_recurring,
    )

    refreshed = await repo.get_user(user.id)
    limit = tracker_limit(refreshed or user, config.limits)
    text = t(lang, "premium.thanks", until=until.strftime("%Y-%m-%d"), limit=limit)
    if restored:
        text += t(lang, "premium.restored", count=restored)
    await message.answer(text, reply_markup=kb.main_menu(lang))
