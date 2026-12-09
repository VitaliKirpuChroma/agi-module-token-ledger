"""Budgets and alerts: daily and monthly limits in USD, checked after each
ingest; budget_warning at 80%, budget_exceeded at 100% and spend_spike
for an unusual hour, each sent once for its period."""

import datetime
import time
from typing import Any, Callable, Dict, List, Optional

from kit import Store, ToolError

from . import fmt
from .ledger import Ledger
from .periods import resolve

PERIODS = ("daily", "monthly")
WARN_AT = 0.8


class Budgets:
    def __init__(self, store: Store, ledger: Ledger, agi: Any, clock: Callable[[], float] = time.time,
                 spike_factor: float = 3.0, spike_min: float = 2.0):
        self.store = store
        self.ledger = ledger
        self.agi = agi
        self.clock = clock
        self.spike_factor = spike_factor
        self.spike_min = spike_min

    def set(self, period: str, amount: float) -> Optional[float]:
        if period not in PERIODS:
            raise ToolError(f"A budget is daily or monthly (got '{period}').")
        if amount < 0:
            raise ToolError("A budget cannot be negative; 0 removes it.")
        old = self.store.value("SELECT amount FROM budgets WHERE period = ?", (period,))
        if amount == 0:
            self.store.run("DELETE FROM budgets WHERE period = ?", (period,))
        else:
            self.store.run("INSERT INTO budgets (period, amount) VALUES (?, ?) "
                           "ON CONFLICT(period) DO UPDATE SET amount = excluded.amount", (period, float(amount)))
        return old

    def status(self) -> List[Dict[str, Any]]:
        now = self.clock()
        out = []
        amounts = {r["period"]: r["amount"] for r in self.store.rows("SELECT period, amount FROM budgets")}
        burn = self.ledger.burn()
        for period in PERIODS:
            window = resolve("today" if period == "daily" else "month", now=now)
            spent = self.ledger.totals(window)["cost"]
            amount = amounts.get(period)
            projected = burn["today_projected"] if period == "daily" else burn["month_projected"]
            share = spent / amount if amount else 0.0
            state = "none" if not amount else "exceeded" if share >= 1 else "warning" if share >= WARN_AT else "ok"
            out.append({"period": period, "amount": amount, "spent": spent, "share": share, "state": state,
                        "projected": projected, "key": self._key(period, now)})
        return out

    @staticmethod
    def _key(period: str, now: float) -> str:
        day = datetime.datetime.fromtimestamp(now)
        return f"{period}:{day:%Y-%m-%d}" if period == "daily" else f"{period}:{day:%Y-%m}"

    def _once(self, key: str) -> bool:
        cur = self.store.run("INSERT OR IGNORE INTO alerts (key, ts) VALUES (?, ?)", (key, self.clock()))
        return cur.rowcount > 0

    def check(self) -> List[str]:
        sent: List[str] = []
        for b in self.status():
            if not b["amount"]:
                continue
            label = "Today" if b["period"] == "daily" else "This month"
            text = f"{label}: {fmt.usd(b['spent'])} of the {fmt.usd(b['amount'])} {b['period']} budget ({b['share']:.0%})."
            if b["share"] >= 1 and self._once("exceeded:" + b["key"]):
                self._once("warning:" + b["key"])
                self.agi.event("budget_exceeded", text, key=b["period"], name=f"{b['period']} budget", notify=True)
                sent.append("budget_exceeded")
            elif b["share"] >= WARN_AT and self._once("warning:" + b["key"]):
                self.agi.event("budget_warning", text, key=b["period"], name=f"{b['period']} budget")
                sent.append("budget_warning")
        spike = self.spike()
        if spike and self._once(f"spike:{int(self.clock() // 3600)}"):
            self.agi.event("spend_spike", spike, key="hour")
            sent.append("spend_spike")
        return sent

    def spike(self) -> str:
        now = self.clock()
        last = self.store.value("SELECT SUM(cost) FROM messages WHERE ts >= ? AND ts <= ?", (now - 3600, now + 60), 0.0)
        if last < self.spike_min:
            return ""
        usual, hours = self.ledger.hourly_baseline(now)
        if hours < 5 or last < self.spike_factor * usual:
            return ""
        top = self.store.one("SELECT model, SUM(cost) AS c FROM messages WHERE ts >= ? AND ts <= ? GROUP BY model "
                             "ORDER BY c DESC LIMIT 1", (now - 3600, now + 60))
        return (f"The last hour cost {fmt.usd(last)}, {last / usual:.1f}x a usual active hour ({fmt.usd(usual)}); "
                f"most of it on {top['model'] if top else 'unknown'}.")
