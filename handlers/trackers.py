"""Tracker CRUD: the create wizard, the list, deletion.

The FSM always has an exit — every step keeps a Cancel button and /cancel
works from anywhere. Users get stranded in states far more often than you
expect, especially across a restart.
"""
from __future__ import annotations

import logging

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, Message

import keyboards as kb
from config import Config
from db.repo import Repo, User
from handlers.start import _safe_edit, drop_user_message, show_screen
from locales import t
from providers.base import ProviderError, ProviderRegistry
from services.formatting import (
    change_text,
    condition_text,
    distance_text,
    firing_distance,
    eval_interval_label,
    history_text,
    parse_threshold_input,
    quick_threshold,
    tracker_limit,
)

logger = logging.getLogger(__name__)
router = Router(name="trackers")

MAX_QUERY_LEN = 64


class NewTracker(StatesGroup):
    waiting_asset = State()
    waiting_direction = State()
    waiting_threshold = State()


class EditTracker(StatesGroup):
    waiting_threshold = State()


# ----------------------------------------------------------------- create flow


@router.callback_query(F.data == "new:start")
async def cb_new(
    call: CallbackQuery,
    state: FSMContext,
    user: User,
    lang: str,
    repo: Repo,
    config: Config,
    registry: ProviderRegistry,
) -> None:
    used = await repo.count_trackers(user.id)
    limit = tracker_limit(user, config.limits)
    if used >= limit:
        await call.answer()
        await _safe_edit(
            call,
            t(lang, "new.limit_reached", limit=limit),
            kb.main_menu(lang),
        )
        return

    await state.clear()
    await call.answer()
    providers = registry.all()
    if len(providers) == 1:
        await _ask_asset(call, state, lang, providers[0])
        return
    await _safe_edit(call, t(lang, "new.choose_provider"), kb.provider_choice(lang, providers))


@router.callback_query(F.data.startswith("new:provider:"))
async def cb_pick_provider(
    call: CallbackQuery, state: FSMContext, lang: str, registry: ProviderRegistry
) -> None:
    slug = call.data.split(":")[2]
    provider = registry.get(slug)
    if provider is None:
        await call.answer(t(lang, "error.generic"), show_alert=True)
        return
    await call.answer()
    await _ask_asset(call, state, lang, provider)


def _ask_markup(lang: str, provider, page: int = 0):
    """The asset step's keyboard: popular picks if the provider offers any.

    The wizard stays in `waiting_asset` behind these buttons, so typing keeps
    working — the picks are a shortcut past the keyboard, not the only way in.
    """
    if provider.popular:
        return kb.asset_picker(lang, provider, page)
    return kb.cancel_only(lang)


async def _ask_asset(call: CallbackQuery, state: FSMContext, lang: str, provider) -> None:
    await state.set_state(NewTracker.waiting_asset)
    # Remember which message is the wizard screen, so the steps that follow a
    # text reply can edit it instead of stacking a new message per step. It must
    # be the id _safe_edit hands back rather than the one we arrived with:
    # stepping off the photo menu replaces the message, and writing to the dead
    # id would leave a second screen behind at every step.
    screen = await _safe_edit(
        call, t(lang, provider.prompt_key), _ask_markup(lang, provider)
    )
    await state.update_data(provider=provider.slug, screen=screen)


@router.callback_query(NewTracker.waiting_asset, F.data.startswith("new:apage:"))
async def cb_asset_page(
    call: CallbackQuery, lang: str, registry: ProviderRegistry
) -> None:
    try:
        _, _, slug, raw_page = call.data.split(":", 3)
        page = int(raw_page)
    except ValueError:
        await call.answer()
        return

    provider = registry.get(slug)
    if provider is None:
        await call.answer(t(lang, "error.generic"), show_alert=True)
        return

    await call.answer()
    await _safe_edit(call, t(lang, provider.prompt_key), _ask_markup(lang, provider, page))


@router.callback_query(NewTracker.waiting_asset, F.data.startswith("new:pick:"))
async def cb_pick_asset(
    call: CallbackQuery,
    state: FSMContext,
    lang: str,
    user: User,
    registry: ProviderRegistry,
) -> None:
    """A popular pick, resolved the same way typed input is.

    It is NOT trusted as pre-validated: the id still goes through resolve(), so
    a coin delisted since this list was written fails as a normal lookup miss
    instead of creating a tracker that can never fetch a price.
    """
    # maxsplit: an asset id may contain a colon of its own (`cg:bitcoin`).
    try:
        _, _, slug, asset_id = call.data.split(":", 3)
    except ValueError:
        await call.answer()
        return

    provider = registry.get(slug)
    if provider is None:
        await call.answer(t(lang, "error.generic"), show_alert=True)
        return

    try:
        asset = await provider.resolve(asset_id)
    except ProviderError as e:
        logger.warning("%s unavailable for pick %r: %s", slug, asset_id, e)
        asset = None
    except Exception:
        logger.exception("resolve() failed for pick %r on %s", asset_id, slug)
        asset = None

    if asset is None or asset.price is None:
        key = "new.asset_not_found" if asset is None else provider.no_price_key
        logger.warning("Popular pick %r on %s did not resolve to a price", asset_id, slug)
        await call.answer()
        await _safe_edit(
            call,
            t(lang, key, title=asset.title if asset else asset_id),
            _ask_markup(lang, provider),
        )
        return

    await call.answer()
    text = await _offer_directions(state, lang, provider, asset)
    screen = await _safe_edit(
        call, text, kb.direction_choice(lang, allow_pct=user.is_premium)
    )
    await state.update_data(screen=screen)


async def _candidates(provider, query: str, limit: int = 6) -> list:
    """What the query might mean, or nothing. Never raises — an ambiguity
    lookup that fails just means falling back to resolve()."""
    try:
        return (await provider.search_candidates(query, limit=limit))[:limit]
    except ProviderError as e:
        logger.warning("%s candidates unavailable for %r: %s", provider.slug, query, e)
    except Exception:
        logger.exception("search_candidates() failed for %r on %s", query, provider.slug)
    return []


async def _suggestions(provider, query: str, limit: int = 5) -> list:
    """Near-misses for a failed lookup, or nothing.

    Best effort by definition: this runs after the user has already been
    disappointed once, so a provider that also fails here just means no
    suggestions — never a second error on top of the first.
    """
    try:
        return (await provider.suggest(query, limit=limit))[:limit]
    except ProviderError as e:
        logger.warning("%s suggest unavailable for %r: %s", provider.slug, query, e)
    except Exception:
        logger.exception("suggest() failed for %r on %s", query, provider.slug)
    return []


async def _offer_directions(state: FSMContext, lang: str, provider, asset) -> str:
    """Record the resolved asset and hand back the direction step's text."""
    await state.update_data(
        asset_id=asset.asset_id, asset_title=asset.title, price=asset.price
    )
    await state.set_state(NewTracker.waiting_direction)
    return t(
        lang,
        "new.asset_found",
        title=asset.title,
        price=provider.format_price(asset.price),
    )


@router.message(NewTracker.waiting_asset, F.text)
async def on_asset(
    message: Message,
    state: FSMContext,
    lang: str,
    user: User,
    registry: ProviderRegistry,
    config: Config,
) -> None:
    raw = (message.text or "").strip()
    data = await state.get_data()
    screen = data.get("screen")
    await drop_user_message(message)

    provider = registry.get(data.get("provider", ""))
    if provider is None:
        await state.clear()
        await message.answer(t(lang, "error.generic"), reply_markup=kb.main_menu(lang))
        return

    # Every retry below keeps the provider's own keyboard. Dropping to a bare
    # Cancel after one miss would strand the user with no way forward but typing
    # the thing that just failed.
    if len(raw) > MAX_QUERY_LEN:
        await show_screen(
            message.bot, message.chat.id, screen,
            t(lang, "new.asset_not_found"), _ask_markup(lang, provider),
        )
        return

    # Say something before the network call. A Steam lookup is two HTTP round
    # trips and can take seconds, during which the user has deleted their own
    # message (above) and sees nothing happening at all.
    screen = await show_screen(
        message.bot, message.chat.id, screen,
        t(lang, "new.searching", query=raw[:40]), None,
    )

    # Ask what the query could mean before assuming. Providers that map a query
    # to exactly one asset return nothing here and fall through to resolve().
    candidates = await _candidates(provider, raw)
    if len(candidates) > 1:
        await state.update_data(screen=screen)
        await show_screen(
            message.bot, message.chat.id, screen,
            t(lang, "new.choose_match", query=raw[:40]),
            kb.suggestion_picker(lang, provider, candidates, priced=True),
        )
        return
    # A single candidate is deliberately NOT auto-accepted. Candidates drop
    # unpriced entries, so a free game vanishes from its own search: "Dota 2"
    # leaves only "The Dota 2 Official Soundtrack", and taking it would silently
    # track the wrong thing — the exact failure this screen exists to prevent.
    # resolve() searches independently and correctly reports the game as free.

    try:
        asset = await provider.resolve(raw)
    except ProviderError as e:
        # An upstream refusal is a provider problem, not a user one. The
        # provider already logged the actionable message; a full traceback per
        # lookup would bury it under identical stack frames.
        logger.warning("%s unavailable for %r: %s", provider.slug, raw, e)
        asset = None
    except Exception:
        logger.exception("resolve() failed for %r on %s", raw, provider.slug)
        asset = None

    if asset is None:
        # Before giving up, ask the provider for near-misses. `suggest` searches
        # differently from `resolve` — crypto matches ticker prefixes, so "PEP"
        # finds PEPE where the exact lookup could not. Offering those as buttons
        # beats telling someone to check a spelling that was nearly right.
        matches = await _suggestions(provider, raw)
        if matches:
            await show_screen(
                message.bot, message.chat.id, screen,
                t(lang, "new.did_you_mean"), kb.suggestion_picker(lang, provider, matches),
            )
            return
        await show_screen(
            message.bot, message.chat.id, screen,
            t(lang, "new.asset_not_found"), _ask_markup(lang, provider),
        )
        return

    if asset.price is None:
        # Found, but there is no price to hang a threshold on. Telling the user
        # "not found" here sends them off to re-check a spelling that was right,
        # and they conclude the bot does not know their game.
        await show_screen(
            message.bot, message.chat.id, screen,
            t(lang, provider.no_price_key, title=asset.title), _ask_markup(lang, provider),
        )
        return

    text = await _offer_directions(state, lang, provider, asset)
    new_screen = await show_screen(
        message.bot, message.chat.id, screen, text,
        kb.direction_choice(lang, allow_pct=user.is_premium),
    )
    await state.update_data(screen=new_screen)


@router.callback_query(NewTracker.waiting_direction, F.data.startswith("new:dir:"))
async def cb_direction(
    call: CallbackQuery,
    state: FSMContext,
    lang: str,
    user: User,
    registry: ProviderRegistry,
    config: Config,
) -> None:
    direction = call.data.split(":")[2]
    if direction not in ("below", "above", "pct_drop"):
        await call.answer()
        return
    if direction == "pct_drop" and not user.is_premium:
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
            kb.premium_buy(lang, config.pricing.premium_stars_month),
        )
        return

    data = await state.get_data()
    provider = registry.get(data.get("provider", ""))
    if provider is None:
        await state.clear()
        await call.answer(t(lang, "error.generic"), show_alert=True)
        return

    await state.update_data(direction=direction)
    await state.set_state(NewTracker.waiting_threshold)
    await call.answer()

    price = float(data.get("price") or 0)
    key = "new.ask_threshold_pct" if direction == "pct_drop" else "new.ask_threshold_price"
    screen = await _safe_edit(
        call,
        t(
            lang, key,
            price=provider.format_price(price),
            example=provider.format_price(price * 0.9).split()[0],
        ),
        kb.threshold_picker(lang, direction, provider, price),
    )
    await state.update_data(screen=screen)


@router.callback_query(NewTracker.waiting_threshold, F.data.startswith("new:thr:"))
async def cb_quick_threshold(
    call: CallbackQuery,
    state: FSMContext,
    lang: str,
    user: User,
    repo: Repo,
    config: Config,
    registry: ProviderRegistry,
) -> None:
    """A one-tap threshold. Goes through exactly the same creation path as a
    typed one, so the bounds checks cannot be skipped by tapping."""
    try:
        step = int(call.data.split(":")[2])
    except (IndexError, ValueError):
        await call.answer()
        return

    data = await state.get_data()
    provider = registry.get(data.get("provider", ""))
    if provider is None:
        await state.clear()
        await call.answer(t(lang, "error.generic"), show_alert=True)
        return

    direction = data["direction"]
    current = float(data["price"])
    # Same helper the button label used, so the tracker stores exactly the
    # number the user was shown.
    value = quick_threshold(direction, current, step, provider.precision)

    await call.answer()
    created = await _create_tracker(
        user, lang, repo, config, provider, data, direction, current, value
    )
    await state.clear()
    await _safe_edit(call, created, kb.main_menu(lang))


@router.message(NewTracker.waiting_threshold, F.text)
async def on_threshold(
    message: Message,
    state: FSMContext,
    lang: str,
    user: User,
    repo: Repo,
    config: Config,
    registry: ProviderRegistry,
) -> None:
    data = await state.get_data()
    provider = registry.get(data.get("provider", ""))
    if provider is None:
        await state.clear()
        await message.answer(t(lang, "error.generic"), reply_markup=kb.main_menu(lang))
        return

    direction = data["direction"]
    current = float(data["price"])

    value, problem = _threshold_from_input(
        message.text or "", direction, current, provider.precision
    )
    if problem:
        example = "10%" if direction == "pct_drop" else f"{current * 0.9:.2f}"
        await message.answer(
            t(lang, problem, example=example),
            reply_markup=kb.threshold_picker(lang, direction, provider, current),
        )
        return

    created = await _create_tracker(
        user, lang, repo, config, provider, data, direction, current, value
    )
    await state.clear()
    await message.answer(created, reply_markup=kb.main_menu(lang))


def _threshold_from_input(
    raw: str, direction: str, current: float, precision: int
) -> tuple[float, str | None]:
    """Turn typed text into a stored threshold.

    Accepts a price ("68") or a percentage ("-7%", "7 %"), so the presets are a
    shortcut rather than the only way to express a percentage. Returns
    (value, problem_key); the value is meaningless when a problem is returned.

    A percentage goes through the same quick_threshold the buttons use, so a
    typed "-5%" and a tapped "−5%" produce the identical number.
    """
    parsed = parse_threshold_input(raw)
    if parsed is None:
        return 0.0, "new.bad_number"
    value, is_percent = parsed

    if is_percent and direction != "pct_drop":
        if current <= 0:
            # A percentage is meaningless with nothing to take it of. Only
            # reachable when editing a tracker whose asset has no known price.
            return 0.0, "new.percent_needs_price"
        pct = abs(value)
        # 100% below is a free asset and beyond that is a negative price.
        # Above has no such ceiling, so only the shared sanity bound applies.
        if pct <= 0 or (direction == "below" and pct >= 100):
            return 0.0, "new.threshold_out_of_range"
        value = quick_threshold(direction, current, pct, precision)
    elif is_percent:
        # pct_drop already IS a percentage; the sign is decoration.
        value = abs(value)

    return value, _threshold_problem(direction, current, value)


def _threshold_problem(direction: str, current: float, value: float) -> str | None:
    """Shared validation. An i18n key if the value is unusable, else None.

    Both the typed and the tapped path go through this, so a button can never
    become a way around a bound that typing enforces.
    """
    if direction == "pct_drop":
        return None if 1 <= value <= 99 else "new.threshold_out_of_range"
    if value <= 0:
        return "new.threshold_out_of_range"
    if current <= 0:
        # Editing a tracker whose asset currently has no price: there is nothing
        # to sanity-check against, and refusing every number would leave the
        # user unable to fix the tracker at all.
        return None
    # Sanity bounds: a threshold 1000x off the current price is a typo, and a
    # tracker that can never fire is just a slot the user wasted.
    if value > current * 1000 or value < current / 1000:
        return "new.threshold_out_of_range"
    already = (direction == "below" and current <= value) or (
        direction == "above" and current >= value
    )
    return "new.threshold_already_met" if already else None


async def _create_tracker(
    user: User,
    lang: str,
    repo: Repo,
    config: Config,
    provider,
    data: dict,
    direction: str,
    current: float,
    value: float,
) -> str:
    """Persist the tracker and render the confirmation. Returns the text."""
    # Re-check the limit here, not only at flow start: the user could have
    # opened two wizards in parallel, or premium could have lapsed mid-flow.
    used = await repo.count_trackers(user.id)
    limit = tracker_limit(user, config.limits)
    if used >= limit:
        return t(lang, "new.limit_reached", limit=limit)

    tracker_id = await repo.add_tracker(
        user_id=user.id,
        provider=provider.slug,
        asset_id=data["asset_id"],
        asset_title=data["asset_title"],
        direction=direction,
        threshold=value,
        base_price=current,
    )
    tracker = await repo.get_tracker(tracker_id, user.id)
    return t(
        lang,
        "new.created",
        title=data["asset_title"],
        condition=condition_text(lang, tracker, provider) if tracker else "",
        price=provider.format_price(current),
        interval=eval_interval_label(user, lang, config.limits, provider),
    )


# ------------------------------------------------------------------ list flow
#
# The entire list lives in ONE message that gets edited in place: list -> tap a
# tracker -> detail -> action -> back. Sending a message per tracker floods the
# chat and becomes unusable well before the premium cap of 100.


async def _tracker_card(
    lang: str,
    tracker,
    repo: Repo,
    registry: ProviderRegistry,
    change: float | None = None,
) -> str:
    provider = registry.get(tracker.provider)
    if provider is None:
        return t(lang, "error.generic")
    price = await repo.get_price(tracker.provider, tracker.asset_id)
    if not tracker.is_active:
        status = t(lang, "list.paused")
    elif not tracker.armed:
        status = t(lang, "list.disarmed")
    else:
        status = ""
    return t(
        lang,
        "list.item",
        title=tracker.asset_title,
        condition=condition_text(lang, tracker, provider),
        price=provider.format_price(price) if price else t(lang, "list.no_price"),
        change=change_text(lang, change),
        distance=distance_text(lang, tracker, price) if tracker.is_active else "",
        armed=status,
    )


async def _render_list(
    user: User,
    lang: str,
    repo: Repo,
    config: Config,
    registry: ProviderRegistry,
    page: int,
):
    """Builds the whole list screen.

    With exactly one tracker there is nothing to choose between, so the screen
    becomes that tracker's card with its actions — a selector button sitting
    directly under the same text it repeats is just noise.
    """
    trackers = await repo.list_trackers(user.id)
    limit = tracker_limit(user, config.limits)

    if not trackers:
        return t(lang, "list.empty"), kb.main_menu(lang)

    changes = await _changes_for(repo, trackers)

    if len(trackers) == 1:
        tracker = trackers[0]
        header = t(lang, "list.header", used=sum(1 for x in trackers if x.is_active), limit=limit)
        body = await _tracker_card(
            lang, tracker, repo, registry, changes.get(tracker.asset_id)
        )
        return f"{header}\n\n{body}", kb.tracker_detail(
            lang, tracker.id, only_one=True, is_active=tracker.is_active
        )

    trackers = await _by_urgency(repo, trackers)

    active = sum(1 for x in trackers if x.is_active)
    pages = max(1, (len(trackers) + kb.PAGE_SIZE - 1) // kb.PAGE_SIZE)
    page = max(0, min(page, pages - 1))
    chunk = trackers[page * kb.PAGE_SIZE : (page + 1) * kb.PAGE_SIZE]

    lines = [t(lang, "list.header", used=active, limit=limit), ""]
    for tracker in chunk:
        lines.append(
            await _tracker_card(lang, tracker, repo, registry, changes.get(tracker.asset_id))
        )
        lines.append("")

    return "\n".join(lines).strip(), kb.tracker_list(lang, chunk, page, pages)


async def _changes_for(repo: Repo, trackers: list) -> dict[str, float]:
    """Daily change for every asset on screen, one query per provider.

    Batched because this decorates a list: a query per row would turn one
    screen into a dozen round trips against a file on a phone.
    """
    by_provider: dict[str, list[str]] = {}
    for tracker in trackers:
        by_provider.setdefault(tracker.provider, []).append(tracker.asset_id)
    out: dict[str, float] = {}
    for provider, asset_ids in by_provider.items():
        out.update(await repo.price_changes(provider, list(set(asset_ids))))
    return out


async def _by_urgency(repo: Repo, trackers: list) -> list:
    """Closest to firing first.

    Creation order says nothing about what the user wants to see; with a
    premium cap of a hundred trackers, the one about to trigger is what the
    screen is for. Paused trackers sink — they cannot fire at all.
    """
    prices: dict[tuple[str, str], float | None] = {}
    for tracker in trackers:
        key = (tracker.provider, tracker.asset_id)
        if key not in prices:
            prices[key] = await repo.get_price(*key)
    return sorted(
        trackers,
        key=lambda x: (
            not x.is_active,
            firing_distance(x, prices[(x.provider, x.asset_id)]),
        ),
    )


@router.message(Command("trackers"))
async def cmd_trackers(
    message: Message, user: User, lang: str, repo: Repo, config: Config,
    registry: ProviderRegistry,
) -> None:
    text, markup = await _render_list(user, lang, repo, config, registry, 0)
    await message.answer(text, reply_markup=markup)


@router.callback_query(F.data == "list:show")
@router.callback_query(F.data.startswith("list:page:"))
async def cb_list(
    call: CallbackQuery,
    user: User,
    lang: str,
    repo: Repo,
    config: Config,
    registry: ProviderRegistry,
) -> None:
    page = 0
    if call.data.startswith("list:page:"):
        try:
            page = int(call.data.split(":")[2])
        except (IndexError, ValueError):
            page = 0

    await call.answer()
    text, markup = await _render_list(user, lang, repo, config, registry, page)
    await _safe_edit(call, text, markup)


@router.callback_query(F.data == "noop")
async def cb_noop(call: CallbackQuery) -> None:
    await call.answer()


@router.callback_query(F.data.startswith("list:view:"))
async def cb_view(
    call: CallbackQuery,
    user: User,
    lang: str,
    repo: Repo,
    registry: ProviderRegistry,
) -> None:
    try:
        tracker_id = int(call.data.split(":")[2])
    except (IndexError, ValueError):
        await call.answer()
        return

    tracker = await repo.get_tracker(tracker_id, user.id)
    if tracker is None:
        await call.answer(t(lang, "delete.not_found"), show_alert=True)
        return

    await call.answer()
    await _safe_edit(
        call,
        await _tracker_card(lang, tracker, repo, registry),
        kb.tracker_detail(lang, tracker.id, is_active=tracker.is_active),
    )


@router.callback_query(F.data.startswith("list:toggle:"))
async def cb_toggle_tracker(
    call: CallbackQuery,
    user: User,
    lang: str,
    repo: Repo,
    registry: ProviderRegistry,
) -> None:
    """Pause or resume, so "stop pinging me" does not have to mean "delete".

    The desired state travels in the callback rather than being read and
    flipped: two taps on a stale keyboard then converge on the same result
    instead of toggling each other back and forth.
    """
    try:
        _, _, raw_id, raw_active = call.data.split(":")
        tracker_id, active = int(raw_id), bool(int(raw_active))
    except ValueError:
        await call.answer()
        return

    changed = await repo.set_tracker_active(tracker_id, user.id, active)
    tracker = await repo.get_tracker(tracker_id, user.id)
    if tracker is None:
        await call.answer(t(lang, "delete.not_found"), show_alert=True)
        return

    # Not `changed`: a second tap that found the tracker already in the wanted
    # state is not an error, it just has nothing to report.
    await call.answer(
        t(lang, "tracker.resumed" if active else "tracker.paused") if changed else ""
    )
    await _safe_edit(
        call,
        await _tracker_card(lang, tracker, repo, registry),
        kb.tracker_detail(lang, tracker.id, is_active=tracker.is_active),
    )


@router.callback_query(F.data.startswith("list:del:"))
async def cb_delete_ask(
    call: CallbackQuery, user: User, lang: str, repo: Repo
) -> None:
    """Ask first. Deletion is the only irreversible action in the bot, and its
    button sits next to ones people tap constantly."""
    try:
        tracker_id = int(call.data.split(":")[2])
    except (IndexError, ValueError):
        await call.answer()
        return

    tracker = await repo.get_tracker(tracker_id, user.id)
    if tracker is None:
        await call.answer(t(lang, "delete.not_found"), show_alert=True)
        return

    await call.answer()
    await _safe_edit(
        call,
        t(lang, "delete.confirm", title=tracker.asset_title),
        kb.confirm_delete(lang, tracker.id),
    )


@router.callback_query(F.data.startswith("list:delyes:"))
async def cb_delete(
    call: CallbackQuery,
    user: User,
    lang: str,
    repo: Repo,
    config: Config,
    registry: ProviderRegistry,
) -> None:
    try:
        tracker_id = int(call.data.split(":")[2])
    except (IndexError, ValueError):
        await call.answer()
        return

    # Scoped by user_id inside the repo — a forged id cannot touch other rows.
    deleted = await repo.delete_tracker(tracker_id, user.id)
    if not deleted:
        await call.answer(t(lang, "delete.not_found"), show_alert=True)
        return

    await call.answer(t(lang, "deleted"))
    text, markup = await _render_list(user, lang, repo, config, registry, 0)
    await _safe_edit(call, text, markup)


@router.callback_query(F.data.startswith("list:hist:"))
async def cb_history(
    call: CallbackQuery,
    user: User,
    lang: str,
    repo: Repo,
    config: Config,
    registry: ProviderRegistry,
) -> None:
    """Price history — the feature the Premium pitch promises.

    Data is collected for everyone from the moment a tracker exists, so a user
    who subscribes sees real history immediately rather than an empty chart.
    """
    try:
        tracker_id = int(call.data.split(":")[2])
    except (IndexError, ValueError):
        await call.answer()
        return

    if not user.is_premium:
        await call.answer()
        await _safe_edit(
            call,
            t(lang, "history.premium_only"),
            kb.premium_buy(lang, config.pricing.premium_stars_month),
        )
        return

    tracker = await repo.get_tracker(tracker_id, user.id)
    if tracker is None:
        await call.answer(t(lang, "delete.not_found"), show_alert=True)
        return

    provider = registry.get(tracker.provider)
    if provider is None:
        await call.answer(t(lang, "error.generic"), show_alert=True)
        return

    hours = 24 * config.snapshot_retention_days
    points = await repo.price_history(tracker.provider, tracker.asset_id, hours=hours)
    await call.answer()
    await _safe_edit(
        call,
        history_text(lang, tracker.asset_title, provider, points, hours),
        kb.history_back(lang, tracker.id),
    )


# --------------------------------------------------------------- edit threshold


@router.callback_query(F.data.startswith("list:edit:"))
async def cb_edit(
    call: CallbackQuery,
    state: FSMContext,
    user: User,
    lang: str,
    repo: Repo,
    registry: ProviderRegistry,
) -> None:
    try:
        tracker_id = int(call.data.split(":")[2])
    except (IndexError, ValueError):
        await call.answer()
        return

    tracker = await repo.get_tracker(tracker_id, user.id)
    if tracker is None:
        await call.answer(t(lang, "delete.not_found"), show_alert=True)
        return

    provider = registry.get(tracker.provider)
    if provider is None:
        await call.answer(t(lang, "error.generic"), show_alert=True)
        return

    price = await repo.get_price(tracker.provider, tracker.asset_id)
    await state.set_state(EditTracker.waiting_threshold)
    await state.update_data(
        tracker_id=tracker.id,
        direction=tracker.direction,
        provider=tracker.provider,
        price=price,
        title=tracker.asset_title,
    )
    await call.answer()

    key = "edit.ask_pct" if tracker.direction == "pct_drop" else "edit.ask_price"
    threshold = (
        f"{tracker.threshold:g}"
        if tracker.direction == "pct_drop"
        else provider.format_price(tracker.threshold)
    )
    await _safe_edit(
        call,
        t(
            lang,
            key,
            title=tracker.asset_title,
            price=provider.format_price(price) if price else t(lang, "list.no_price"),
            threshold=threshold,
        ),
        # The presets need a current price to be computed from. Without one the
        # screen must not promise buttons it cannot draw.
        kb.threshold_picker(lang, tracker.direction, provider, price)
        if price
        else kb.cancel_only(lang),
    )


@router.callback_query(EditTracker.waiting_threshold, F.data.startswith("new:thr:"))
async def cb_edit_quick_threshold(
    call: CallbackQuery,
    state: FSMContext,
    user: User,
    lang: str,
    repo: Repo,
    registry: ProviderRegistry,
) -> None:
    """The same preset buttons, from the edit screen.

    They share a keyboard with creation and therefore a callback prefix, but
    not a state — without this handler the taps would fall through to the
    fallback router and be answered as expired.
    """
    try:
        step = int(call.data.split(":")[2])
    except (IndexError, ValueError):
        await call.answer()
        return

    data = await state.get_data()
    provider = registry.get(data.get("provider", ""))
    if provider is None:
        await state.clear()
        await call.answer(t(lang, "error.generic"), show_alert=True)
        return

    direction = data["direction"]
    current = float(data.get("price") or 0)
    if current <= 0:
        await call.answer(t(lang, "new.percent_needs_price"), show_alert=True)
        return

    value = quick_threshold(direction, current, step, provider.precision)
    problem = _threshold_problem(direction, current, value)
    if problem:
        await call.answer(t(lang, problem), show_alert=True)
        return

    base_price = current if direction == "pct_drop" else None
    ok = await repo.update_threshold(data["tracker_id"], user.id, value, base_price)
    await state.clear()
    await call.answer()

    if not ok:
        await _safe_edit(call, t(lang, "edit.failed"), kb.main_menu(lang))
        return

    shown = f"{value:g}%" if direction == "pct_drop" else provider.format_price(value)
    await _safe_edit(call, t(lang, "edit.done", threshold=shown), kb.main_menu(lang))


@router.message(EditTracker.waiting_threshold, F.text)
async def on_edit_threshold(
    message: Message,
    state: FSMContext,
    user: User,
    lang: str,
    repo: Repo,
    registry: ProviderRegistry,
) -> None:
    data = await state.get_data()
    provider = registry.get(data.get("provider", ""))
    if provider is None:
        await state.clear()
        await message.answer(t(lang, "error.generic"), reply_markup=kb.main_menu(lang))
        return

    direction = data["direction"]
    current = float(data.get("price") or 0)

    # The same parser and the same bounds as creation — an edit must not be a
    # back door around them, and a percentage has to work in both places or
    # users learn it works "sometimes".
    value, problem = _threshold_from_input(
        message.text or "", direction, current, provider.precision
    )
    if problem:
        example = "10%" if direction == "pct_drop" else f"{current * 0.9:.2f}"
        await message.answer(
            t(lang, problem, example=example),
            reply_markup=(
                kb.threshold_picker(lang, direction, provider, current)
                if current
                else kb.cancel_only(lang)
            ),
        )
        return

    base_price = current or None if direction == "pct_drop" else None

    ok = await repo.update_threshold(data["tracker_id"], user.id, value, base_price)
    await state.clear()

    if not ok:
        await message.answer(t(lang, "edit.failed"), reply_markup=kb.main_menu(lang))
        return

    shown = f"{value:g}%" if direction == "pct_drop" else provider.format_price(value)
    await message.answer(
        t(lang, "edit.done", threshold=shown), reply_markup=kb.main_menu(lang)
    )
