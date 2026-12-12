"""Entrypoint.

Polling by default — it needs no domain, no TLS, no reverse proxy, and it is
the right choice until you outgrow one process. Switching to webhooks later
touches only this file.

Everything long-running (price workers, the sender) is started after the DB is
ready and stopped explicitly on shutdown, so a Ctrl-C doesn't leave a half
written SQLite file behind.
"""
from __future__ import annotations

import asyncio
import logging
import sys

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.exceptions import TelegramAPIError
from aiogram.types import BotCommand, BotCommandScopeChat

from config import Config, load_config
from db.fsm import SQLiteStorage
from db.repo import Repo
from handlers import admin, digest, fallback, premium, referral, start, trackers
from locales import missing_keys, t
from middlewares import (
    SubscriptionMiddleware,
    ThrottlingMiddleware,
    UserMiddleware,
)
from providers.base import ProviderRegistry
from providers.crypto import CryptoProvider
from providers.currency import SOURCES as CURRENCY_SOURCES, CurrencyProvider
from providers.epic import EpicProvider
from providers.gifts import GiftsProvider
from providers.gog import GogProvider
from providers.moex import MoexProvider
from providers.skinport import SkinportProvider
from providers.stocks import StocksProvider
from providers.marketplace import MarketplaceProvider
from providers.steam import SteamProvider
from services.alert_matcher import AlertMatcher
from services.banner import BannerCache
from services.price_worker import PriceWorker
from services.broadcast import Broadcaster
from services.digest import DigestService
from services.sender import Sender
from services.subscription import SubscriptionGate

logger = logging.getLogger(__name__)

MAINTENANCE_INTERVAL = 3600


def setup_logging(level: str) -> None:
    logging.basicConfig(
        level=getattr(logging, level.upper(), logging.INFO),
        format="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
        stream=sys.stdout,
    )
    logging.getLogger("aiogram.event").setLevel(logging.WARNING)
    logging.getLogger("aiohttp.access").setLevel(logging.WARNING)


def build_registry(config: Config) -> ProviderRegistry:
    registry = ProviderRegistry()
    registry.register(CryptoProvider(timeout=config.http_timeout))

    if config.gifts_enabled:
        try:
            registry.register(
                GiftsProvider(config.gifts_api_base, timeout=config.http_timeout)
            )
        except Exception:
            logger.exception("Gifts provider failed to initialise — running crypto-only")
    else:
        logger.warning(
            "GIFTS_API_BASE not set — gifts vertical disabled. "
            "See providers/gifts.py before enabling it."
        )

    if config.wb_enabled:
        try:
            registry.register(
                MarketplaceProvider(config.wb_api_base, timeout=config.http_timeout)
            )
            logger.warning(
                "Wildberries vertical enabled. Its endpoint is undocumented and "
                "WILL break eventually — see providers/marketplace.py."
            )
        except Exception:
            logger.exception("Marketplace provider failed to initialise")

    if config.steam_enabled:
        try:
            registry.register(
                SteamProvider(
                    cc=config.steam_cc,
                    lang=config.steam_lang,
                    timeout=config.http_timeout,
                )
            )
            logger.info(
                "Steam vertical enabled for region cc=%s — all users see this "
                "region's prices.",
                config.steam_cc,
            )
        except Exception:
            logger.exception("Steam provider failed to initialise")

    if config.gog_enabled:
        try:
            registry.register(
                GogProvider(
                    cc=config.gog_cc,
                    currency=config.gog_currency,
                    locale=config.gog_locale,
                    timeout=config.http_timeout,
                )
            )
            logger.info(
                "GOG vertical enabled for cc=%s in %s — every threshold stored "
                "by this vertical is denominated in %s, so changing either value "
                "later re-prices trackers that already exist.",
                config.gog_cc.upper(),
                config.gog_currency.upper(),
                config.gog_currency.upper(),
            )
        except Exception:
            logger.exception("GOG provider failed to initialise")

    if config.epic_enabled:
        try:
            registry.register(
                EpicProvider(
                    cc=config.epic_cc,
                    currency=config.epic_currency,
                    locale=config.epic_locale,
                    timeout=config.http_timeout,
                )
            )
            logger.warning(
                "Epic vertical enabled for cc=%s in %s. Its endpoint is "
                "undocumented and sits behind Cloudflare, which currently lets "
                "the bot through on its User-Agent alone — expect it to break "
                "without notice. See providers/epic.py.",
                config.epic_cc.upper(),
                config.epic_currency.upper(),
            )
        except Exception:
            logger.exception("Epic provider failed to initialise")

    if config.stocks_enabled:
        try:
            registry.register(
                StocksProvider(
                    currency=config.stocks_currency, timeout=config.http_timeout
                )
            )
            logger.warning(
                "Stocks vertical enabled, quoted in %s. Yahoo Finance is an "
                "undocumented endpoint reached with a browser User-Agent and a "
                "crumb; listings priced in another currency are skipped, not "
                "converted. See providers/stocks.py.",
                config.stocks_currency.upper(),
            )
        except Exception:
            logger.exception("Stocks provider failed to initialise")

    if config.moex_enabled:
        try:
            registry.register(
                MoexProvider(board=config.moex_board, timeout=config.http_timeout)
            )
            logger.info(
                "MOEX vertical enabled on board %s, quoted in roubles. ISS is "
                "documented and needs no key: unlike Yahoo and Epic, a failure "
                "here is worth investigating rather than switching off.",
                config.moex_board,
            )
        except Exception:
            logger.exception("MOEX provider failed to initialise")

    if config.skinport_enabled:
        try:
            registry.register(
                SkinportProvider(
                    currency=config.skinport_currency, timeout=config.http_timeout
                )
            )
            logger.info(
                "Skinport vertical enabled, quoted in %s. These are SKINPORT "
                "prices, not Steam market prices — the vertical is named after "
                "the marketplace so the two are never confused.",
                config.skinport_currency,
            )
        except Exception:
            logger.exception("Skinport provider failed to initialise")

    for source in config.currency_sources:
        if source not in CURRENCY_SOURCES:
            logger.error(
                "CURRENCY_SOURCES lists %r, which is not a known bank (%s) — skipped",
                source, ", ".join(sorted(CURRENCY_SOURCES)),
            )
            continue
        try:
            registry.register(CurrencyProvider(source, timeout=config.http_timeout))
            logger.info(
                "Currency vertical enabled: %s, quoted in %s. These are DAILY "
                "fixings — the number moves once a day, so the premium "
                "evaluation interval buys nothing here and the tracker cap is "
                "what Premium actually gives.",
                source.upper(),
                CURRENCY_SOURCES[source].base,
            )
        except Exception:
            logger.exception("Currency provider %s failed to initialise", source)

    return registry


async def _subscribed_referees(bot: Bot, repo: Repo, gate: SubscriptionGate) -> list[int]:
    """Invitees who have now joined the channel.

    Subscription is the qualification bar: a real action, checkable at any
    moment rather than inferred from a tracker left to rot. The check is a
    Telegram call, which is why it lives here and not in the repo.

    The gate caches positives for ten minutes, so re-checking the same pending
    invitee every hour costs almost nothing.
    """
    if not gate.enabled:
        # No channel configured means no bar at all, and a referral programme
        # with no bar is one a farm walks straight through. Say so out loud
        # rather than silently paying everyone.
        logger.warning(
            "CHANNEL_ID is not set — referrals cannot be qualified and will "
            "stay pending. Set a channel or the programme does nothing."
        )
        return []

    confirmed: list[int] = []
    try:
        pending = await repo.pending_referrals_to_check()
    except Exception:
        logger.exception("Could not list pending referrals")
        return confirmed

    for _referrer_id, referee_id in pending:
        try:
            if await gate.is_subscribed(bot, referee_id):
                confirmed.append(referee_id)
        except Exception as e:
            # One unreachable account must not stall the sweep.
            logger.debug("Subscription check failed for %s: %s", referee_id, e)
    return confirmed


async def maintenance_loop(
    repo: Repo,
    config: Config,
    sender: Sender,
    bot: Bot,
    gate: SubscriptionGate,
    digest_service=None,
    storage=None,
) -> None:
    """Housekeeping that must not block anything.

    Order matters: expire premium first, then enforce limits against the
    now-downgraded users. Both are guarded against runaway bulk mutations in
    the repo, because a clock or format bug here would otherwise pause every
    tracker in the database at once.

    Work happens BEFORE the sleep. Sleeping first means a process that does not
    survive an hour never runs any of this — and on a phone, one that does is
    the exception. Premium would outlive its expiry, referrals would never pay
    out, and the digest would never go.
    """
    # Long enough to let startup settle, short enough that a bot restarted every
    # few minutes still gets its housekeeping done.
    await asyncio.sleep(30)
    while True:
        try:
            await repo.expire_premium(guard=config.limits.bulk_mutation_guard)

            lapsed = await repo.enforce_tracker_limits(
                free_limit=config.limits.free_trackers,
                max_bonus=config.limits.max_bonus_slots,
                guard=config.limits.bulk_mutation_guard,
            )
            for user_id, lang, limit in lapsed:
                # Telling the user is not optional: their alerts just stopped,
                # and silence would read as the bot being broken.
                await sender.enqueue(user_id, t(lang, "premium.expired", limit=limit))

            # Referrals settle here, not at /start: the invitee has to have
            # joined the channel first.
            for progress in await repo.confirm_referrals(
                await _subscribed_referees(bot, repo, gate)
            ):
                await sender.enqueue(
                    progress.user_id,
                    t(
                        progress.lang, "referral.confirmed",
                        added=progress.added, balance=progress.balance,
                    ),
                )
            # A price source that went blind is invisible otherwise: trackers on
            # it simply never fire, which looks identical to "the price never
            # moved". Rate-limited per asset inside the repo.
            for user_id, lang, title in await repo.stale_asset_watchers(
                min_streak=config.limits.stale_fail_streak,
                cooldown_hours=config.limits.stale_notice_cooldown_hours,
                guard=config.limits.bulk_mutation_guard,
            ):
                await sender.enqueue(user_id, t(lang, "alert.stale", title=title))

            if digest_service is not None:
                await digest_service.maybe_run()

            await repo.prune_snapshots(config.snapshot_retention_days)
            await repo.prune_digest_history()
            if storage is not None:
                await storage.cleanup()
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Maintenance cycle failed")
        await asyncio.sleep(MAINTENANCE_INTERVAL)


async def set_commands(bot: Bot, admin_ids: set[int]) -> None:
    """Public commands for everyone, admin ones only in the admins' own chats.

    Scope matters: set_my_commands with no scope is the list every user sees in
    the menu button, so putting /admin there would advertise a panel they
    cannot open. The filter would still refuse them — this just avoids
    promising something and then saying no.
    """
    public = [
        BotCommand(command="start", description="Menu / Меню"),
        BotCommand(command="trackers", description="My trackers / Мои трекеры"),
        BotCommand(command="invite", description="Invite a friend / Пригласить"),
        BotCommand(command="help", description="Help / Помощь"),
        BotCommand(command="cancel", description="Cancel / Отмена"),
    ]
    await bot.set_my_commands(public)

    admin_only = public + [
        BotCommand(command="admin", description="Admin panel"),
        BotCommand(command="stats", description="Stats"),
        BotCommand(command="broadcast", description="Broadcast"),
    ]
    for admin_id in admin_ids:
        try:
            await bot.set_my_commands(
                admin_only, scope=BotCommandScopeChat(chat_id=admin_id)
            )
        except TelegramAPIError as e:
            # An admin who has never opened the bot has no chat to scope to.
            logger.warning("Could not set admin commands for %s: %s", admin_id, e)


async def main() -> None:
    config = load_config()
    setup_logging(config.log_level)

    gaps = missing_keys()
    if gaps:
        logger.warning("Untranslated i18n keys: %s", gaps)

    repo = Repo(config.db_path)
    await repo.connect()

    registry = build_registry(config)

    bot = Bot(
        token=config.bot_token,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )
    # FSM in SQLite, not memory: this runs on a phone, where the process dies
    # often enough that losing every in-flight wizard is a routine event.
    storage = SQLiteStorage(repo.conn)
    dp = Dispatcher(storage=storage)

    gate = SubscriptionGate(config.channel_id, config.channel_invite_url)

    # Order matters: throttling first so a flood never reaches the DB.
    dp.update.middleware(ThrottlingMiddleware())
    dp.update.middleware(UserMiddleware(repo))
    # After UserMiddleware: the gate needs `lang` to render in the right language.
    dp.update.middleware(SubscriptionMiddleware(gate, config.admin_ids))

    dp["repo"] = repo
    dp["config"] = config
    dp["registry"] = registry
    dp["gate"] = gate
    dp["banner"] = BannerCache(config.banner_path)

    sender = Sender(bot, repo)
    broadcaster = Broadcaster(bot, repo)

    # Whoever has a whole-store feed, not whoever is called "steam". Steam
    # supplies discounts and Epic supplies giveaways; each goes out as its own
    # message with its own headline, and a vertical that is switched off simply
    # is not in this list.
    digest_providers = [p for p in registry.all() if p.supports_digest]
    digest_service = (
        DigestService(repo, digest_providers, sender, hour_utc=config.digest_hour_utc)
        if digest_providers
        else None
    )
    dp["broadcaster"] = broadcaster
    # The admin health screen reads the live queue depth, and granting Premium
    # by hand notifies the recipient through the same throttled queue as alerts.
    dp["sender"] = sender
    matcher = AlertMatcher(repo, registry, sender, config.limits)

    # Every registered slug must appear here. A provider missing from this map
    # falls back to the gifts cadence via .get() and silently polls on the wrong
    # interval instead of failing loudly, so adding a vertical means adding a
    # line here too.
    intervals = {
        "crypto": config.crypto_fetch_interval,
        "gifts": config.gifts_fetch_interval,
        "wb": config.wb_fetch_interval,
        "steam": config.steam_fetch_interval,
        "gog": config.gog_fetch_interval,
        "epic": config.epic_fetch_interval,
        "stocks": config.stocks_fetch_interval,
        "moex": config.moex_fetch_interval,
        "skinport": config.skinport_fetch_interval,
        # Both banks share one cadence: they publish on the same kind of
        # schedule and neither rewards polling harder.
        **{slug: config.currency_fetch_interval for slug in CURRENCY_SOURCES},
    }
    # Hand each provider its real cadence, so anything user-facing can say how
    # often a tracker is really checked instead of quoting the plan.
    for provider in registry.all():
        provider.fetch_interval = intervals.get(
            provider.slug, config.gifts_fetch_interval
        )

    unmapped = [slug for slug in registry.slugs if slug not in intervals]
    if unmapped:
        logger.error(
            "No fetch interval configured for %s — falling back to %ss. Add them "
            "to the interval map in main.py.",
            ", ".join(unmapped), config.gifts_fetch_interval,
        )

    workers = [
        PriceWorker(
            repo=repo,
            provider=provider,
            interval=intervals.get(provider.slug, config.gifts_fetch_interval),
            on_prices_updated=matcher.evaluate,
        )
        for provider in registry.all()
    ]

    dp.include_router(admin.setup_admin(config))
    dp.include_router(start.router)
    dp.include_router(trackers.router)
    dp.include_router(premium.router)
    dp.include_router(referral.router)
    dp.include_router(digest.router)
    # LAST, always. It answers whatever every router above declined, so anything
    # registered after it would never be reached.
    dp.include_router(fallback.router)

    sender.start()
    for worker in workers:
        worker.start()
    maintenance = asyncio.create_task(
        maintenance_loop(repo, config, sender, bot, gate, digest_service, storage),
        name="maintenance",
    )

    await set_commands(bot, config.admin_ids)
    me = await bot.me()
    logger.info("Bot @%s is up with providers: %s", me.username, registry.slugs)

    try:
        await bot.delete_webhook(drop_pending_updates=True)
        await dp.start_polling(bot, allowed_updates=dp.resolve_used_update_types())
    finally:
        logger.info("Shutting down...")
        maintenance.cancel()
        for worker in workers:
            await worker.stop()
        await broadcaster.stop()
        await sender.stop()
        await registry.close_all()
        await repo.close()
        await bot.session.close()
        logger.info("Shutdown complete")


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except (KeyboardInterrupt, SystemExit):
        logger.info("Interrupted")
