"""The referral screen: a balance of confirmed friends, and a shop to spend it.

Friends are a currency rather than an automatic reward. The balance grows on
its own — a friend counts once they join the channel, credited by the
maintenance sweep — but nothing is granted until the user chooses to spend it.

That choice is the point. A day of Premium that lands by itself while someone
is not using the bot is a day they never notice; held as a balance it stays
theirs until they want it, and the shop gives them a reason to come back.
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
from services.formatting import plural_days

logger = logging.getLogger(__name__)
router = Router(name="referral")


async def _referral_screen(
    bot, user: User, lang: str, repo: Repo, config: Config
) -> tuple[str, str]:
    """Balance, price list and the invite link. Returns (text, link)."""
    me = await bot.me()
    link = f"https://t.me/{me.username}?start=ref_{user.id}"
    balance = user.referral_balance
    pending = await repo.pending_referrals(user.id)
    prices = sorted(config.limits.referral_prices)

    # A tick against what is already affordable turns a price list into
    # something the reader can act on at a glance.
    rows = "\n".join(
        t(
            lang,
            "referral.price_ok" if balance >= cost else "referral.price",
            cost=cost, days_text=plural_days(lang, days),
        )
        for cost, days in prices
    )

    nxt = next(((cost, days) for cost, days in prices if cost > balance), None)
    goal = (
        t(lang, "referral.to_next", left=nxt[0] - balance,
          days_text=plural_days(lang, nxt[1]))
        if nxt
        else t(lang, "referral.all_affordable")
    )

    text = t(
        lang, "referral.info",
        balance=balance, shop=rows, goal=goal, link=link,
    )
    if pending:
        text += t(lang, "referral.pending", pending=pending)
    return text, link


async def _render(call: CallbackQuery, user: User, lang: str, repo: Repo, config: Config):
    text, link = await _referral_screen(call.bot, user, lang, repo, config)
    await _safe_edit(
        call, text,
        kb.referral_shop(lang, link, config.limits.referral_prices, user.referral_balance),
    )


@router.callback_query(F.data == "ref:show")
async def cb_referral(
    call: CallbackQuery, user: User, lang: str, repo: Repo, config: Config
) -> None:
    await call.answer()
    await _render(call, user, lang, repo, config)


@router.message(Command("invite"))
async def cmd_referral(
    message: Message, user: User, lang: str, repo: Repo, config: Config
) -> None:
    text, link = await _referral_screen(message.bot, user, lang, repo, config)
    await message.answer(
        text,
        reply_markup=kb.referral_shop(
            lang, link, config.limits.referral_prices, user.referral_balance
        ),
    )


@router.callback_query(F.data.startswith("ref:buy:"))
async def cb_buy(
    call: CallbackQuery, user: User, lang: str, repo: Repo, config: Config
) -> None:
    """Spend friends on Premium.

    The offer is re-read from config rather than trusted from the callback: the
    button carries the price it was drawn with, and an old message must not be
    able to buy at a price that no longer exists.
    """
    try:
        _, _, raw_cost, raw_days = call.data.split(":")
        cost, days = int(raw_cost), int(raw_days)
    except ValueError:
        await call.answer()
        return

    if (cost, days) not in config.limits.referral_prices:
        logger.info("Stale referral offer %s/%s from %s", cost, days, user.id)
        await call.answer(t(lang, "referral.offer_gone"), show_alert=True)
        # Re-render so they see the current prices instead of the stale ones.
        fresh = await repo.get_user(user.id)
        await _render(call, fresh or user, lang, repo, config)
        return

    if user.referral_balance < cost:
        await call.answer(
            t(lang, "referral.not_enough", left=cost - user.referral_balance),
            show_alert=True,
        )
        return

    until = await repo.spend_referral_credits(user.id, cost, days)
    if until is None:
        # Lost a race, or the balance moved between render and tap.
        await call.answer(t(lang, "referral.not_enough", left=cost), show_alert=True)
        return

    refreshed = await repo.get_user(user.id)
    await call.answer(t(lang, "referral.bought_toast"))
    await _safe_edit(
        call,
        t(
            lang, "referral.bought",
            days_text=plural_days(lang, days), until=until[:10],
            balance=refreshed.referral_balance if refreshed else 0,
        ),
        kb.back_to_menu(lang),
    )
