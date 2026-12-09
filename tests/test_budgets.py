"""Tests for budgets, their events (sent once per period), the spend spike
and the burn rate."""

import datetime
import json

from tests.helpers import NOW, Base


def write_requests(folder, items, name="44444444-dddd-4ddd-8ddd-dddddddddddd"):
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{name}.jsonl"
    with open(path, "a", encoding="utf-8") as fh:
        for i, (ts, input_tokens) in enumerate(items):
            stamp = datetime.datetime.fromtimestamp(ts, datetime.timezone.utc).isoformat().replace("+00:00", "Z")
            fh.write(json.dumps({"type": "assistant", "sessionId": name, "requestId": f"r{ts}-{i}", "cwd": "/w/budget",
                                 "timestamp": stamp, "message": {"id": f"m{ts}-{i}", "model": "claude-sonnet-5-5",
                                                                 "usage": {"input_tokens": input_tokens, "output_tokens": 0}}}) + "\n")
    return path


class BudgetTest(Base):
    def setUp(self):
        super().setUp()
        items = [(NOW - k * 3 * 3600, 50_000) for k in range(1, 8)] + [(NOW - 600, 3_000_000)]
        write_requests(self.claude / "proj-budget", items)
        self.ingest()

    def spent_today(self):
        return {b["period"]: b for b in self.svc.budgets.status()}["daily"]["spent"]

    def test_warning_then_exceeded_once_each(self):
        spent = self.spent_today()
        self.assertGreaterEqual(spent, 6.0)
        self.svc.budgets.set("daily", spent / 0.85)
        self.assertIn("budget_warning", self.svc.budgets.check())
        self.assertNotIn("budget_warning", self.svc.budgets.check())
        self.svc.budgets.set("daily", spent / 1.2)
        self.assertIn("budget_exceeded", self.svc.budgets.check())
        self.assertNotIn("budget_exceeded", self.svc.budgets.check())
        types = self.agi.types()
        self.assertEqual(types.count("budget_warning"), 1)
        self.assertEqual(types.count("budget_exceeded"), 1)
        exceeded = [e for e in self.agi.events if e["type"] == "budget_exceeded"][0]
        self.assertEqual(exceeded["key"], "daily")
        self.assertTrue(exceeded["notify"])

    def test_monthly_and_removal(self):
        self.svc.budgets.set("monthly", 1.0)
        self.assertIn("budget_exceeded", self.svc.budgets.check())
        self.svc.budgets.set("monthly", 0)
        self.assertIsNone({b["period"]: b for b in self.svc.budgets.status()}["monthly"]["amount"])

    def test_spike(self):
        text = self.svc.budgets.spike()
        self.assertIn("claude-sonnet-5-5", text)
        self.assertIn("spend_spike", self.svc.budgets.check())
        self.assertNotIn("spend_spike", self.svc.budgets.check())

    def test_no_spike_when_quiet(self):
        self.clock.now = NOW + 4 * 3600
        self.assertEqual(self.svc.budgets.spike(), "")

    def test_burn(self):
        b = self.svc.ledger.burn()
        self.assertIsNotNone(b["block"])
        self.assertAlmostEqual(b["last_hour"], 6.0)
        self.assertGreater(b["block"]["resets"], NOW)
        self.assertGreaterEqual(b["today_projected"], b["today"])
        self.assertGreaterEqual(b["month_projected"], b["month"])
        self.clock.now = NOW + 6 * 3600
        self.assertIsNone(self.svc.ledger.burn()["block"])
