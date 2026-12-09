"""Incremental ingest: finds the agents' log files, reads only what was added
since the last pass (byte offsets and mtimes kept in SQLite), dedupes the
repeated request lines and prices new rows with the price table."""

import datetime
import json
import os
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Tuple

from kit import Store

from . import parsers
from .db import get_meta, set_meta
from .pricing import PriceTable

CHUNK = 4 << 20
CLAUDE_KEYS = (b'"assistant"', b'"user"')
CODEX_KEYS = (b"token_count", b"session_meta", b"turn_context", b"user_message", b"_call")

MSG_SQL = """
INSERT INTO messages (key, source, session, project, turn, ts, day, hour, model, input, output, cache_read,
                      cache_5m, cache_1h, prompt, priced)
VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0)
ON CONFLICT(key) DO UPDATE SET
  priced = CASE WHEN excluded.input > input OR excluded.output > output OR excluded.cache_read > cache_read
                  OR excluded.cache_5m > cache_5m OR excluded.cache_1h > cache_1h THEN 0 ELSE priced END,
  input = MAX(input, excluded.input), output = MAX(output, excluded.output),
  cache_read = MAX(cache_read, excluded.cache_read), cache_5m = MAX(cache_5m, excluded.cache_5m),
  cache_1h = MAX(cache_1h, excluded.cache_1h)
"""


def split_dirs(value: str) -> List[Path]:
    return [Path(os.path.expandvars(p.strip())).expanduser() for p in (value or "").split(";") if p.strip()]


def local_day(ts: float) -> Tuple[str, int]:
    stamp = datetime.datetime.fromtimestamp(ts)
    return stamp.strftime("%Y-%m-%d"), stamp.hour


@dataclass
class Pass:
    files_seen: int = 0
    files_read: int = 0
    lines: int = 0
    malformed: int = 0
    requests: int = 0
    finished: bool = True
    errors: List[str] = field(default_factory=list)


class Ingestor:
    def __init__(self, store: Store, prices: Callable[[], PriceTable], claude_dirs: Sequence[Path],
                 codex_dirs: Sequence[Path], clock: Callable[[], float] = time.time):
        self.store = store
        self.prices = prices
        self.claude_dirs = list(claude_dirs)
        self.codex_dirs = list(codex_dirs)
        self.clock = clock
        self.lock = threading.Lock()
        self.last: Optional[Pass] = None
        self.last_at = 0.0
        self.progress: Dict[str, Any] = {"running": False, "done": 0, "total": 0}

    def files(self) -> Iterable[Tuple[Path, str, str]]:
        for root in self.claude_dirs:
            if root.is_dir():
                for path in root.rglob("*.jsonl"):
                    rel = path.relative_to(root).parts
                    yield path, "claude", rel[0] if len(rel) > 1 else ""
        for root in self.codex_dirs:
            if root.is_dir():
                for path in root.rglob("rollout-*.jsonl"):
                    yield path, "codex", path.stem[-36:]

    def run(self, budget: Optional[float] = None, wait: bool = True) -> Optional[Pass]:
        if not self.lock.acquire(blocking=wait):
            return None
        try:
            return self._run(budget)
        finally:
            self.lock.release()

    def _run(self, budget: Optional[float]) -> Pass:
        started = time.monotonic()
        deadline = started + budget if budget else None
        known = {r["path"]: r for r in self.store.rows("SELECT path, size, mtime, offset FROM files")}
        todo = []
        result = Pass()
        for path, source, hint in self.files():
            result.files_seen += 1
            try:
                st = path.stat()
            except OSError:
                continue
            row = known.get(str(path))
            if row is not None and row["size"] == st.st_size and row["mtime"] == st.st_mtime:
                continue
            todo.append((path, source, hint, st, row))
        self.progress = {"running": True, "done": 0, "total": len(todo)}
        try:
            for i, (path, source, hint, st, row) in enumerate(todo):
                if deadline is not None and time.monotonic() > deadline:
                    result.finished = False
                    break
                try:
                    self._read(path, source, hint, st, row, result, deadline)
                except OSError as e:
                    result.errors.append(f"{path}: {e.strerror or e}")
                self.progress["done"] = i + 1
            self.reprice()
        finally:
            self.progress["running"] = False
        self.last, self.last_at = result, self.clock()
        return result

    def _read(self, path: Path, source: str, hint: str, st: os.stat_result, row: Any, result: Pass,
              deadline: Optional[float]) -> None:
        offset = row["offset"] if row is not None and st.st_size >= row["offset"] else 0
        state: Dict[str, Any] = {}
        if offset and row is not None:
            saved = self.store.value("SELECT state FROM files WHERE path = ?", (str(path),), "{}")
            try:
                state = json.loads(saved)
            except ValueError:
                state = {}
        parse = parsers.claude if source == "claude" else parsers.codex
        keys = CLAUDE_KEYS if source == "claude" else CODEX_KEYS
        result.files_read += 1
        finished = True
        with open(path, "rb") as fh:
            fh.seek(offset)
            tail = b""
            while True:
                chunk = fh.read(CHUNK)
                if not chunk:
                    break
                data = tail + chunk
                cut = data.rfind(b"\n")
                if cut < 0:
                    tail = data
                    continue
                body, tail = data[:cut + 1], data[cut + 1:]
                records = []
                for line in body.split(b"\n"):
                    if not line.strip() or not any(k in line for k in keys):
                        continue
                    if source == "claude" and b'"tool_result"' in line and b'"assistant"' not in line[:200]:
                        continue
                    result.lines += 1
                    try:
                        obj = json.loads(line)
                    except (ValueError, UnicodeDecodeError):
                        result.malformed += 1
                        continue
                    try:
                        records.extend(parse(obj, state, hint))
                    except (TypeError, ValueError, AttributeError):
                        result.malformed += 1
                offset += len(body)
                result.requests += self._save(records, st.st_mtime)
                if deadline is not None and time.monotonic() > deadline:
                    finished = False
                    break
        self.store.run(
            "INSERT INTO files (path, source, size, mtime, offset, state) VALUES (?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(path) DO UPDATE SET size = excluded.size, mtime = excluded.mtime, "
            "offset = excluded.offset, state = excluded.state",
            (str(path), source, st.st_size if finished else 0, st.st_mtime if finished else 0, offset,
             json.dumps(state)))
        if not finished:
            result.finished = False

    def _save(self, records: List[parsers.Record], fallback_ts: float) -> int:
        if not records:
            return 0
        count = self._insert(records, fallback_ts)
        if count:
            self.reprice()
        return count

    def _insert(self, records: List[parsers.Record], fallback_ts: float) -> int:
        count = 0
        with self.store.tx() as db:
            for kind, rec in records:
                ts = rec.get("ts") or fallback_ts
                if kind == "turn":
                    db.execute("INSERT OR IGNORE INTO turns (id, session, ts, prompt) VALUES (?, ?, ?, ?)",
                               (rec["id"], rec["session"], ts, rec["prompt"]))
                elif kind == "tool":
                    db.execute("INSERT OR IGNORE INTO tool_uses (id, turn, session, name, ts) VALUES (?, ?, ?, ?, ?)",
                               (rec["id"], rec["turn"], rec["session"], rec["name"], ts))
                elif kind == "msg":
                    tokens = rec["input"] + rec["output"] + rec["cache_read"] + rec["cache_5m"] + rec["cache_1h"]
                    if tokens <= 0:
                        continue
                    day, hour = local_day(ts)
                    db.execute(MSG_SQL, (rec["key"], rec["source"], rec["session"], rec["project"], rec["turn"], ts,
                                         day, hour, rec["model"], rec["input"], rec["output"], rec["cache_read"],
                                         rec["cache_5m"], rec["cache_1h"],
                                         rec["input"] + rec["cache_read"] + rec["cache_5m"] + rec["cache_1h"]))
                    count += 1
        return count

    def reprice(self, force: bool = False) -> int:
        table = self.prices()
        with self.store.tx() as db:
            if force or get_meta(self.store, "price_fingerprint") != table.fingerprint:
                db.execute("UPDATE messages SET priced = 0")
                set_meta(self.store, "price_fingerprint", table.fingerprint)
            models = [r[0] for r in db.execute("SELECT DISTINCT model FROM messages WHERE priced = 0")]
            if not models:
                return 0
            db.execute("UPDATE messages SET prompt = input + cache_read + cache_5m + cache_1h WHERE priced = 0")
            for model in models:
                price = table.find(model)
                if price is None:
                    db.execute("UPDATE messages SET priced = 1, cost = NULL, cost_in = NULL, cost_out = NULL, "
                               "cost_read = NULL, cost_write = NULL, saved = NULL, write_premium = NULL "
                               "WHERE model = ? AND priced = 0", (model,))
                    continue
                tiers = [("1 = 1", (), price.rates(False))]
                if price.long_above is not None:
                    tiers = [("prompt <= ?", (price.long_above,), price.rates(False)),
                             ("prompt > ?", (price.long_above,), price.rates(True))]
                for cond, extra, r in tiers:
                    db.execute(
                        "UPDATE messages SET priced = 1, "
                        "cost_in = input * ? / 1e6, cost_out = output * ? / 1e6, cost_read = cache_read * ? / 1e6, "
                        "cost_write = (cache_5m * ? + cache_1h * ?) / 1e6, "
                        "cost = (input * ? + output * ? + cache_read * ? + cache_5m * ? + cache_1h * ?) / 1e6, "
                        "saved = cache_read * ? / 1e6, write_premium = (cache_5m * ? + cache_1h * ?) / 1e6 "
                        f"WHERE model = ? AND priced = 0 AND {cond}",
                        (r.input, r.output, r.cache_read, r.write_5m, r.write_1h,
                         r.input, r.output, r.cache_read, r.write_5m, r.write_1h,
                         r.input - r.cache_read, r.write_5m - r.input, r.write_1h - r.input, model) + extra)
            return len(models)
