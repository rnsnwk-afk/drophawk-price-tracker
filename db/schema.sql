PRAGMA journal_mode = WAL;
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS users (
    id              INTEGER PRIMARY KEY,          -- telegram user id
    lang            TEXT    NOT NULL DEFAULT 'en',
    is_premium      INTEGER NOT NULL DEFAULT 0,
    premium_until   TEXT,                         -- ISO8601 UTC, NULL for free
    bonus_slots     INTEGER NOT NULL DEFAULT 0,   -- hand-granted extra slots
    referral_balance INTEGER NOT NULL DEFAULT 0,  -- confirmed friends, spendable
    referred_by     INTEGER,                      -- telegram id of referrer
    is_active       INTEGER NOT NULL DEFAULT 1,   -- 0 once user blocks the bot
    last_seen       TEXT,                         -- last interaction, throttled writes
    digest_enabled  INTEGER NOT NULL DEFAULT 0,   -- premium daily deal digest
    digest_min_discount INTEGER NOT NULL DEFAULT 50,
    created_at      TEXT    NOT NULL DEFAULT (datetime('now')),
    FOREIGN KEY (referred_by) REFERENCES users(id) ON DELETE SET NULL
);

-- One row per (provider, asset) actually being watched by somebody.
-- The price worker iterates THIS table, not the tracker table, so 500 users
-- watching BTC cost exactly one API lookup.
CREATE TABLE IF NOT EXISTS assets (
    provider     TEXT    NOT NULL,
    asset_id     TEXT    NOT NULL,
    title        TEXT    NOT NULL,
    last_price   REAL,
    prev_price   REAL,
    updated_at   TEXT,
    fail_streak  INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (provider, asset_id)
);

CREATE TABLE IF NOT EXISTS trackers (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id           INTEGER NOT NULL,
    provider          TEXT    NOT NULL,
    asset_id          TEXT    NOT NULL,
    asset_title       TEXT    NOT NULL,
    direction         TEXT    NOT NULL,           -- 'below' | 'above' | 'pct_drop'
    threshold         REAL    NOT NULL,           -- price, or percent for pct_drop
    base_price        REAL,                       -- reference price for pct_drop
    armed             INTEGER NOT NULL DEFAULT 1, -- 0 between fire and re-arm
    is_active         INTEGER NOT NULL DEFAULT 1,
    paused_by_limit   INTEGER NOT NULL DEFAULT 0, -- 1 = auto-paused when premium lapsed
    last_checked_at   TEXT,
    last_triggered_at TEXT,
    created_at        TEXT    NOT NULL DEFAULT (datetime('now')),
    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_trackers_user   ON trackers(user_id, is_active);
CREATE INDEX IF NOT EXISTS idx_trackers_asset  ON trackers(provider, asset_id, is_active);
CREATE INDEX IF NOT EXISTS idx_trackers_sweep  ON trackers(is_active, armed, last_checked_at);

CREATE TABLE IF NOT EXISTS price_snapshots (
    provider  TEXT NOT NULL,
    asset_id  TEXT NOT NULL,
    price     REAL NOT NULL,
    ts        TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_snapshots_lookup ON price_snapshots(provider, asset_id, ts);
-- Pruning deletes by age alone. The lookup index above leads with `provider`,
-- so it cannot serve that — without this one, every hourly prune full-scans a
-- table that grows by ~1400 rows per asset per day.
CREATE INDEX IF NOT EXISTS idx_snapshots_ts ON price_snapshots(ts);

CREATE TABLE IF NOT EXISTS payments (
    id                        INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id                   INTEGER NOT NULL,
    telegram_payment_charge_id TEXT   NOT NULL UNIQUE,  -- idempotency key
    stars_amount              INTEGER NOT NULL,
    is_recurring              INTEGER NOT NULL DEFAULT 0,
    period_until              TEXT,
    created_at                TEXT    NOT NULL DEFAULT (datetime('now')),
    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS referrals (
    referrer_id INTEGER NOT NULL,
    referee_id  INTEGER NOT NULL PRIMARY KEY,   -- a user can be referred once, ever
    rewarded    INTEGER NOT NULL DEFAULT 0,
    qualified_at TEXT,                          -- when the invitee subscribed
    created_at  TEXT    NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_referrals_referrer ON referrals(referrer_id);

-- Which deals have already gone out, so a two-week sale is announced once
-- instead of every single day.
CREATE TABLE IF NOT EXISTS digest_sent (
    provider   TEXT    NOT NULL,
    asset_id   TEXT    NOT NULL,
    discount   INTEGER NOT NULL,   -- deepest discount announced so far
    sent_at    TEXT    NOT NULL DEFAULT (datetime('now')),
    PRIMARY KEY (provider, asset_id)
);

-- Paid-advertising tracking links, separate from the user referral programme.
-- A partner gets one link; what matters is not how many tapped it but how many
-- of those ended up paying, which is why the stats join through to payments.
CREATE TABLE IF NOT EXISTS campaigns (
    code       TEXT PRIMARY KEY,              -- what rides in the deep link
    title      TEXT    NOT NULL,              -- who this link was given to
    created_by INTEGER,                       -- which admin issued it
    created_at TEXT    NOT NULL DEFAULT (datetime('now'))
);

-- Small key/value store for scheduler bookkeeping.
CREATE TABLE IF NOT EXISTS meta (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

-- FSM state, so a restart does not strand users mid-wizard. Keyed by the whole
-- StorageKey tuple, not by user id: one person in two chats is two flows.
CREATE TABLE IF NOT EXISTS fsm_states (
    key   TEXT PRIMARY KEY,
    state TEXT,
    data  TEXT
);
