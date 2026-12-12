"""Data access layer.

Two rules enforced here, both learned the hard way:

1. Never read-then-write shared state. Anything that has a side effect
   (firing an alert, granting a referral bonus) goes through a conditional
   UPDATE ... WHERE <precondition> and acts only if a row actually changed.
2. Never bulk-mutate without counting first.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterable, Sequence

import aiosqlite


logger = logging.getLogger(__name__)

SCHEMA_PATH = Path(__file__).parent / "schema.sql"


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


@dataclass
class User:
    id: int
    lang: str
    is_premium: bool
    premium_until: str | None
    bonus_slots: int
    referred_by: int | None
    is_active: bool
    digest_enabled: bool = False
    digest_min_discount: int = 50
    referral_balance: int = 0

    def tracker_limit(self, free: int, premium: int, max_bonus: int) -> int:
        base = premium if self.is_premium else free
        return base + min(self.bonus_slots, max_bonus)


@dataclass
class ReferralProgress:
    """One referrer's news after a qualification sweep: friends confirmed this
    round, and what their balance stands at now."""

    user_id: int
    lang: str
    added: int
    balance: int


@dataclass
class Tracker:
    id: int
    user_id: int
    provider: str
    asset_id: str
    asset_title: str
    direction: str
    threshold: float
    base_price: float | None
    armed: bool
    is_active: bool
    paused_by_limit: bool
    last_triggered_at: str | None


class Repo:
    def __init__(self, db_path: str) -> None:
        self._path = db_path
        self._conn: aiosqlite.Connection | None = None

    # ---------------------------------------------------------------- lifecycle

    async def connect(self) -> None:
        self._conn = await aiosqlite.connect(self._path)
        self._conn.row_factory = aiosqlite.Row
        await self._conn.execute("PRAGMA journal_mode = WAL")
        await self._conn.execute("PRAGMA foreign_keys = ON")
        await self._conn.execute("PRAGMA busy_timeout = 5000")
        await self._conn.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
        await self._conn.commit()
        await self._migrate()
        logger.info("Database ready at %s", self._path)

    async def _migrate(self) -> None:
        """Additive migrations only. CREATE TABLE IF NOT EXISTS silently does
        nothing on an existing table, so new columns must be ALTERed in."""
        wanted = {
            "trackers": {
                "paused_by_limit": "INTEGER NOT NULL DEFAULT 0",
            },
            "referrals": {
                "qualified_at": "TEXT",
            },
            "users": {
                "referral_balance": "INTEGER NOT NULL DEFAULT 0",
                # First-touch attribution: the ad link that actually brought
                # this person, never overwritten by a later one.
                "campaign": "TEXT",
                "campaign_at": "TEXT",
                "last_seen": "TEXT",
                "digest_enabled": "INTEGER NOT NULL DEFAULT 0",
                "digest_min_discount": "INTEGER NOT NULL DEFAULT 50",
            },
            "assets": {
                "stale_notified_at": "TEXT",
            },
        }
        for table, columns in wanted.items():
            rows = await self._fetchall(f"PRAGMA table_info({table})")
            existing = {r["name"] for r in rows}
            for name, spec in columns.items():
                if name not in existing:
                    await self.conn.execute(
                        f"ALTER TABLE {table} ADD COLUMN {name} {spec}"
                    )
                    logger.info("Migration: added %s.%s", table, name)
        await self.conn.commit()

    async def close(self) -> None:
        if self._conn:
            await self._conn.close()
            self._conn = None

    @property
    def conn(self) -> aiosqlite.Connection:
        if self._conn is None:
            raise RuntimeError("Repo.connect() was never awaited")
        return self._conn

    async def _fetchone(self, sql: str, params: Sequence[Any] = ()) -> aiosqlite.Row | None:
        async with self.conn.execute(sql, params) as cur:
            return await cur.fetchone()

    async def _fetchall(self, sql: str, params: Sequence[Any] = ()) -> list[aiosqlite.Row]:
        async with self.conn.execute(sql, params) as cur:
            return list(await cur.fetchall())

    # -------------------------------------------------------------------- users

    async def get_user(self, user_id: int) -> User | None:
        row = await self._fetchone("SELECT * FROM users WHERE id = ?", (user_id,))
        return self._to_user(row) if row else None

    @staticmethod
    def _to_user(row: aiosqlite.Row) -> User:
        return User(
            id=row["id"],
            lang=row["lang"],
            is_premium=bool(row["is_premium"]),
            premium_until=row["premium_until"],
            bonus_slots=row["bonus_slots"],
            referred_by=row["referred_by"],
            is_active=bool(row["is_active"]),
            digest_enabled=bool(row["digest_enabled"]),
            digest_min_discount=row["digest_min_discount"],
            referral_balance=row["referral_balance"],
        )

    async def ensure_user(self, user_id: int, lang: str) -> tuple[User, bool]:
        """Returns (user, was_created). The bool is what gates referral rewards —
        it is true for exactly one caller, so a double /start cannot double-pay."""
        async with self.conn.execute(
            "INSERT INTO users (id, lang) VALUES (?, ?) "
            "ON CONFLICT(id) DO NOTHING RETURNING id",
            (user_id, lang),
        ) as cur:
            created = await cur.fetchone() is not None
        await self.conn.commit()
        user = await self.get_user(user_id)
        assert user is not None
        return user, created

    async def set_lang(self, user_id: int, lang: str) -> None:
        await self.conn.execute("UPDATE users SET lang = ? WHERE id = ?", (lang, user_id))
        await self.conn.commit()

    async def set_active(self, user_id: int, active: bool) -> None:
        await self.conn.execute(
            "UPDATE users SET is_active = ? WHERE id = ?", (int(active), user_id)
        )
        await self.conn.commit()

    async def grant_premium(self, user_id: int, until: datetime) -> None:
        await self.conn.execute(
            "UPDATE users SET is_premium = 1, premium_until = ? WHERE id = ?",
            (iso(until), user_id),
        )
        await self.conn.commit()

    async def add_premium_days(self, user_id: int, days: int) -> str | None:
        """Extend Premium by `days`, from the later of now and the current end.

        Computed inside the UPDATE rather than read-modify-written: two rewards
        landing in the same cycle must stack, and a read-then-write would let
        the second overwrite the first with a shorter expiry.

        Returns the new expiry, or None if nothing changed.
        """
        if days <= 0:
            return None
        now = iso(utcnow())
        async with self.conn.execute(
            "UPDATE users SET is_premium = 1, premium_until = datetime("
            "  CASE WHEN premium_until IS NOT NULL AND premium_until > ? "
            "       THEN premium_until ELSE ? END, ?) "
            "WHERE id = ? RETURNING premium_until",
            (now, now, f"+{int(days)} days", user_id),
        ) as cur:
            row = await cur.fetchone()
        await self.conn.commit()
        return row["premium_until"] if row else None

    async def expire_premium(self, guard: int = 500) -> int:
        """Downgrade users whose subscription lapsed. Guarded: an unexpectedly
        huge sweep means a clock/format bug, not 900 real expirations."""
        now = iso(utcnow())
        row = await self._fetchone(
            "SELECT COUNT(*) AS n FROM users "
            "WHERE is_premium = 1 AND premium_until IS NOT NULL AND premium_until < ?",
            (now,),
        )
        count = row["n"] if row else 0
        if count == 0:
            return 0
        if count > guard:
            logger.error(
                "Refusing to expire %s premium users at once (guard=%s) — "
                "check clock/format",
                count, guard,
            )
            return 0
        await self.conn.execute(
            "UPDATE users SET is_premium = 0 "
            "WHERE is_premium = 1 AND premium_until IS NOT NULL AND premium_until < ?",
            (now,),
        )
        await self.conn.commit()
        logger.info("Expired premium for %s users", count)
        return count

    # ---------------------------------------------------------------- referrals

    async def register_referral(self, referrer_id: int, referee_id: int) -> bool:
        """Atomic and single-shot. Returns True only for the call that actually
        created the link, so the bonus is paid exactly once."""
        if referrer_id == referee_id:
            return False
        referrer = await self.get_user(referrer_id)
        if referrer is None:
            return False

        async with self.conn.execute(
            "INSERT INTO referrals (referrer_id, referee_id, rewarded) VALUES (?, ?, 0) "
            "ON CONFLICT(referee_id) DO NOTHING RETURNING referee_id",
            (referrer_id, referee_id),
        ) as cur:
            inserted = await cur.fetchone() is not None

        if not inserted:
            await self.conn.commit()
            return False

        # Deliberately no bonus yet. The link is recorded; the reward is paid
        # by qualify_referrals() once the invitee proves they are a real user.
        # Paying on /start is what makes multi-account farming free.
        await self.conn.execute(
            "UPDATE users SET referred_by = ? WHERE id = ?",
            (referrer_id, referee_id),
        )
        await self.conn.commit()
        return True

    async def pending_referrals_to_check(self, limit: int = 100) -> list[tuple[int, int]]:
        """(referrer_id, referee_id) awaiting the channel-subscription check.

        The check itself is a Telegram call, so it happens in the caller: SQL
        lives here and API calls do not, or this file slowly turns into the
        whole bot.
        """
        rows = await self._fetchall(
            """
            SELECT r.referrer_id, r.referee_id
            FROM referrals r
            JOIN users u  ON u.id = r.referrer_id
            JOIN users ru ON ru.id = r.referee_id
            WHERE r.rewarded = 0
              AND u.is_active = 1
              AND ru.is_active = 1
            LIMIT ?
            """,
            (limit,),
        )
        return [(r["referrer_id"], r["referee_id"]) for r in rows]

    async def confirm_referrals(
        self, confirmed: Sequence[int]
    ) -> list[ReferralProgress]:
        """Credit the balance of everyone whose invitees the caller confirmed.

        The bar is subscription to the channel, checked by the caller. It is a
        real action the invitee has to take, and unlike a tracker left to rot it
        can be verified at any moment rather than inferred.

        Nothing is granted here — a confirmed friend becomes one unit of
        balance, and the user decides when to spend it. Returns one entry per
        affected referrer, so several invitees confirmed in one sweep are one
        piece of news rather than several.
        """
        if not confirmed:
            return []

        placeholders = ",".join("?" for _ in confirmed)
        rows = await self._fetchall(
            f"""
            SELECT r.referrer_id, r.referee_id, u.lang AS ref_lang
            FROM referrals r
            JOIN users u ON u.id = r.referrer_id
            WHERE r.rewarded = 0 AND r.referee_id IN ({placeholders})
            """,
            tuple(confirmed),
        )
        if not rows:
            return []

        langs: dict[int, str] = {}
        added: dict[int, int] = {}

        for row in rows:
            referrer_id = row["referrer_id"]
            langs[referrer_id] = row["ref_lang"]

            # Atomic: only the call that flips rewarded 0 -> 1 credits anything,
            # so a redelivered sweep cannot pay for the same friend twice.
            async with self.conn.execute(
                "UPDATE referrals SET rewarded = 1, qualified_at = ? "
                "WHERE referee_id = ? AND rewarded = 0 RETURNING referee_id",
                (iso(utcnow()), row["referee_id"]),
            ) as cur:
                claimed = await cur.fetchone() is not None
            if not claimed:
                continue

            await self.conn.execute(
                "UPDATE users SET referral_balance = referral_balance + 1 WHERE id = ?",
                (referrer_id,),
            )
            added[referrer_id] = added.get(referrer_id, 0) + 1
            logger.info("Referral confirmed: %s <- %s", referrer_id, row["referee_id"])

        await self.conn.commit()

        out: list[ReferralProgress] = []
        for uid in sorted(added):
            user = await self.get_user(uid)
            out.append(
                ReferralProgress(
                    user_id=uid,
                    lang=langs[uid],
                    added=added[uid],
                    balance=user.referral_balance if user else 0,
                )
            )
        return out

    async def spend_referral_credits(
        self, user_id: int, cost: int, days: int
    ) -> str | None:
        """Trade `cost` friends for `days` of Premium. None if too poor.

        The deduction is a conditional UPDATE guarding on the balance, so two
        taps racing each other cannot both succeed and overdraw. Premium is
        only extended after the deduction actually took, never before — the
        opposite order would hand out days for free whenever the second half
        failed.
        """
        if cost <= 0 or days <= 0:
            return None
        async with self.conn.execute(
            "UPDATE users SET referral_balance = referral_balance - ? "
            "WHERE id = ? AND referral_balance >= ? RETURNING referral_balance",
            (cost, user_id, cost),
        ) as cur:
            paid = await cur.fetchone() is not None
        await self.conn.commit()
        if not paid:
            return None

        until = await self.add_premium_days(user_id, days)
        logger.info(
            "User %s spent %s referral credits for %s days (until %s)",
            user_id, cost, days, until,
        )
        return until

    async def pending_referrals(self, user_id: int) -> int:
        row = await self._fetchone(
            "SELECT COUNT(*) AS n FROM referrals WHERE referrer_id = ? AND rewarded = 0",
            (user_id,),
        )
        return row["n"] if row else 0

    async def referral_count(self, user_id: int) -> int:
        row = await self._fetchone(
            "SELECT COUNT(*) AS n FROM referrals "
            "WHERE referrer_id = ? AND rewarded = 1 AND qualified_at IS NOT NULL",
            (user_id,),
        )
        return row["n"] if row else 0

    # ----------------------------------------------------------------- payments

    async def record_payment(
        self,
        user_id: int,
        charge_id: str,
        stars: int,
        is_recurring: bool,
        period_until: datetime | None,
    ) -> bool:
        """False means we've already processed this charge — Telegram can retry
        successful_payment delivery, and premium must not stack silently."""
        async with self.conn.execute(
            "INSERT INTO payments (user_id, telegram_payment_charge_id, stars_amount, "
            "is_recurring, period_until) VALUES (?, ?, ?, ?, ?) "
            "ON CONFLICT(telegram_payment_charge_id) DO NOTHING RETURNING id",
            (
                user_id,
                charge_id,
                stars,
                int(is_recurring),
                iso(period_until) if period_until else None,
            ),
        ) as cur:
            inserted = await cur.fetchone() is not None
        await self.conn.commit()
        return inserted

    # ----------------------------------------------------------------- trackers

    async def count_trackers(self, user_id: int) -> int:
        row = await self._fetchone(
            "SELECT COUNT(*) AS n FROM trackers WHERE user_id = ? AND is_active = 1",
            (user_id,),
        )
        return row["n"] if row else 0

    async def list_trackers(self, user_id: int, include_paused: bool = True) -> list[Tracker]:
        """Paused trackers are included by default. Hiding them would look like
        the bot silently deleted the user's data when their premium lapsed."""
        sql = "SELECT * FROM trackers WHERE user_id = ?"
        if not include_paused:
            sql += " AND is_active = 1"
        sql += " ORDER BY is_active DESC, created_at DESC"
        rows = await self._fetchall(sql, (user_id,))
        return [self._to_tracker(r) for r in rows]

    async def get_tracker(self, tracker_id: int, user_id: int) -> Tracker | None:
        row = await self._fetchone(
            "SELECT * FROM trackers WHERE id = ? AND user_id = ?", (tracker_id, user_id)
        )
        return self._to_tracker(row) if row else None

    @staticmethod
    def _to_tracker(row: aiosqlite.Row) -> Tracker:
        return Tracker(
            id=row["id"],
            user_id=row["user_id"],
            provider=row["provider"],
            asset_id=row["asset_id"],
            asset_title=row["asset_title"],
            direction=row["direction"],
            threshold=row["threshold"],
            base_price=row["base_price"],
            armed=bool(row["armed"]),
            is_active=bool(row["is_active"]),
            paused_by_limit=bool(row["paused_by_limit"]),
            last_triggered_at=row["last_triggered_at"],
        )

    async def add_tracker(
        self,
        user_id: int,
        provider: str,
        asset_id: str,
        asset_title: str,
        direction: str,
        threshold: float,
        base_price: float | None,
    ) -> int:
        await self.upsert_asset(provider, asset_id, asset_title, base_price)
        async with self.conn.execute(
            "INSERT INTO trackers (user_id, provider, asset_id, asset_title, direction, "
            "threshold, base_price) VALUES (?, ?, ?, ?, ?, ?, ?) RETURNING id",
            (user_id, provider, asset_id, asset_title, direction, threshold, base_price),
        ) as cur:
            row = await cur.fetchone()
        await self.conn.commit()
        return row["id"]

    async def set_tracker_active(
        self, tracker_id: int, user_id: int, active: bool
    ) -> bool:
        """Pause or resume a tracker the user owns.

        `paused_by_limit` is forced to 0 either way, which is what keeps this
        apart from a lapse-pause: restore_paused_trackers only revives rows it
        paused itself, so a tracker the user silenced on purpose stays silent
        through a premium renewal instead of surprising them by waking up.

        Resuming re-arms. A tracker paused while disarmed would otherwise come
        back deaf until the price wandered back past its threshold.
        """
        async with self.conn.execute(
            "UPDATE trackers SET is_active = ?, paused_by_limit = 0, "
            "armed = CASE WHEN ? THEN 1 ELSE armed END "
            "WHERE id = ? AND user_id = ? AND is_active = ? RETURNING id",
            (int(active), int(active), tracker_id, user_id, int(not active)),
        ) as cur:
            changed = await cur.fetchone() is not None
        await self.conn.commit()
        return changed

    async def delete_tracker(self, tracker_id: int, user_id: int) -> bool:
        """Scoped by user_id on purpose — a bad id can never touch someone
        else's rows, and can never delete more than one."""
        async with self.conn.execute(
            "DELETE FROM trackers WHERE id = ? AND user_id = ? RETURNING id",
            (tracker_id, user_id),
        ) as cur:
            deleted = await cur.fetchone() is not None
        await self.conn.commit()
        return deleted

    async def delete_all_trackers(self, user_id: int, expected: int) -> int:
        """Bulk delete requires the caller to state how many rows it expects.
        A mismatch means the UI and the DB disagree — abort rather than guess."""
        row = await self._fetchone(
            "SELECT COUNT(*) AS n FROM trackers WHERE user_id = ?", (user_id,)
        )
        actual = row["n"] if row else 0
        if actual != expected:
            logger.warning(
                "Bulk delete aborted for user %s: expected %s rows, found %s",
                user_id, expected, actual,
            )
            return -1
        await self.conn.execute("DELETE FROM trackers WHERE user_id = ?", (user_id,))
        await self.conn.commit()
        return actual

    # ------------------------------------------------------------------- assets

    async def upsert_asset(
        self, provider: str, asset_id: str, title: str, price: float | None
    ) -> None:
        await self.conn.execute(
            "INSERT INTO assets (provider, asset_id, title, last_price, updated_at) "
            "VALUES (?, ?, ?, ?, ?) "
            "ON CONFLICT(provider, asset_id) DO UPDATE SET title = excluded.title",
            (provider, asset_id, title, price, iso(utcnow()) if price else None),
        )
        await self.conn.commit()

    async def watched_assets(self, provider: str) -> list[str]:
        """The unique set of assets with at least one live tracker. This is the
        whole point of the assets table: N users on one asset = one fetch."""
        rows = await self._fetchall(
            "SELECT DISTINCT asset_id FROM trackers WHERE provider = ? AND is_active = 1",
            (provider,),
        )
        return [r["asset_id"] for r in rows]

    async def update_prices(self, provider: str, prices: dict[str, float]) -> None:
        now = iso(utcnow())
        payload = [(p, now, provider, aid, p) for aid, p in prices.items()]
        await self.conn.executemany(
            "UPDATE assets SET prev_price = last_price, last_price = ?, updated_at = ?, "
            "fail_streak = 0 WHERE provider = ? AND asset_id = ?"
            " AND (last_price IS NULL OR last_price != ?)",
            payload,
        )
        # Touch timestamps even when the price is unchanged, so staleness
        # detection does not misfire on a flat market.
        await self.conn.executemany(
            "UPDATE assets SET updated_at = ?, fail_streak = 0 "
            "WHERE provider = ? AND asset_id = ?",
            [(now, provider, aid) for aid in prices],
        )
        await self.conn.executemany(
            "INSERT INTO price_snapshots (provider, asset_id, price, ts) VALUES (?, ?, ?, ?)",
            [(provider, aid, p, now) for aid, p in prices.items()],
        )
        await self.conn.commit()

    async def mark_fetch_failures(self, provider: str, asset_ids: Iterable[str]) -> None:
        await self.conn.executemany(
            "UPDATE assets SET fail_streak = fail_streak + 1 "
            "WHERE provider = ? AND asset_id = ?",
            [(provider, aid) for aid in asset_ids],
        )
        await self.conn.commit()

    async def stale_assets(self, min_streak: int) -> list[tuple[str, str, str, int]]:
        """Assets whose price has failed to arrive `min_streak` cycles running.

        `fail_streak` was write-only until this existed: a source that quietly
        stops answering — Steam changing shape, a coin delisted — left every
        tracker on it silently never firing, with nothing anywhere saying so.
        For a bot whose whole job is to notice a number changing, "no data" is
        the one failure that must never be silent.
        """
        rows = await self._fetchall(
            "SELECT provider, asset_id, title, fail_streak FROM assets "
            "WHERE fail_streak >= ? ORDER BY fail_streak DESC",
            (min_streak,),
        )
        return [(r["provider"], r["asset_id"], r["title"], r["fail_streak"]) for r in rows]

    async def _provider_outages(self, min_streak: int) -> set[str]:
        """Providers where every watched asset is failing.

        Counts only assets somebody actually tracks: a table full of abandoned
        rows must not make a healthy provider look dead, nor a dead one look
        partly alive.
        """
        rows = await self._fetchall(
            """
            SELECT a.provider,
                   COUNT(*) AS watched,
                   SUM(CASE WHEN a.fail_streak >= ? THEN 1 ELSE 0 END) AS failing
            FROM assets a
            WHERE EXISTS (
                SELECT 1 FROM trackers t
                WHERE t.provider = a.provider AND t.asset_id = a.asset_id
                  AND t.is_active = 1
            )
            GROUP BY a.provider
            """,
            (min_streak,),
        )
        return {
            r["provider"]
            for r in rows
            if r["watched"] and r["failing"] == r["watched"]
        }

    async def stale_asset_watchers(
        self, min_streak: int, cooldown_hours: int, guard: int
    ) -> list[tuple[int, str, str]]:
        """Users to warn that one of their trackers has gone blind.

        Claimed with a conditional UPDATE on `stale_notified_at`, the same way
        every other side effect in this file is: the warning goes out once per
        asset per cooldown, not once per maintenance cycle. Hourly repetition of
        "still broken" is how a useful warning becomes noise people mute.

        Returns (user_id, lang, asset_title).
        """
        cutoff = iso(utcnow() - timedelta(hours=cooldown_hours))
        candidates = await self._fetchall(
            "SELECT provider, asset_id, title FROM assets "
            "WHERE fail_streak >= ? "
            "AND (stale_notified_at IS NULL OR stale_notified_at < ?)",
            (min_streak, cutoff),
        )
        if not candidates:
            return []
        if len(candidates) > guard:
            logger.error(
                "Refusing to announce %s stale assets at once (guard=%s)",
                len(candidates), guard,
            )
            return []

        # A provider whose watched assets are ALL failing is not a set of
        # independent broken assets — it is the source being down, and the user
        # can do nothing about it. Telling them to delete their tracker is then
        # both wrong and destructive: the price returns and the setup is gone.
        #
        # This is a ratio, not the absolute guard above. With three watched
        # assets a total outage is three failures, nowhere near any sane
        # absolute limit, which is exactly how Binance answering 451 turned into
        # "delete your tracker" for every crypto user at once.
        outages = await self._provider_outages(min_streak)
        if outages:
            logger.error(
                "Provider(s) %s are failing on every watched asset — telling "
                "nobody; this is a source outage, not their tracker",
                ", ".join(sorted(outages)),
            )
            candidates = [c for c in candidates if c["provider"] not in outages]
            if not candidates:
                return []

        out: list[tuple[int, str, str]] = []
        now = iso(utcnow())
        for asset in candidates:
            async with self.conn.execute(
                "UPDATE assets SET stale_notified_at = ? "
                "WHERE provider = ? AND asset_id = ? AND fail_streak >= ? "
                "AND (stale_notified_at IS NULL OR stale_notified_at < ?) "
                "RETURNING asset_id",
                (now, asset["provider"], asset["asset_id"], min_streak, cutoff),
            ) as cur:
                claimed = await cur.fetchone() is not None
            if not claimed:
                continue

            watchers = await self._fetchall(
                "SELECT DISTINCT t.user_id, u.lang FROM trackers t "
                "JOIN users u ON u.id = t.user_id "
                "WHERE t.provider = ? AND t.asset_id = ? "
                "AND t.is_active = 1 AND u.is_active = 1",
                (asset["provider"], asset["asset_id"]),
            )
            for w in watchers:
                out.append((w["user_id"], w["lang"], asset["title"]))
            logger.warning(
                "Asset %s/%s is stale, warning %s watcher(s)",
                asset["provider"], asset["asset_id"], len(watchers),
            )

        await self.conn.commit()
        return out

    async def get_price(self, provider: str, asset_id: str) -> float | None:
        row = await self._fetchone(
            "SELECT last_price FROM assets WHERE provider = ? AND asset_id = ?",
            (provider, asset_id),
        )
        return row["last_price"] if row else None

    async def price_changes(
        self, provider: str, asset_ids: Sequence[str], hours: int = 24
    ) -> dict[str, float]:
        """Percent change over `hours`, per asset, in one query.

        Batched deliberately: this feeds a list screen, and a query per row is
        how a page of ten trackers turns into ten round trips against a file on
        a phone.

        Assets without an old enough snapshot are simply absent — a tracker
        created an hour ago has no daily change, and inventing 0% would read as
        "flat" rather than "unknown".
        """
        if not asset_ids:
            return {}
        cutoff = iso(utcnow() - timedelta(hours=hours))
        placeholders = ",".join("?" for _ in asset_ids)
        rows = await self._fetchall(
            f"""
            SELECT s.asset_id,
                   (SELECT price FROM price_snapshots
                     WHERE provider = s.provider AND asset_id = s.asset_id
                       AND ts <= ? ORDER BY ts DESC LIMIT 1) AS then_price,
                   a.last_price AS now_price
            FROM (SELECT DISTINCT provider, asset_id FROM price_snapshots
                   WHERE provider = ? AND asset_id IN ({placeholders})) s
            JOIN assets a ON a.provider = s.provider AND a.asset_id = s.asset_id
            -- No claim about the last day from a price we could not refresh.
            -- Comparing a stale last_price against an old snapshot yields a
            -- confident "flat" that is really "we have no idea".
            WHERE a.fail_streak = 0
            """,
            (cutoff, provider, *asset_ids),
        )
        out: dict[str, float] = {}
        for row in rows:
            then, now = row["then_price"], row["now_price"]
            if then and now and then > 0:
                out[row["asset_id"]] = (now - then) / then * 100
        return out

    async def price_history(
        self, provider: str, asset_id: str, hours: int = 24
    ) -> list[tuple[str, float]]:
        cutoff = iso(utcnow() - timedelta(hours=hours))
        rows = await self._fetchall(
            "SELECT ts, price FROM price_snapshots "
            "WHERE provider = ? AND asset_id = ? AND ts >= ? ORDER BY ts",
            (provider, asset_id, cutoff),
        )
        return [(r["ts"], r["price"]) for r in rows]

    async def prune_snapshots(self, retention_days: int) -> int:
        cutoff = iso(utcnow() - timedelta(days=retention_days))
        row = await self._fetchone(
            "SELECT COUNT(*) AS n FROM price_snapshots WHERE ts < ?", (cutoff,)
        )
        count = row["n"] if row else 0
        if count == 0:
            return 0
        await self.conn.execute("DELETE FROM price_snapshots WHERE ts < ?", (cutoff,))
        await self.conn.commit()
        logger.info("Pruned %s old price snapshots", count)
        return count

    # ------------------------------------------------------------ alert matching

    async def due_trackers(self, provider: str, eval_interval_by_plan: dict[bool, int]) -> list[dict]:
        """Trackers whose evaluation window has elapsed, joined with the current
        price. Free and premium users get different cadences here — not different
        fetch cadences, which would multiply provider load for no reason."""
        now = utcnow()
        free_cutoff = iso(now - timedelta(seconds=eval_interval_by_plan[False]))
        prem_cutoff = iso(now - timedelta(seconds=eval_interval_by_plan[True]))
        rows = await self._fetchall(
            """
            SELECT t.*, a.last_price, u.lang, u.is_premium, u.is_active AS user_active
            FROM trackers t
            JOIN assets a ON a.provider = t.provider AND a.asset_id = t.asset_id
            JOIN users  u ON u.id = t.user_id
            WHERE t.provider = ?
              AND t.is_active = 1
              AND u.is_active = 1
              AND a.last_price IS NOT NULL
              AND (
                    t.last_checked_at IS NULL
                 OR (u.is_premium = 1 AND t.last_checked_at < ?)
                 OR (u.is_premium = 0 AND t.last_checked_at < ?)
              )
            """,
            (provider, prem_cutoff, free_cutoff),
        )
        return [dict(r) for r in rows]

    async def touch_checked(self, tracker_ids: Sequence[int]) -> None:
        if not tracker_ids:
            return
        now = iso(utcnow())
        await self.conn.executemany(
            "UPDATE trackers SET last_checked_at = ? WHERE id = ?",
            [(now, tid) for tid in tracker_ids],
        )
        await self.conn.commit()

    async def claim_trigger(self, tracker_id: int) -> bool:
        """The single most important query in the bot.

        Disarms the tracker and returns True only for the coroutine that
        actually flipped `armed` from 1 to 0. Any concurrent worker gets False
        and stays quiet, so the user never receives a duplicate alert.
        """
        async with self.conn.execute(
            "UPDATE trackers SET armed = 0, last_triggered_at = ? "
            "WHERE id = ? AND armed = 1 AND is_active = 1 RETURNING id",
            (iso(utcnow()), tracker_id),
        ) as cur:
            claimed = await cur.fetchone() is not None
        await self.conn.commit()
        return claimed

    async def rearm(self, tracker_id: int) -> None:
        await self.conn.execute(
            "UPDATE trackers SET armed = 1 WHERE id = ? AND armed = 0", (tracker_id,)
        )
        await self.conn.commit()

    async def update_base_price(self, tracker_id: int, price: float) -> None:
        await self.conn.execute(
            "UPDATE trackers SET base_price = ? WHERE id = ?", (price, tracker_id)
        )
        await self.conn.commit()

    # ------------------------------------------------------- plan enforcement

    async def enforce_tracker_limits(
        self, free_limit: int, max_bonus: int, guard: int
    ) -> list[tuple[int, str, int]]:
        """Pause trackers that exceed a lapsed user's limit.

        Paused, never deleted. The user keeps their configuration and gets it
        back on renewal — silently destroying paid-for setup is the fastest way
        to lose someone who might have come back.

        The *oldest* trackers survive: those are the ones the user built before
        upgrading, so they are the ones they expect to still be there.

        Returns (user_id, lang, paused_count) for notification.
        """
        rows = await self._fetchall(
            """
            SELECT u.id, u.lang, u.bonus_slots, COUNT(t.id) AS active
            FROM users u
            JOIN trackers t ON t.user_id = u.id AND t.is_active = 1
            WHERE u.is_premium = 0 AND u.is_active = 1
            GROUP BY u.id
            HAVING active > ?
            """,
            (free_limit,),
        )
        if not rows:
            return []

        if len(rows) > guard:
            logger.error(
                "Refusing to enforce limits on %s users at once (guard=%s) — "
                "this looks like a bug, not real churn",
                len(rows), guard,
            )
            return []

        notified: list[tuple[int, str, int]] = []
        for row in rows:
            limit = free_limit + min(row["bonus_slots"], max_bonus)
            excess = row["active"] - limit
            if excess <= 0:
                continue

            async with self.conn.execute(
                """
                UPDATE trackers SET is_active = 0, paused_by_limit = 1
                WHERE id IN (
                    SELECT id FROM trackers
                    WHERE user_id = ? AND is_active = 1
                    ORDER BY created_at DESC
                    LIMIT ?
                )
                RETURNING id
                """,
                (row["id"], excess),
            ) as cur:
                paused = len(await cur.fetchall())

            if paused:
                notified.append((row["id"], row["lang"], limit))
                logger.info("Paused %s trackers for lapsed user %s", paused, row["id"])

        await self.conn.commit()
        return notified

    async def restore_paused_trackers(self, user_id: int) -> int:
        """Bring back what a lapse paused. Scoped to paused_by_limit so a
        tracker the user disabled themselves is never silently re-enabled."""
        async with self.conn.execute(
            "UPDATE trackers SET is_active = 1, paused_by_limit = 0, armed = 1 "
            "WHERE user_id = ? AND paused_by_limit = 1 RETURNING id",
            (user_id,),
        ) as cur:
            restored = len(await cur.fetchall())
        await self.conn.commit()
        if restored:
            logger.info("Restored %s paused trackers for user %s", restored, user_id)
        return restored

    async def expiring_premium(self, within_hours: int = 48) -> list[tuple[int, str, str]]:
        """Users whose premium lapses soon — for a heads-up before it happens."""
        now = utcnow()
        rows = await self._fetchall(
            "SELECT id, lang, premium_until FROM users "
            "WHERE is_premium = 1 AND premium_until IS NOT NULL "
            "AND premium_until BETWEEN ? AND ?",
            (iso(now), iso(now + timedelta(hours=within_hours))),
        )
        return [(r["id"], r["lang"], r["premium_until"]) for r in rows]

    async def broadcast_recipients(self) -> list[int]:
        """Active users only. Sending to people who already blocked the bot
        just inflates the failure count and wastes rate budget."""
        rows = await self._fetchall(
            "SELECT id FROM users WHERE is_active = 1 ORDER BY id"
        )
        return [r["id"] for r in rows]

    async def update_threshold(
        self, tracker_id: int, user_id: int, threshold: float, base_price: float | None
    ) -> bool:
        """Change a tracker's threshold and re-arm it.

        Re-arming matters: a tracker that already fired is disarmed, and without
        this it would sit silent against its new threshold until the price
        wandered back past the OLD one.
        """
        async with self.conn.execute(
            "UPDATE trackers SET threshold = ?, base_price = COALESCE(?, base_price), "
            "armed = 1, last_triggered_at = NULL "
            "WHERE id = ? AND user_id = ? RETURNING id",
            (threshold, base_price, tracker_id, user_id),
        ) as cur:
            updated = await cur.fetchone() is not None
        await self.conn.commit()
        return updated

    # ------------------------------------------------------------------ digest

    async def set_digest(
        self, user_id: int, enabled: bool | None = None, min_discount: int | None = None
    ) -> None:
        if enabled is not None:
            await self.conn.execute(
                "UPDATE users SET digest_enabled = ? WHERE id = ?",
                (int(enabled), user_id),
            )
        if min_discount is not None:
            await self.conn.execute(
                "UPDATE users SET digest_min_discount = ? WHERE id = ?",
                (max(10, min(90, min_discount)), user_id),
            )
        await self.conn.commit()

    async def digest_subscribers(self) -> list[tuple[int, str, int]]:
        """Premium subscribers only. The check lives in the query rather than
        in the caller so a lapsed subscription silently stops the perk without
        anyone having to remember to re-check it."""
        rows = await self._fetchall(
            "SELECT id, lang, digest_min_discount FROM users "
            "WHERE digest_enabled = 1 AND is_premium = 1 AND is_active = 1"
        )
        return [(r["id"], r["lang"], r["digest_min_discount"]) for r in rows]

    async def filter_new_deals(
        self, provider: str, deals: list[dict]
    ) -> list[dict]:
        """Drop deals already announced, unless the discount got deeper.

        A Steam sale runs for two weeks. Without this the same game is pushed
        every single day and the digest trains users to mute the bot.
        """
        if not deals:
            return []
        rows = await self._fetchall(
            "SELECT asset_id, discount FROM digest_sent WHERE provider = ?", (provider,)
        )
        seen = {r["asset_id"]: r["discount"] for r in rows}
        return [
            d for d in deals
            if d["asset_id"] not in seen or d["discount"] > seen[d["asset_id"]]
        ]

    async def mark_deals_sent(self, provider: str, deals: list[dict]) -> None:
        if not deals:
            return
        await self.conn.executemany(
            "INSERT INTO digest_sent (provider, asset_id, discount, sent_at) "
            "VALUES (?, ?, ?, ?) "
            "ON CONFLICT(provider, asset_id) DO UPDATE SET "
            "discount = MAX(discount, excluded.discount), sent_at = excluded.sent_at",
            [(provider, d["asset_id"], d["discount"], iso(utcnow())) for d in deals],
        )
        await self.conn.commit()

    async def prune_digest_history(self, days: int = 60) -> int:
        cutoff = iso(utcnow() - timedelta(days=days))
        row = await self._fetchone(
            "SELECT COUNT(*) AS n FROM digest_sent WHERE sent_at < ?", (cutoff,)
        )
        count = row["n"] if row else 0
        if count:
            await self.conn.execute("DELETE FROM digest_sent WHERE sent_at < ?", (cutoff,))
            await self.conn.commit()
        return count

    async def get_meta(self, key: str) -> str | None:
        row = await self._fetchone("SELECT value FROM meta WHERE key = ?", (key,))
        return row["value"] if row else None

    async def set_meta(self, key: str, value: str) -> None:
        await self.conn.execute(
            "INSERT INTO meta (key, value) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (key, value),
        )
        await self.conn.commit()

    async def touch_seen(self, user_id: int) -> None:
        """Record activity. Called from middleware, so it is throttled there —
        a write per update would triple the bot's DB traffic for a number
        nobody reads more than once a day."""
        await self.conn.execute(
            "UPDATE users SET last_seen = ? WHERE id = ?", (iso(utcnow()), user_id)
        )
        await self.conn.commit()

    # -------------------------------------------------------------------- stats

    async def stats(self) -> dict:
        """Numbers an operator actually acts on.

        Deliberately includes the unflattering ones — blocked users, pending
        referrals, paused trackers. A dashboard that only shows growth is how
        you miss churn until it is too late to ask why.
        """
        now = utcnow()
        day = iso(now - timedelta(days=1))
        week = iso(now - timedelta(days=7))
        month = iso(now - timedelta(days=30))
        today = iso(now.replace(hour=0, minute=0, second=0, microsecond=0))

        async def scalar(sql: str, params=()) -> int:
            row = await self._fetchone(sql, params)
            return (row["n"] or 0) if row else 0

        out: dict = {}

        # --- users
        out["users"] = await scalar("SELECT COUNT(*) AS n FROM users")
        out["active_users"] = await scalar(
            "SELECT COUNT(*) AS n FROM users WHERE is_active = 1"
        )
        out["blocked"] = out["users"] - out["active_users"]
        out["new_today"] = await scalar(
            "SELECT COUNT(*) AS n FROM users WHERE created_at >= ?", (today,)
        )
        out["new_week"] = await scalar(
            "SELECT COUNT(*) AS n FROM users WHERE created_at >= ?", (week,)
        )
        out["seen_day"] = await scalar(
            "SELECT COUNT(*) AS n FROM users WHERE last_seen >= ?", (day,)
        )
        out["seen_week"] = await scalar(
            "SELECT COUNT(*) AS n FROM users WHERE last_seen >= ?", (week,)
        )

        # --- money
        out["premium"] = await scalar(
            "SELECT COUNT(*) AS n FROM users WHERE is_premium = 1"
        )
        out["payers"] = await scalar(
            "SELECT COUNT(DISTINCT user_id) AS n FROM payments"
        )
        out["payments"] = await scalar("SELECT COUNT(*) AS n FROM payments")
        out["stars_earned"] = await scalar(
            "SELECT COALESCE(SUM(stars_amount), 0) AS n FROM payments"
        )
        out["stars_month"] = await scalar(
            "SELECT COALESCE(SUM(stars_amount), 0) AS n FROM payments WHERE created_at >= ?",
            (month,),
        )
        # Withdrawal rate is roughly $0.013 per Star after Telegram's cut.
        out["usd_earned"] = round(out["stars_earned"] * 0.013, 2)
        out["conversion"] = (
            round(out["payers"] / out["users"] * 100, 1) if out["users"] else 0.0
        )

        # --- trackers
        out["trackers"] = await scalar(
            "SELECT COUNT(*) AS n FROM trackers WHERE is_active = 1"
        )
        out["trackers_paused"] = await scalar(
            "SELECT COUNT(*) AS n FROM trackers WHERE is_active = 0"
        )
        out["triggered_day"] = await scalar(
            "SELECT COUNT(*) AS n FROM trackers WHERE last_triggered_at >= ?", (day,)
        )
        out["assets"] = await scalar("SELECT COUNT(*) AS n FROM assets")
        # Deliberately on the dashboard: a source that stopped answering makes
        # every tracker on it silently useless, and nothing else would show it.
        out["assets_stale"] = await scalar(
            "SELECT COUNT(*) AS n FROM assets WHERE fail_streak >= 3"
        )
        with_trackers = await scalar(
            "SELECT COUNT(DISTINCT user_id) AS n FROM trackers WHERE is_active = 1"
        )
        out["users_with_trackers"] = with_trackers
        out["trackers_per_user"] = (
            round(out["trackers"] / with_trackers, 1) if with_trackers else 0.0
        )
        # Activation: the single number that says whether onboarding works.
        out["activation"] = (
            round(with_trackers / out["users"] * 100, 1) if out["users"] else 0.0
        )

        # --- referrals
        out["referrals"] = await scalar(
            "SELECT COUNT(*) AS n FROM referrals "
            "WHERE rewarded = 1 AND qualified_at IS NOT NULL"
        )
        out["referrals_pending"] = await scalar(
            "SELECT COUNT(*) AS n FROM referrals WHERE rewarded = 0"
        )

        return out

    async def provider_health(self) -> list[dict]:
        """Per-provider fetch health, for the operator screen.

        Joins against trackers so "watched" means what the worker actually
        polls, not every asset ever seen: a provider with 200 dead rows and 3
        live ones is healthy, and a total that says otherwise sends you
        debugging nothing.
        """
        rows = await self._fetchall(
            """
            SELECT a.provider,
                   COUNT(*) AS assets,
                   SUM(CASE WHEN a.fail_streak > 0 THEN 1 ELSE 0 END) AS failing,
                   MIN(a.updated_at) AS oldest,
                   MAX(a.updated_at) AS newest
            FROM assets a
            WHERE EXISTS (
                SELECT 1 FROM trackers t
                WHERE t.provider = a.provider AND t.asset_id = a.asset_id
                  AND t.is_active = 1
            )
            GROUP BY a.provider ORDER BY a.provider
            """
        )
        return [dict(r) for r in rows]

    async def user_card(self, user_id: int) -> dict | None:
        """Everything an operator needs to answer "what is going on with this
        person" in one screen, in one round trip."""
        user = await self.get_user(user_id)
        if user is None:
            return None

        async def scalar(sql: str, params=()) -> int:
            row = await self._fetchone(sql, params)
            return (row["n"] or 0) if row else 0

        return {
            "user": user,
            "trackers": await scalar(
                "SELECT COUNT(*) AS n FROM trackers WHERE user_id = ? AND is_active = 1",
                (user_id,),
            ),
            "paused": await scalar(
                "SELECT COUNT(*) AS n FROM trackers WHERE user_id = ? AND is_active = 0",
                (user_id,),
            ),
            "referrals": await scalar(
                "SELECT COUNT(*) AS n FROM referrals WHERE referrer_id = ? "
                "AND rewarded = 1 AND qualified_at IS NOT NULL",
                (user_id,),
            ),
            "referrals_pending": await scalar(
                "SELECT COUNT(*) AS n FROM referrals WHERE referrer_id = ? AND rewarded = 0",
                (user_id,),
            ),
            "stars": await scalar(
                "SELECT COALESCE(SUM(stars_amount), 0) AS n FROM payments WHERE user_id = ?",
                (user_id,),
            ),
            "payments": await scalar(
                "SELECT COUNT(*) AS n FROM payments WHERE user_id = ?", (user_id,)
            ),
        }

    async def revoke_premium(self, user_id: int) -> bool:
        """Take Premium away immediately. Paused trackers stay paused — the
        hourly limit sweep decides what to do with the excess, using the same
        rules as a natural expiry rather than a second, divergent path."""
        async with self.conn.execute(
            "UPDATE users SET is_premium = 0, premium_until = NULL "
            "WHERE id = ? AND is_premium = 1 RETURNING id",
            (user_id,),
        ) as cur:
            changed = await cur.fetchone() is not None
        await self.conn.commit()
        return changed

    async def top_assets(self, limit: int = 5) -> list[tuple[str, int]]:
        rows = await self._fetchall(
            "SELECT asset_title, COUNT(*) AS n FROM trackers WHERE is_active = 1 "
            "GROUP BY provider, asset_id ORDER BY n DESC LIMIT ?",
            (limit,),
        )
        return [(r["asset_title"], r["n"]) for r in rows]
