"""Application configuration. All tunables live here, nothing hardcoded in handlers."""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

BASE_DIR = Path(__file__).parent


def _env(key: str, default: str | None = None, required: bool = False) -> str:
    value = os.getenv(key, default)
    if required and not value:
        raise RuntimeError(f"Missing required env var: {key}")
    return value or ""


def _env_int(key: str, default: int) -> int:
    raw = os.getenv(key)
    if raw is None or raw.strip() == "":
        return default
    try:
        return int(raw)
    except ValueError:
        raise RuntimeError(f"Env var {key} must be an integer, got {raw!r}")


def _env_list(key: str) -> tuple[str, ...]:
    """Comma-separated lower-case tokens, empty entries dropped."""
    raw = os.getenv(key, "")
    return tuple(
        chunk.strip().lower()
        for chunk in raw.replace(";", ",").split(",")
        if chunk.strip()
    )


def _env_ids(key: str) -> set[int]:
    raw = os.getenv(key, "")
    out: set[int] = set()
    for chunk in raw.replace(";", ",").split(","):
        chunk = chunk.strip()
        if chunk:
            out.add(int(chunk))
    return out


@dataclass(frozen=True)
class Limits:
    """Plan limits. Premium is capped too — an actually unbounded plan lets one
    user blow up the provider rate budget for everybody."""

    free_trackers: int = 3
    premium_trackers: int = 100

    # How often a tracker is *evaluated*. Prices are fetched on one shared
    # cadence; plans differ in how fast the user is told.
    free_eval_interval: int = 900      # 15 min
    premium_eval_interval: int = 60    # 1 min

    # Referrals are a CURRENCY, not an automatic reward. A confirmed friend
    # adds one to the user's balance, and the user chooses when to spend it.
    #
    # Spending beats auto-granting for a reason worth keeping: a day of Premium
    # that lands on its own while someone is not using the bot is a day they
    # never notice. Held as a balance, it is theirs until they want it.
    #
    # (friends it costs, days it buys). The rate improves with the tier, so
    # saving up is rewarded rather than punished:
    #   7 friends  -> 7.0 per day
    #   14 friends -> 4.7 per day
    #   25 friends -> 2.5 per day
    #   50 friends -> 2.0 per day
    referral_prices: tuple[tuple[int, int], ...] = (
        (7, 1),
        (14, 3),
        (25, 10),
        (50, 25),
    )

    # Bonus slots are no longer granted by referrals, but the column and this
    # cap remain so any hand-granted slots still count toward a user's limit.
    max_bonus_slots: int = 20

    # The bar is subscription to the channel, checked in the maintenance loop.
    # It is a real action the invitee has to take, and unlike a tracker left to
    # rot it can be verified at any moment rather than inferred. It is also the
    # only bar: everyone who subscribes counts, immediately.

    # Hysteresis: a tracker re-arms only once price moves back past the
    # threshold by this fraction. Without it, a price hovering on the
    # threshold spams the user.
    rearm_hysteresis: float = 0.01     # 1%

    # Refuse to auto-deactivate more than this many trackers in one sweep.
    bulk_mutation_guard: int = 500

    # Consecutive failed fetches before an asset counts as blind and its
    # watchers are told. Three cycles, so one network blip stays quiet.
    stale_fail_streak: int = 3
    # And how long before the same asset may be announced again, so "still
    # broken" does not arrive every hour until people mute the bot.
    stale_notice_cooldown_hours: int = 24


@dataclass(frozen=True)
class Pricing:
    """Telegram Stars. Remember: 1000 Stars minimum withdrawal and a 21-day
    hold before payout — plan cash flow accordingly."""

    premium_stars_month: int = 199
    subscription_period: int = 2592000  # 30 days, the only value Telegram accepts


@dataclass(frozen=True)
class Config:
    bot_token: str
    admin_ids: set[int]
    db_path: str
    limits: Limits
    pricing: Pricing

    # Shared price fetch cadence (seconds) per provider.
    crypto_fetch_interval: int
    gifts_fetch_interval: int

    # Gift-floor source. Left blank on purpose — see providers/gifts.py.
    gifts_api_base: str
    gifts_enabled: bool

    wb_enabled: bool
    wb_api_base: str
    wb_fetch_interval: int

    steam_enabled: bool
    steam_cc: str
    steam_lang: str
    steam_fetch_interval: int
    digest_hour_utc: int

    gog_enabled: bool
    gog_cc: str
    gog_currency: str
    gog_locale: str
    gog_fetch_interval: int

    epic_enabled: bool
    epic_cc: str
    epic_currency: str
    epic_locale: str
    epic_fetch_interval: int

    #: Which central banks to register, e.g. ("cbr", "nbk"). Empty = vertical off.
    currency_sources: tuple[str, ...]
    currency_fetch_interval: int

    stocks_enabled: bool
    stocks_currency: str
    stocks_fetch_interval: int

    moex_enabled: bool
    moex_board: str
    moex_fetch_interval: int

    skinport_enabled: bool
    skinport_currency: str
    skinport_fetch_interval: int

    banner_path: str

    channel_id: str
    channel_invite_url: str

    http_timeout: int
    snapshot_retention_days: int
    log_level: str


def load_config() -> Config:
    # GOG follows Steam's region unless told otherwise: both are game stores,
    # and one bot showing US prices in one vertical and PL prices in the other
    # is a difference nobody would guess from the interface.
    steam_cc = _env("STEAM_CC", "us")

    return Config(
        bot_token=_env("BOT_TOKEN", required=True),
        admin_ids=_env_ids("ADMIN_IDS"),
        db_path=_env("DB_PATH", str(BASE_DIR / "tracker.db")),
        limits=Limits(),
        pricing=Pricing(
            premium_stars_month=_env_int("PREMIUM_STARS_MONTH", 199),
        ),
        crypto_fetch_interval=_env_int("CRYPTO_FETCH_INTERVAL", 60),
        gifts_fetch_interval=_env_int("GIFTS_FETCH_INTERVAL", 300),
        gifts_api_base=_env("GIFTS_API_BASE", ""),
        gifts_enabled=bool(_env("GIFTS_API_BASE", "")),
        wb_enabled=_env("WB_ENABLED", "").lower() in ("1", "true", "yes"),
        wb_api_base=_env("WB_API_BASE", ""),
        wb_fetch_interval=_env_int("WB_FETCH_INTERVAL", 300),
        steam_enabled=_env("STEAM_ENABLED", "").lower() in ("1", "true", "yes"),
        steam_cc=steam_cc,
        steam_lang=_env("STEAM_LANG", "english"),
        steam_fetch_interval=_env_int("STEAM_FETCH_INTERVAL", 600),
        digest_hour_utc=_env_int("DIGEST_HOUR_UTC", 9),
        gog_enabled=_env("GOG_ENABLED", "").lower() in ("1", "true", "yes"),
        # `or steam_cc`, not a default argument: a key that is PRESENT and empty
        # — which is how .env.example documents "inherit" — makes os.getenv
        # return "" rather than the default, so the fallback never fires and the
        # vertical quietly prices in US while STEAM_CC says otherwise.
        gog_cc=_env("GOG_CC", "").strip() or steam_cc,
        # Not derived from the country: GOG offers several currencies per
        # region and picking one for the user is the whole point — see
        # providers/gog.py::_select_price. The pair must be one GOG supports,
        # or the prices endpoint refuses it; deploy/gog_probe.sh checks.
        gog_currency=_env("GOG_CURRENCY", "").strip() or "USD",
        gog_locale=_env("GOG_LOCALE", "").strip() or "en-US",
        gog_fetch_interval=_env_int("GOG_FETCH_INTERVAL", 600),
        epic_enabled=_env("EPIC_ENABLED", "").lower() in ("1", "true", "yes"),
        epic_cc=_env("EPIC_CC", "").strip() or steam_cc,
        # Epic answers one currency per country, so this must be that country's
        # currency — a mismatch is not a conversion, it is a skipped price.
        epic_currency=_env("EPIC_CURRENCY", "").strip() or "USD",
        epic_locale=_env("EPIC_LOCALE", "").strip() or "en-US",
        # Five offers per request is Epic's cap, so this interval is what keeps
        # a hundred watched games from meaning twenty requests a minute.
        epic_fetch_interval=_env_int("EPIC_FETCH_INTERVAL", 900),
        currency_sources=_env_list("CURRENCY_SOURCES"),
        # Hourly on purpose. These are daily fixings — a shorter interval polls
        # a number that changed at breakfast, and the banks publish when they
        # publish. See providers/currency.py.
        currency_fetch_interval=_env_int("CURRENCY_FETCH_INTERVAL", 3600),
        stocks_enabled=_env("STOCKS_ENABLED", "").lower() in ("1", "true", "yes"),
        # One currency for the whole vertical: Yahoo prices each listing on its
        # own exchange, and a threshold column with no currency cannot hold two.
        stocks_currency=_env("STOCKS_CURRENCY", "").strip() or "USD",
        # Five minutes: quotes move all day, but this is an undocumented
        # endpoint that answers 429 first and asks questions later.
        stocks_fetch_interval=_env_int("STOCKS_FETCH_INTERVAL", 300),
        moex_enabled=_env("MOEX_ENABLED", "").lower() in ("1", "true", "yes"),
        # TQBR is the main rouble board for shares. Everything on it is quoted
        # in SUR, which is what makes a currency-less threshold column safe here
        # — the provider still verifies it per row rather than trusting this.
        moex_board=_env("MOEX_BOARD", "").strip().upper() or "TQBR",
        # One request covers the whole board, so the cost of polling does not
        # grow with the number of tracked shares. Five minutes matches stocks.
        moex_fetch_interval=_env_int("MOEX_FETCH_INTERVAL", 300),
        skinport_enabled=_env("SKINPORT_ENABLED", "").lower() in ("1", "true", "yes"),
        # The catalogue is priced in one currency per request and thresholds
        # have no currency column, so this value re-denominates every Skinport
        # tracker that already exists if it is changed later.
        skinport_currency=_env("SKINPORT_CURRENCY", "").strip().upper() or "USD",
        # Hourly, and not because of the 8-per-5-minutes rate limit — one
        # snapshot is ~1 MB compressed, which is the largest fetch in the
        # project by two orders of magnitude. See providers/skinport.py.
        skinport_fetch_interval=_env_int("SKINPORT_FETCH_INTERVAL", 3600),
        banner_path=_env("BANNER_PATH", str(BASE_DIR / "assets" / "banner.png")),
        channel_id=_env("CHANNEL_ID", ""),
        channel_invite_url=_env("CHANNEL_INVITE_URL", ""),
        http_timeout=_env_int("HTTP_TIMEOUT", 15),
        snapshot_retention_days=_env_int("SNAPSHOT_RETENTION_DAYS", 30),
        log_level=_env("LOG_LEVEL", "INFO"),
    )
