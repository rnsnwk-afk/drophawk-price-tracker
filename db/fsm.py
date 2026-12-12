"""FSM state that survives a restart.

MemoryStorage loses every in-flight wizard when the process dies. On a server
that is a rare annoyance; here the bot runs in Termux on a phone, where the
process dies whenever the session closes. A user halfway through creating a
tracker would come back, type the coin they were asked for, and reach a bot
that no longer remembers asking — the message matches no handler at all, so
they get silence and conclude the bot is broken.

So state lives in the same SQLite file as everything else. The table is keyed by
the full StorageKey tuple rather than by user id: the same person talking to the
bot in two chats is two independent conversations, and collapsing them would let
one flow overwrite the other's data.

State is disposable by nature — a row here is worth strictly less than the
message that created it. Nothing in this module raises: a storage failure
degrades the bot to the old forget-everything behaviour instead of taking down
the update it was riding along with.
"""
from __future__ import annotations

import json
import logging
from typing import Any, Mapping

import aiosqlite
from aiogram.fsm.state import State
from aiogram.fsm.storage.base import BaseStorage, StorageKey

logger = logging.getLogger(__name__)


class SQLiteStorage(BaseStorage):
    """FSM storage backed by the bot's own database."""

    def __init__(self, conn: aiosqlite.Connection) -> None:
        # Shares the Repo connection on purpose: a second connection to the same
        # file would sit behind WAL locks waiting for the first one.
        self._conn = conn

    @staticmethod
    def _key(key: StorageKey) -> str:
        return (
            f"{key.bot_id}:{key.chat_id}:{key.user_id}"
            f":{key.thread_id or ''}:{key.destiny}"
        )

    async def _row(self, key: StorageKey) -> aiosqlite.Row | None:
        async with self._conn.execute(
            "SELECT state, data FROM fsm_states WHERE key = ?", (self._key(key),)
        ) as cur:
            return await cur.fetchone()

    async def set_state(self, key: StorageKey, state: Any = None) -> None:
        value = state.state if isinstance(state, State) else state
        try:
            if value is None:
                # Clearing state must not drop the row: aiogram clears state and
                # data in separate calls, and deleting here would take the data
                # with it before the caller was done reading it.
                await self._conn.execute(
                    "UPDATE fsm_states SET state = NULL WHERE key = ?", (self._key(key),)
                )
            else:
                await self._conn.execute(
                    "INSERT INTO fsm_states (key, state) VALUES (?, ?) "
                    "ON CONFLICT(key) DO UPDATE SET state = excluded.state",
                    (self._key(key), value),
                )
            await self._conn.commit()
        except Exception:
            logger.exception("Could not persist FSM state for %s", self._key(key))

    async def get_state(self, key: StorageKey) -> str | None:
        try:
            row = await self._row(key)
        except Exception:
            logger.exception("Could not read FSM state for %s", self._key(key))
            return None
        return row["state"] if row else None

    async def set_data(self, key: StorageKey, data: Mapping[str, Any]) -> None:
        try:
            payload = json.dumps(dict(data), ensure_ascii=False)
        except (TypeError, ValueError):
            # Wizards store ids, strings and numbers. Anything unserialisable is
            # a bug worth seeing rather than a reason to kill the update.
            logger.exception("FSM data for %s is not JSON-serialisable", self._key(key))
            return
        try:
            await self._conn.execute(
                "INSERT INTO fsm_states (key, data) VALUES (?, ?) "
                "ON CONFLICT(key) DO UPDATE SET data = excluded.data",
                (self._key(key), payload),
            )
            await self._conn.commit()
        except Exception:
            logger.exception("Could not persist FSM data for %s", self._key(key))

    async def get_data(self, key: StorageKey) -> dict[str, Any]:
        try:
            row = await self._row(key)
        except Exception:
            logger.exception("Could not read FSM data for %s", self._key(key))
            return {}
        if row is None or not row["data"]:
            return {}
        try:
            loaded = json.loads(row["data"])
        except ValueError:
            logger.warning("Discarding corrupt FSM data for %s", self._key(key))
            return {}
        return loaded if isinstance(loaded, dict) else {}

    async def close(self) -> None:
        """The connection belongs to Repo, which closes it."""

    async def cleanup(self, keep_rows: int = 5000) -> int:
        """Drop rows for conversations that ended.

        A finished wizard leaves `state = NULL` behind, and those accumulate one
        per user forever. Capped rather than unconditional so a bug here cannot
        wipe live conversations mid-flow.
        """
        try:
            async with self._conn.execute(
                "SELECT COUNT(*) AS n FROM fsm_states WHERE state IS NULL"
            ) as cur:
                row = await cur.fetchone()
            count = row["n"] if row else 0
            if count <= keep_rows:
                return 0
            await self._conn.execute("DELETE FROM fsm_states WHERE state IS NULL")
            await self._conn.commit()
            logger.info("Pruned %s finished FSM rows", count)
            return count
        except Exception:
            logger.exception("FSM cleanup failed")
            return 0
