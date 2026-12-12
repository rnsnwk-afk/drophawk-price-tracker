"""Shared formatting + limit helpers used by handlers and the matcher."""
from __future__ import annotations

from datetime import datetime

from config import Limits
from db.repo import Tracker, User
from locales import t
from providers.base import PriceProvider


def tracker_limit(user: User, limits: Limits) -> int:
    return user.tracker_limit(
        limits.free_trackers, limits.premium_trackers, limits.max_bonus_slots
    )


def eval_interval_label(
    user: User, lang: str, limits: Limits, provider: PriceProvider | None = None
) -> str:
    """How often this tracker is really checked, in the accusative "раз в ..."
    wants.

    The plan interval alone is not the answer, and saying it is was a lie on
    every slow vertical: a Premium tracker on a daily fixing was told it is
    checked every minute, while the fixing is fetched hourly and changes at
    breakfast. Nothing can be noticed sooner than it is fetched, so the honest
    number is whichever of the two is slower.

    What Premium buys on those verticals is the tracker cap, and the prompts
    say so instead of implying a speed the matcher cannot deliver.
    """
    plan = limits.premium_eval_interval if user.is_premium else limits.free_eval_interval
    seconds = max(plan, provider.fetch_interval if provider else 0)
    return interval_label(seconds, lang)


def interval_label(seconds: int, lang: str) -> str:
    """"минуту" / "15 минут" / "час" / "2 часа". Written out for the same reason
    as plural_days: "1 минут" is how a product announces it was assembled from
    format strings."""
    minutes = max(1, round(seconds / 60))
    if minutes < 60:
        if minutes == 1:
            return "минуту" if lang == "ru" else "minute"
        if lang == "ru":
            return f"{minutes} {_plural_ru(minutes, 'минуту', 'минуты', 'минут')}"
        return f"{minutes} minutes"

    hours = max(1, round(minutes / 60))
    if hours == 1:
        return "час" if lang == "ru" else "hour"
    if lang == "ru":
        return f"{hours} {_plural_ru(hours, 'час', 'часа', 'часов')}"
    return f"{hours} hours"


def _plural_ru(n: int, one: str, few: str, many: str) -> str:
    tail_100, tail_10 = n % 100, n % 10
    if 11 <= tail_100 <= 14:
        return many
    if tail_10 == 1:
        return one
    if 2 <= tail_10 <= 4:
        return few
    return many


def condition_text(lang: str, tracker: Tracker, provider: PriceProvider) -> str:
    if tracker.direction == "pct_drop":
        base = tracker.base_price or 0
        return t(
            lang,
            "cond.pct_drop",
            threshold=f"{tracker.threshold:g}",
            base=provider.format_price(base),
        )
    return t(
        lang,
        f"cond.{tracker.direction}",
        threshold=provider.format_price(tracker.threshold),
    )


def plural_days(lang: str, n: int) -> str:
    """"3 дня" / "10 дней" / "1 day". Written out because "+1 days" is the kind
    of seam that makes a product feel machine-translated."""
    if lang == "ru":
        # Standard Russian rule: 11-14 always take the plural genitive.
        tail_100, tail_10 = n % 100, n % 10
        if 11 <= tail_100 <= 14:
            word = "дней"
        elif tail_10 == 1:
            word = "день"
        elif 2 <= tail_10 <= 4:
            word = "дня"
        else:
            word = "дней"
        return f"{n} {word}"
    return f"{n} day" if n == 1 else f"{n} days"


def quick_threshold(
    direction: str, price: float, step: float, precision: int
) -> float:
    """The price a percentage means, for this direction.

    Used by the keyboard that labels a preset button, by the handler that
    stores it, and by a typed percentage — one place, so a button cannot
    promise 69.78 and save 69.7775, and typing "-5%" cannot land somewhere
    different from tapping "−5%".

    The sign is taken from the direction, not from the number: someone who
    already chose "price drops below" and then types "-7%" means the same
    thing as "7%", and refusing one of those is pedantry.
    """
    step = abs(step)
    if direction == "pct_drop":
        return float(step)
    factor = (1 + step / 100) if direction == "above" else (1 - step / 100)
    target = price * factor
    # Rounded by magnitude, not by the provider's display precision. Crypto asks
    # for four decimals so a sub-cent coin stays legible, but a $73 coin does not
    # need them: "69.78" is a threshold someone would actually choose, "69.7775"
    # is arithmetic leaking onto a button. Below a dollar the decimals are the
    # whole number, so they stay.
    if target >= 1:
        digits = 2
    elif target >= 0.01:
        digits = 4
    else:
        digits = max(precision, 6)
    return round(target, digits)


def change_text(lang: str, change: float | None) -> str:
    """Daily movement, or nothing when there is no history to compare against.

    Under a tenth of a percent is rendered as flat rather than as a jittery
    "+0.03%", which reads as noise and makes the whole row look unreliable.
    """
    if change is None:
        return ""
    if abs(change) < 0.1:
        return t(lang, "list.flat")
    arrow = "▲" if change > 0 else "▼"
    return t(lang, "list.change", arrow=arrow, change=f"{abs(change):.1f}")


def firing_distance(tracker: Tracker, price: float | None) -> float:
    """How far the price is from firing, as a fraction. Sort key.

    Returns infinity when it cannot be known, so unknowns sink instead of
    floating to the top of a list sorted by urgency.
    """
    if price is None or price <= 0:
        return float("inf")
    if tracker.direction == "pct_drop":
        base = tracker.base_price or 0
        if base <= 0:
            return float("inf")
        target = base * (1 - tracker.threshold / 100)
    else:
        target = tracker.threshold
    if target <= 0:
        return float("inf")
    gap = (target - price) if tracker.direction == "above" else (price - target)
    return max(gap / price, 0.0)


def distance_text(lang: str, tracker: Tracker, price: float | None) -> str:
    """How far the price still has to travel, as a percentage.

    A list that only shows "≤ 70$ · now 73.45$" makes the reader do the
    subtraction on every row. This is the number they were computing.
    """
    if price is None or price <= 0:
        return ""

    if tracker.direction == "pct_drop":
        base = tracker.base_price or 0
        if base <= 0:
            return ""
        target = base * (1 - tracker.threshold / 100)
    else:
        target = tracker.threshold

    if target <= 0:
        return ""

    gap = (target - price) / price * 100 if tracker.direction == "above" else (
        (price - target) / price * 100
    )
    if gap <= 0:
        # Condition already satisfied — it either just fired or is waiting to.
        return ""
    return t(lang, "list.distance", gap=f"{gap:.1f}")


def parse_threshold_input(raw: str) -> tuple[float, bool] | None:
    """Read a threshold as either a price or a percentage.

    Returns (value, is_percent), or None if it is not a number at all.

    The rule is the "%" sign and nothing else. A bare "7" against a $73 coin
    could mean $7 or 7%, and guessing would eventually set someone's threshold
    ten times off — so a bare number stays a price, exactly as before, and a
    percentage has to say so. "%", "-7%", "+7 %" all work.
    """
    text = raw.strip()
    is_percent = "%" in text
    value = parse_number(text.replace("%", ""))
    if value is None:
        return None
    return value, is_percent


def parse_number(raw: str) -> float | None:
    """Accepts both decimal separators and thin spaces, rejects everything else.
    User input is the only untrusted data path into the price logic."""
    cleaned = (
        raw.strip()
        .replace(",", ".")
        .replace(" ", "")
        .replace("\u00a0", "")
        .replace("\u202f", "")
        .lstrip("$")
    )
    if not cleaned or cleaned.count(".") > 1:
        return None
    try:
        value = float(cleaned)
    except ValueError:
        return None
    if value != value or value in (float("inf"), float("-inf")):
        return None
    return value


# ---------------------------------------------------------------- price history

SPARK = "▁▂▃▄▅▆▇█"


def sparkline(values: list[float], width: int = 24) -> str:
    """A chart in one line of text. No matplotlib, no image upload, no extra
    dependency — and it renders identically on every client."""
    if len(values) < 2:
        return ""

    # Downsample to `width` buckets so a month of minute-level snapshots still
    # fits on one line of a phone screen.
    if len(values) > width:
        step = len(values) / width
        values = [values[int(i * step)] for i in range(width)]

    lo, hi = min(values), max(values)
    if hi == lo:
        return SPARK[0] * len(values)

    span = hi - lo
    return "".join(SPARK[min(int((v - lo) / span * (len(SPARK) - 1)), len(SPARK) - 1)]
                   for v in values)


def history_text(
    lang: str,
    title: str,
    provider: PriceProvider,
    points: list[tuple[str, float]],
    hours: int,
) -> str:
    from locales import t

    if len(points) < 2:
        return t(lang, "history.not_enough", title=title)

    values = [p for _, p in points]
    first, last = values[0], values[-1]
    change = ((last - first) / first * 100) if first else 0.0
    arrow = "▲" if change > 0 else ("▼" if change < 0 else "•")

    return t(
        lang,
        "history.body",
        title=title,
        chart=sparkline(values),
        low=provider.format_price(min(values)),
        high=provider.format_price(max(values)),
        now=provider.format_price(last),
        arrow=arrow,
        change=f"{abs(change):.2f}",
        hours=hours,
        points=len(points),
    )
