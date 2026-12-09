"""Tests for the price table: id matching, cache tiers, the long-prompt tier,
unknown models and an override file; and the periods."""

import json
import tempfile
import unittest
from pathlib import Path

from app.periods import resolve
from app.pricing import PriceTable, normalize
from kit import ToolError
from tests.helpers import NOW


class Matching(unittest.TestCase):
    def setUp(self):
        self.table = PriceTable.load()

    def test_normalize(self):
        self.assertEqual(normalize("claude-sonnet-4-6[1m]"), "claude-sonnet-4-6")
        self.assertEqual(normalize("claude-haiku-4-5-20251001"), "claude-haiku-4-5")
        self.assertEqual(normalize("us.anthropic.claude-opus-4-7-v1:0"), "claude-opus-4-7")
        self.assertEqual(normalize("Claude-Opus-5-5"), "claude-opus-5-5")

    def test_longest_prefix_wins(self):
        self.assertEqual(self.table.find("claude-fable-5-1").key, "claude-fable-5-1")
        self.assertEqual(self.table.find("claude-fable-5").cache_read, 1.00)
        self.assertEqual(self.table.find("claude-fable-5-1").cache_read, 0.25)
        self.assertEqual(self.table.find("claude-opus-5-5-20261120").key, "claude-opus-5-5")
        self.assertEqual(self.table.find("claude-opus-5").input, 5)
        self.assertEqual(self.table.find("claude-mythos-5-2").output, 40)

    def test_unknown_is_unpriced(self):
        self.assertIsNone(self.table.find("claude-unknown-9"))
        self.assertIsNone(self.table.find("gpt-5.6-luna"))
        self.assertIsNone(self.table.cost("claude-opus-55", 10, 10))
        self.assertIsNone(self.table.find(""))


class Math(unittest.TestCase):
    def setUp(self):
        self.table = PriceTable.load()

    def test_cache_tiers(self):
        c = self.table.cost("claude-opus-5-5", 1_000_000, 1_000_000, 1_000_000, 1_000_000, 1_000_000)
        self.assertAlmostEqual(c["input"], 4)
        self.assertAlmostEqual(c["output"], 20)
        self.assertAlmostEqual(c["cache_read"], 0.20)
        self.assertAlmostEqual(c["cache_write"], 4 * 1.25 + 4 * 2.0)
        self.assertAlmostEqual(c["total"], 4 + 20 + 0.2 + 5 + 8)
        self.assertAlmostEqual(c["saved"], 3.8)
        self.assertAlmostEqual(c["write_premium"], 1 + 4)

    def test_sonnet_and_haiku(self):
        self.assertAlmostEqual(self.table.cost("claude-sonnet-5", 0, 0, 1_000_000)["total"], 0.20)
        self.assertAlmostEqual(self.table.cost("claude-sonnet-5-5", 0, 0, 1_000_000)["total"], 0.10)
        self.assertAlmostEqual(self.table.cost("claude-haiku-4-5", 1_000_000, 1_000_000)["total"], 6)

    def test_haiku_long_prompt_tier(self):
        short = self.table.cost("claude-haiku-5-5", 100_000, 1_000_000)
        self.assertAlmostEqual(short["input"], 0.01)
        self.assertAlmostEqual(short["output"], 0.50)
        long = self.table.cost("claude-haiku-5-5", 100_001, 1_000_000)
        self.assertAlmostEqual(long["output"], 2.50)
        self.assertAlmostEqual(long["input"], 100_001 * 0.50 / 1e6)
        mixed = self.table.cost("claude-haiku-5-5", 50_000, 0, 60_000, 0, 0)
        self.assertAlmostEqual(mixed["cache_read"], 60_000 * 0.01 / 1e6)
        self.assertAlmostEqual(mixed["input"], 50_000 * 0.50 / 1e6)

    def test_override_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "prices.json"
            path.write_text(json.dumps({"models": {"gpt-5.6": {"input": 1, "output": 8}}}), encoding="utf-8")
            table = PriceTable.load(str(path))
            self.assertAlmostEqual(table.cost("gpt-5.6-luna", 1_000_000, 0, 1_000_000)["total"], 2)
            self.assertIsNone(table.find("claude-opus-5-5"))
            path.write_text("{nope", encoding="utf-8")
            with self.assertRaises(ValueError):
                PriceTable.load(str(path))
        with self.assertRaises(ValueError):
            PriceTable({"models": {"x": {"input": 1}}})


class Periods(unittest.TestCase):
    def test_named(self):
        week = resolve("week", now=NOW)
        self.assertLess(week.start, NOW)
        self.assertGreater(week.end, NOW)
        self.assertEqual(round((NOW - resolve("today", now=NOW).start) / 3600) < 24, True)
        self.assertEqual(resolve("all", now=NOW).start, 0)
        last = resolve("last_month", now=NOW)
        self.assertEqual(last.first_day.isoformat(), "2026-11-01")
        self.assertEqual(last.last_day.isoformat(), "2026-11-30")

    def test_range_and_errors(self):
        w = resolve(start="2026-12-01", end="2026-12-02", now=NOW)
        self.assertEqual(w.first_day.isoformat(), "2026-12-01")
        self.assertEqual(w.last_day.isoformat(), "2026-12-02")
        with self.assertRaises(ToolError):
            resolve(start="2026-12-05", end="2026-12-01", now=NOW)
        with self.assertRaises(ToolError):
            resolve("fortnight", now=NOW)
        with self.assertRaises(ToolError):
            resolve(start="12/01/2026", now=NOW)


if __name__ == "__main__":
    unittest.main()
