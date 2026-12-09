"""The running ledger: the price table (reloaded when its file changes),
the ingestor, the queries and the budgets, kept fresh by a background
thread and by a short bounded catch-up before each answer."""

import threading
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from kit import Store, ToolError

from .budgets import Budgets
from .ingest import Ingestor, Pass
from .ledger import Ledger
from .pricing import PriceTable

STALE = 30.0
CATCH_UP = 8.0


class Service:
    def __init__(self, store: Store, claude_dirs: List[Path], codex_dirs: List[Path], agi: Any,
                 price_file: str = "", clock: Callable[[], float] = time.time, refresh_minutes: float = 3.0,
                 spike_factor: float = 3.0, spike_min: float = 2.0):
        self.store = store
        self.clock = clock
        self.price_file = price_file
        self.refresh_minutes = max(0.5, refresh_minutes)
        self._prices: Optional[PriceTable] = None
        self._prices_mtime = -1.0
        self.price_error = ""
        self.ingestor = Ingestor(store, self.prices, claude_dirs, codex_dirs, clock)
        self.ledger = Ledger(store, self.prices, clock)
        self.budgets = Budgets(store, self.ledger, agi, clock, spike_factor, spike_min)
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None

    def prices(self) -> PriceTable:
        path = Path(self.price_file).expanduser() if self.price_file.strip() else None
        try:
            mtime = path.stat().st_mtime if path else 0.0
        except OSError:
            mtime = -2.0
        if self._prices is None or mtime != self._prices_mtime:
            try:
                self._prices = PriceTable.load(self.price_file)
                self.price_error = ""
            except ValueError as e:
                self.price_error = str(e)
                if self._prices is None:
                    self._prices = PriceTable.load("")
            self._prices_mtime = mtime
        return self._prices

    def refresh(self, budget: Optional[float] = CATCH_UP, force: bool = False) -> Optional[Pass]:
        if not force and self.clock() - self.ingestor.last_at < STALE:
            return None
        done = self.ingestor.run(budget, wait=False)
        if done is not None:
            self.budgets.check()
        return done

    def note(self) -> str:
        p = self.ingestor.progress
        if p.get("running"):
            return f"Still reading logs in the background ({p.get('done', 0)} of {p.get('total', 0)} files): numbers may grow."
        last = self.ingestor.last
        if last is not None and not last.finished:
            return "The first read of the logs is not finished yet: numbers may grow. Ask again in a minute."
        return ""

    def require_data(self) -> None:
        if self.store.value("SELECT 1 FROM messages LIMIT 1") is None:
            dirs = ", ".join(str(d) for d in self.ingestor.claude_dirs + self.ingestor.codex_dirs) or "none set"
            hint = self.note() or f"No agent usage found in {dirs}."
            raise ToolError(hint + " Check the claude_dir and codex_dir settings, then call get_status.")

    def start(self) -> None:
        if self._thread is not None:
            return
        self._thread = threading.Thread(target=self._loop, name="ledger-refresh", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                if self.ingestor.run(None, wait=True) is not None:
                    self.budgets.check()
            except Exception as e:
                print(f"token-ledger: background refresh failed: {type(e).__name__}: {e}", flush=True)
            self._stop.wait(self.refresh_minutes * 60)

    def status(self) -> Dict[str, Any]:
        s = self.store
        last = self.ingestor.last
        table = self.prices()
        return {
            "claude_dirs": [{"path": str(d), "exists": d.is_dir()} for d in self.ingestor.claude_dirs],
            "codex_dirs": [{"path": str(d), "exists": d.is_dir()} for d in self.ingestor.codex_dirs],
            "files": s.value("SELECT COUNT(*) FROM files", (), 0),
            "requests": s.value("SELECT COUNT(*) FROM messages", (), 0),
            "sessions": s.value("SELECT COUNT(DISTINCT session) FROM messages", (), 0),
            "first": s.value("SELECT MIN(ts) FROM messages"), "last": s.value("SELECT MAX(ts) FROM messages"),
            "by_source": [dict(r) for r in s.rows("SELECT source, COUNT(*) AS requests FROM messages GROUP BY source")],
            "unpriced_models": [r[0] for r in s.rows("SELECT DISTINCT model FROM messages WHERE cost IS NULL")],
            "price_file": table.source, "price_models": len(table.models), "price_error": self.price_error,
            "last_ingest": self.ingestor.last_at or None,
            "last_pass": None if last is None else {"files_seen": last.files_seen, "files_read": last.files_read,
                                                     "lines": last.lines, "malformed": last.malformed,
                                                     "requests": last.requests, "finished": last.finished,
                                                     "errors": last.errors[:5]},
            "progress": dict(self.ingestor.progress), "refresh_minutes": self.refresh_minutes,
        }
