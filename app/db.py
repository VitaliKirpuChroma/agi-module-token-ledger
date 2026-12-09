"""The ledger's SQLite schema: files read so far (with their offsets), one
row per model request with its tokens and priced cost, prompts (turns),
tool calls, budgets and the alerts already sent."""

from pathlib import Path
from typing import Union

from kit import Store

MIGRATIONS = [
    """
    CREATE TABLE files (path TEXT PRIMARY KEY, source TEXT NOT NULL, size INTEGER NOT NULL DEFAULT 0,
                        mtime REAL NOT NULL DEFAULT 0, offset INTEGER NOT NULL DEFAULT 0, state TEXT NOT NULL DEFAULT '{}');
    CREATE TABLE messages (
        key TEXT PRIMARY KEY, source TEXT NOT NULL, session TEXT NOT NULL, project TEXT NOT NULL DEFAULT '',
        turn TEXT, ts REAL NOT NULL, day TEXT NOT NULL, hour INTEGER NOT NULL, model TEXT NOT NULL DEFAULT '',
        input INTEGER NOT NULL DEFAULT 0, output INTEGER NOT NULL DEFAULT 0, cache_read INTEGER NOT NULL DEFAULT 0,
        cache_5m INTEGER NOT NULL DEFAULT 0, cache_1h INTEGER NOT NULL DEFAULT 0, prompt INTEGER NOT NULL DEFAULT 0,
        priced INTEGER NOT NULL DEFAULT 0, cost REAL, cost_in REAL, cost_out REAL, cost_read REAL, cost_write REAL,
        saved REAL, write_premium REAL);
    CREATE INDEX messages_ts ON messages (ts);
    CREATE INDEX messages_session ON messages (session);
    CREATE INDEX messages_priced ON messages (priced);
    CREATE TABLE turns (id TEXT PRIMARY KEY, session TEXT NOT NULL, ts REAL NOT NULL, prompt TEXT NOT NULL DEFAULT '');
    CREATE INDEX turns_session ON turns (session);
    CREATE TABLE tool_uses (id TEXT PRIMARY KEY, turn TEXT, session TEXT NOT NULL, name TEXT NOT NULL DEFAULT '', ts REAL NOT NULL);
    CREATE INDEX tool_uses_turn ON tool_uses (turn);
    CREATE TABLE budgets (period TEXT PRIMARY KEY, amount REAL NOT NULL);
    CREATE TABLE alerts (key TEXT PRIMARY KEY, ts REAL NOT NULL);
    CREATE TABLE meta (k TEXT PRIMARY KEY, v TEXT NOT NULL);
    """,
]


def open_store(path: Union[str, Path]) -> Store:
    return Store(path, MIGRATIONS)


def get_meta(store: Store, key: str, default: str = "") -> str:
    return store.value("SELECT v FROM meta WHERE k = ?", (key,), default)


def set_meta(store: Store, key: str, value: str) -> None:
    store.run("INSERT INTO meta (k, v) VALUES (?, ?) ON CONFLICT(k) DO UPDATE SET v = excluded.v", (key, value))
