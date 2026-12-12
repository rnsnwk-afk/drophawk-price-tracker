"""The last router. Nothing the user does may end in silence.

Two ways a message reaches nobody, both of which read as "the bot is dead":

**Text outside any flow.** Someone types "btc" at the main menu. Every text
handler in the bot is scoped to an FSM state, so an unscoped message matched
nothing at all and got no reply.

**A button from an older conversation.** The wizard's callbacks are scoped to
their state too. Persisted FSM state makes this rarer than it was, but it cannot
make it impossible — a message from before the state expired, or from a flow
that has since been finished elsewhere, still carries live-looking buttons.
Tapping one leaves the spinner turning until Telegram times it out.

This router must be registered LAST. aiogram tries routers in order, so anything
here only runs once every real handler has declined the update.
"""
from __future__ import annotations

import logging

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

import keyboards as kb
from locales import t

logger = logging.getLogger(__name__)
router = Router(name="fallback")


@router.message(F.text)
async def on_stray_text(message: Message, state: FSMContext, lang: str) -> None:
    """Answer anything that reached the end of the chain.

    State is cleared first: arriving here at all means whatever flow the user
    thought they were in is not one this bot can continue.
    """
    current = await state.get_state()
    if current is not None:
        # A state exists but no handler in it wanted this message — a wizard
        # step that only accepts a button, say. Log it: repeated entries here
        # mean a flow with no exit, which is a bug, not user error.
        logger.info("Unhandled message in state %s", current)
    await state.clear()
    await message.answer(t(lang, "fallback.text"), reply_markup=kb.main_menu(lang))


@router.callback_query()
async def on_stale_callback(call: CallbackQuery, state: FSMContext, lang: str) -> None:
    """Answer a button no live flow owns any more.

    call.answer() is not optional: without it Telegram spins the button until it
    times out, which looks far more broken than an honest "this expired".
    """
    logger.info("Stale callback %r from %s", call.data, call.from_user.id)
    await state.clear()
    await call.answer(t(lang, "fallback.expired"), show_alert=False)
    try:
        await call.message.answer(t(lang, "fallback.text"), reply_markup=kb.main_menu(lang))
    except Exception:
        logger.debug("Could not deliver the fallback menu to %s", call.from_user.id)
