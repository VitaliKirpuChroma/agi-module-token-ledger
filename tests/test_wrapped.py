"""Tests for the Agent Wrapped stats and card: well-formed SVG, escaping,
the numbers on it, and a tokens-only card when nothing is priced."""

import xml.etree.ElementTree as ET

from app import wrapped
from app.periods import resolve
from tests.helpers import NOW, TOTAL, Base

SVG = "{http://www.w3.org/2000/svg}"


class WrappedTest(Base):
    def setUp(self):
        super().setUp()
        self.ingest()
        self.window = resolve("all", now=NOW)

    def texts(self, svg):
        root = ET.fromstring(svg)
        self.assertEqual(root.tag, SVG + "svg")
        self.assertEqual(root.get("width"), "1080")
        return " ".join("".join(t.itertext()) for t in root.iter(SVG + "text"))

    def test_stats(self):
        s = wrapped.stats(self.svc.ledger, self.window)
        self.assertAlmostEqual(s["cost"], TOTAL)
        self.assertEqual(s["sessions"], 3)
        self.assertEqual(s["top_model"], "Fable 5")
        self.assertEqual(s["top_project"], "api")
        self.assertEqual(s["streak"], 3)
        self.assertEqual(s["active_days"], 3)
        self.assertGreater(s["longest"], 0)
        self.assertEqual(len(s["series"]), 3)

    def test_svg_is_well_formed_and_escaped(self):
        s = wrapped.stats(self.svc.ledger, self.window)
        svg = wrapped.render(s, 'Ada <&> "Lovelace"')
        text = self.texts(svg)
        self.assertIn("AGENT WRAPPED", text)
        self.assertIn("$0.14", text)
        self.assertIn('Ada <&> "Lovelace"', text)
        self.assertIn("Fable 5", text)
        self.assertNotIn("http", svg.replace("http://www.w3.org/2000/svg", ""))

    def test_tokens_only_card(self):
        s = wrapped.stats(self.svc.ledger, resolve(start="2026-12-03", end="2026-12-03", now=NOW))
        self.assertFalse(s["priced"])
        text = self.texts(wrapped.render(s))
        self.assertIn("You used", text)
        self.assertIn("TOKENS PER DAY", text)

    def test_empty_period_still_renders(self):
        s = wrapped.stats(self.svc.ledger, resolve(start="2026-01-01", end="2026-01-02", now=NOW))
        self.assertEqual(s["requests"], 0)
        self.texts(wrapped.render(s))

    def test_pretty_model(self):
        self.assertEqual(wrapped.pretty_model("claude-opus-5-5-20261120"), "Opus 5.5")
        self.assertEqual(wrapped.pretty_model("gpt-5.6-luna"), "gpt-5.6-luna")
