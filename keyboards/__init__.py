"""Inline keyboards. Callback data is namespaced so a stale button from an old
message can never be mistaken for a live one in another flow."""
from __future__ import annotations

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup
from aiogram.utils.keyboard import InlineKeyboardBuilder

from locales import t
from providers.base import PriceProvider


def _ellipsis(text: str, limit: int) -> str:
    """Telegram silently truncates long button labels mid-word; an explicit
    ellipsis at least reads as deliberate."""
    text = text.strip()
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def main_menu(lang: str) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    kb.button(text=t(lang, "btn.new_tracker"), callback_data="new:start")
    kb.button(text=t(lang, "btn.my_trackers"), callback_data="list:show")
    kb.button(text=t(lang, "btn.digest"), callback_data="digest:show")
    kb.button(text=t(lang, "btn.premium"), callback_data="premium:show")
    kb.button(text=t(lang, "btn.referral"), callback_data="ref:show")
    kb.button(text=t(lang, "btn.language"), callback_data="lang:show")
    kb.adjust(1, 1, 1, 2, 1)
    return kb.as_markup()


def provider_choice(lang: str, providers: list[PriceProvider]) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    for provider in providers:
        kb.button(
            text=t(lang, provider.title_key),
            callback_data=f"new:provider:{provider.slug}",
        )
    kb.button(text=t(lang, "btn.cancel"), callback_data="nav:menu")
    kb.adjust(1)
    return kb.as_markup()


def direction_choice(lang: str, allow_pct: bool) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    kb.button(text=t(lang, "btn.dir.below"), callback_data="new:dir:below")
    kb.button(text=t(lang, "btn.dir.above"), callback_data="new:dir:above")
    if allow_pct:
        kb.button(text=t(lang, "btn.dir.pct_drop"), callback_data="new:dir:pct_drop")
    kb.button(text=t(lang, "btn.cancel"), callback_data="nav:menu")
    kb.adjust(1)
    return kb.as_markup()


def cancel_only(lang: str) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    kb.button(text=t(lang, "btn.cancel"), callback_data="nav:menu")
    return kb.as_markup()


ASSET_PAGE_SIZE = 12


def asset_picker(lang: str, provider: PriceProvider, page: int = 0) -> InlineKeyboardMarkup:
    """The provider's popular assets, three to a row.

    Callback data carries the asset id verbatim, so the handler must split with
    a maxsplit — some ids contain a colon themselves (`cg:bitcoin`).
    """
    items = provider.popular
    pages = max(1, (len(items) + ASSET_PAGE_SIZE - 1) // ASSET_PAGE_SIZE)
    page = max(0, min(page, pages - 1))
    chunk = items[page * ASSET_PAGE_SIZE : (page + 1) * ASSET_PAGE_SIZE]

    kb = InlineKeyboardBuilder()
    for asset_id, label in chunk:
        kb.button(text=label, callback_data=f"new:pick:{provider.slug}:{asset_id}")
    kb.adjust(3)

    if pages > 1:
        nav = []
        if page > 0:
            nav.append(
                InlineKeyboardButton(
                    text="‹", callback_data=f"new:apage:{provider.slug}:{page - 1}"
                )
            )
        nav.append(InlineKeyboardButton(text=f"{page + 1}/{pages}", callback_data="noop"))
        if page < pages - 1:
            nav.append(
                InlineKeyboardButton(
                    text="›", callback_data=f"new:apage:{provider.slug}:{page + 1}"
                )
            )
        kb.row(*nav)

    kb.row(InlineKeyboardButton(text=t(lang, "btn.cancel"), callback_data="nav:menu"))
    return kb.as_markup()


PAGE_SIZE = 8


def tracker_list(lang: str, trackers: list, page: int, pages: int) -> InlineKeyboardMarkup:
    """Selector buttons for the list.

    Only used when there is something to select between. With a single tracker
    the button would just repeat the line of text directly above it, so the
    caller skips this and renders the detail card instead.
    """
    kb = InlineKeyboardBuilder()
    for tracker in trackers:
        if not tracker.is_active:
            icon = "⏸"
        elif tracker.direction == "above":
            icon = "📈"
        else:
            icon = "📉"
        kb.row(
            InlineKeyboardButton(
                text=f"{icon} {tracker.asset_title}",
                callback_data=f"list:view:{tracker.id}",
            )
        )

    if pages > 1:
        nav = []
        if page > 0:
            nav.append(InlineKeyboardButton(text="‹", callback_data=f"list:page:{page - 1}"))
        nav.append(InlineKeyboardButton(text=f"{page + 1}/{pages}", callback_data="noop"))
        if page < pages - 1:
            nav.append(InlineKeyboardButton(text="›", callback_data=f"list:page:{page + 1}"))
        kb.row(*nav)

    kb.row(InlineKeyboardButton(text=t(lang, "btn.menu"), callback_data="nav:menu"))
    return kb.as_markup()


# Offered as one-tap thresholds. Small enough that the first one is realistic,
# wide enough that the last one is a genuine "wake me only if it crashes".
THRESHOLD_STEPS = (5, 10, 20, 30)


def threshold_picker(
    lang: str, direction: str, provider: PriceProvider, price: float
) -> InlineKeyboardMarkup:
    """One-tap thresholds, labelled with the price they actually mean.

    Typing a number was the last step in the wizard that could not be tapped,
    and it is the step where people quit: it demands arithmetic against a price
    they have to scroll up to re-read. The buttons do that arithmetic and show
    the result, so "−10%" and the concrete price are the same button.

    The step is still a text state underneath, so anyone who wants an exact
    number just types it.
    """
    from services.formatting import quick_threshold

    kb = InlineKeyboardBuilder()
    for step in THRESHOLD_STEPS:
        if direction == "pct_drop":  # the threshold IS the percentage
            label = f"-{step}%"
        else:
            target = quick_threshold(direction, price, step, provider.precision)
            sign = "+" if direction == "above" else "-"
            label = f"{sign}{step}% · {provider.format_price(target)}"
        kb.button(text=label, callback_data=f"new:thr:{step}")
    kb.adjust(2)
    kb.row(InlineKeyboardButton(text=t(lang, "btn.cancel"), callback_data="nav:menu"))
    return kb.as_markup()


def confirm_delete(lang: str, tracker_id: int) -> InlineKeyboardMarkup:
    """Deletion is the only irreversible thing a user can do here, and it sat
    one tap away from the buttons they press all the time."""
    kb = InlineKeyboardBuilder()
    kb.row(
        InlineKeyboardButton(
            text=t(lang, "btn.delete_yes"), callback_data=f"list:delyes:{tracker_id}"
        ),
        InlineKeyboardButton(
            text=t(lang, "btn.keep"), callback_data=f"list:view:{tracker_id}"
        ),
    )
    return kb.as_markup()


def alert_actions(lang: str, tracker_id: int) -> InlineKeyboardMarkup:
    """Buttons on the alert itself.

    The alert is the one message the user is guaranteed to read, and it is
    exactly when they want to act — retune the threshold or drop the tracker.
    Without these they have to go find it by hand, which is where they give up.
    """
    kb = InlineKeyboardBuilder()
    kb.row(
        InlineKeyboardButton(
            text=t(lang, "btn.edit"), callback_data=f"list:edit:{tracker_id}"
        ),
        InlineKeyboardButton(
            text=t(lang, "btn.delete"), callback_data=f"list:del:{tracker_id}"
        ),
    )
    kb.row(InlineKeyboardButton(text=t(lang, "btn.my_trackers"), callback_data="list:show"))
    return kb.as_markup()


def suggestion_picker(
    lang: str, provider: PriceProvider, assets: list, priced: bool = False
) -> InlineKeyboardMarkup:
    """Candidates for a free-text query, or near-misses after one found nothing.

    Reuses the `new:pick:` callback, so a suggestion goes down exactly the same
    resolve-and-validate path as a popular pick — no second, laxer entry point
    into tracker creation.

    With `priced`, the price rides along in the label. Choosing between four
    similarly-named games is mostly choosing by price, and making someone tap
    each one to find out is the whole problem this screen exists to solve.
    """
    kb = InlineKeyboardBuilder()
    for asset in assets:
        label = asset.title
        if priced and asset.price is not None:
            label = f"{_ellipsis(label, 28)} · {provider.format_price(asset.price)}"
        else:
            label = _ellipsis(label, 40)
        kb.row(
            InlineKeyboardButton(
                text=label,
                callback_data=f"new:pick:{provider.slug}:{asset.asset_id}",
            )
        )
    kb.row(InlineKeyboardButton(text=t(lang, "btn.cancel"), callback_data="nav:menu"))
    return kb.as_markup()


def tracker_detail(
    lang: str,
    tracker_id: int,
    page: int = 0,
    only_one: bool = False,
    is_active: bool = True,
) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    kb.row(
        InlineKeyboardButton(
            text=t(lang, "btn.history"), callback_data=f"list:hist:{tracker_id}"
        ),
        InlineKeyboardButton(
            text=t(lang, "btn.edit"), callback_data=f"list:edit:{tracker_id}"
        ),
    )
    # Pause sits next to delete because it is the answer to the same impulse —
    # "stop pinging me about this" — without throwing the setup away.
    kb.row(
        InlineKeyboardButton(
            text=t(lang, "btn.pause" if is_active else "btn.resume"),
            callback_data=f"list:toggle:{tracker_id}:{int(not is_active)}",
        ),
        InlineKeyboardButton(
            text=t(lang, "btn.delete"), callback_data=f"list:del:{tracker_id}"
        ),
    )
    # With a single tracker there is no list to go back to — the card IS the list.
    if only_one:
        kb.row(InlineKeyboardButton(text=t(lang, "btn.menu"), callback_data="nav:menu"))
    else:
        kb.row(
            InlineKeyboardButton(text=t(lang, "btn.back"), callback_data=f"list:page:{page}")
        )
    return kb.as_markup()


def history_back(lang: str, tracker_id: int, page: int = 0) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    kb.row(
        InlineKeyboardButton(
            text=t(lang, "btn.back"), callback_data=f"list:view:{tracker_id}"
        )
    )
    kb.row(InlineKeyboardButton(text=t(lang, "btn.menu"), callback_data="nav:menu"))
    return kb.as_markup()


def back_to_menu(lang: str) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    kb.button(text=t(lang, "btn.menu"), callback_data="nav:menu")
    return kb.as_markup()


def premium_buy(
    lang: str, stars: int, invoice_url: str | None = None
) -> InlineKeyboardMarkup:
    """With an invoice_url the button pays directly — one tap, and the raw
    t.me/$... link never has to be shown to the user. Without one we fall back
    to a callback that generates the link on demand."""
    kb = InlineKeyboardBuilder()
    label = t(lang, "btn.buy_premium", stars=stars)
    if invoice_url:
        kb.row(InlineKeyboardButton(text=label, url=invoice_url))
    else:
        kb.row(InlineKeyboardButton(text=label, callback_data="premium:buy"))
    kb.row(InlineKeyboardButton(text=t(lang, "btn.menu"), callback_data="nav:menu"))
    return kb.as_markup()


def referral_shop(
    lang: str, link: str, prices: tuple[tuple[int, int], ...], balance: int
) -> InlineKeyboardMarkup:
    """The balance spent on Premium, one offer per row.

    Offers the user cannot afford stay visible and tappable rather than being
    hidden: they are the reason to keep inviting, and a shop that shows only
    what you can already buy never tells you what you are saving toward. A tap
    on a locked one answers with what is still missing.
    """
    kb = InlineKeyboardBuilder()
    for cost, days in sorted(prices):
        affordable = balance >= cost
        kb.row(
            InlineKeyboardButton(
                text=t(
                    lang,
                    "btn.ref_buy" if affordable else "btn.ref_locked",
                    cost=cost, days=days,
                ),
                callback_data=f"ref:buy:{cost}:{days}",
            )
        )
    share_url = (
        "https://t.me/share/url"
        f"?url={link}&text={t(lang, 'referral.share_text')}"
    )
    kb.row(InlineKeyboardButton(text=t(lang, "btn.share"), url=share_url))
    kb.row(InlineKeyboardButton(text=t(lang, "btn.menu"), callback_data="nav:menu"))
    return kb.as_markup()


def referral_share(lang: str, link: str) -> InlineKeyboardMarkup:
    share_url = (
        "https://t.me/share/url"
        f"?url={link}&text={t(lang, 'referral.share_text')}"
    )
    kb = InlineKeyboardBuilder()
    kb.row(InlineKeyboardButton(text=t(lang, "btn.share"), url=share_url))
    kb.row(InlineKeyboardButton(text=t(lang, "btn.menu"), callback_data="nav:menu"))
    return kb.as_markup()


def language_choice() -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    kb.button(text="Русский", callback_data="lang:set:ru")
    kb.button(text="English", callback_data="lang:set:en")
    kb.adjust(2)
    return kb.as_markup()


def subscribe_gate(lang: str, invite_url: str) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    if invite_url:
        kb.row(InlineKeyboardButton(text=t(lang, "btn.subscribe"), url=invite_url))
    kb.row(
        InlineKeyboardButton(text=t(lang, "btn.sub_check"), callback_data="sub:check")
    )
    return kb.as_markup()


def broadcast_confirm(lang: str) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    kb.row(
        InlineKeyboardButton(text=t(lang, "btn.bc_send"), callback_data="bc:go"),
        InlineKeyboardButton(text=t(lang, "btn.cancel"), callback_data="bc:cancel"),
    )
    return kb.as_markup()


def broadcast_stop(lang: str) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    kb.row(InlineKeyboardButton(text=t(lang, "btn.bc_stop"), callback_data="bc:stop"))
    return kb.as_markup()


DIGEST_STEPS = (30, 50, 70, 90)


def digest_settings(lang: str, enabled: bool, min_discount: int) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    kb.row(
        InlineKeyboardButton(
            text=t(lang, "btn.digest_off" if enabled else "btn.digest_on"),
            callback_data=f"digest:toggle:{int(not enabled)}",
        )
    )
    row = [
        InlineKeyboardButton(
            text=("• " if step == min_discount else "") + f"-{step}%",
            callback_data=f"digest:min:{step}",
        )
        for step in DIGEST_STEPS
    ]
    kb.row(*row)
    kb.row(InlineKeyboardButton(text=t(lang, "btn.menu"), callback_data="nav:menu"))
    return kb.as_markup()


# ------------------------------------------------------------------- admin
#
# Admin keyboards live here with the rest, but their callbacks are namespaced
# `adm:` and the whole admin router is behind an IsAdmin filter — so a
# non-admin who somehow gets one of these buttons gets nothing at all.


def admin_menu(lang: str) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    kb.row(
        InlineKeyboardButton(text=t(lang, "btn.adm_stats"), callback_data="adm:stats"),
        InlineKeyboardButton(text=t(lang, "btn.adm_health"), callback_data="adm:health"),
    )
    kb.row(
        InlineKeyboardButton(text=t(lang, "btn.adm_user"), callback_data="adm:user"),
        InlineKeyboardButton(text=t(lang, "btn.adm_bc"), callback_data="adm:bc"),
    )
    kb.row(InlineKeyboardButton(text=t(lang, "btn.menu"), callback_data="nav:menu"))
    return kb.as_markup()



def admin_back(lang: str, refresh: str | None = None) -> InlineKeyboardMarkup:
    """Back to the panel, plus an optional refresh that re-renders in place."""
    kb = InlineKeyboardBuilder()
    if refresh:
        kb.row(InlineKeyboardButton(text=t(lang, "btn.adm_refresh"), callback_data=refresh))
    kb.row(InlineKeyboardButton(text=t(lang, "btn.adm_panel"), callback_data="adm:menu"))
    return kb.as_markup()


GRANT_DAYS = (7, 30, 90)


def admin_user_actions(lang: str, user_id: int, is_premium: bool) -> InlineKeyboardMarkup:
    """Actions on one user.

    Granting is offered in fixed steps rather than as free input: comping a
    week or a month is the whole use case, and a typed number here is one
    fat finger away from a decade of free Premium.
    """
    kb = InlineKeyboardBuilder()
    kb.row(
        *[
            InlineKeyboardButton(
                text=t(lang, "btn.adm_grant", days=d),
                callback_data=f"adm:grant:{user_id}:{d}",
            )
            for d in GRANT_DAYS
        ]
    )
    if is_premium:
        kb.row(
            InlineKeyboardButton(
                text=t(lang, "btn.adm_revoke"), callback_data=f"adm:revoke:{user_id}"
            )
        )
    kb.row(
        InlineKeyboardButton(
            text=t(lang, "btn.adm_refresh"), callback_data=f"adm:card:{user_id}"
        ),
        InlineKeyboardButton(text=t(lang, "btn.adm_panel"), callback_data="adm:menu"),
    )
    return kb.as_markup()
