"""Tests for every tool over MCP (an answer and a bad input each), the tool
checks, and the page with its routes."""

import json
import xml.etree.ElementTree as ET
from pathlib import Path

from kit.testing import tool_problems
from tests.helpers import Base


class Tools(Base):
    def setUp(self):
        super().setUp()
        self.ingest()

    def test_tool_checks(self):
        self.assertEqual(tool_problems(self.app), [])
        names = [t["name"] for t in self.c.rpc("tools/list")["tools"]]
        self.assertEqual(len(names), 9)
        self.assertTrue(6 <= len(names) <= 12)

    def test_get_usage(self):
        text = self.c.text("get_usage", {"period": "all", "group_by": "model"})
        self.assertIn("$0.14 API-equivalent", text)
        self.assertIn("claude-fable-5", text)
        self.assertIn("Unpriced:", text)
        self.assertIn("claude-unknown-9", text)
        by_day = self.c.text("get_usage", {"from": "2026-12-01", "to": "2026-12-03", "source": "claude"})
        self.assertIn("5 requests in 2 sessions", by_day)
        self.assertNotIn("gpt-5.6-luna", by_day)
        self.assertIn("'group_by' must be one of", self.c.error("get_usage", {"group_by": "week"}))
        self.assertIn("'from' does not look right", self.c.error("get_usage", {"from": "yesterday"}))

    def test_list_and_show_session(self):
        text = self.c.text("list_sessions", {"period": "all"})
        self.assertIn("3 sessions", text)
        self.assertIn("22222222", text)
        self.assertIn("show_session", text)
        detail = self.c.text("show_session", {"id": "11111111"})
        self.assertIn("webapp", detail)
        self.assertIn("Fix the login bug", detail)
        self.assertIn("Most tool-heavy prompts", detail)
        self.assertIn("Bash 1", detail)
        self.assertIn("No session starts with", self.c.error("show_session", {"id": "ffffffff"}))
        self.assertIn("at least the first 4", self.c.error("show_session", {"id": "1"}))
        self.assertIn("'id' is required", self.c.error("show_session", {}))
        self.assertIn("api", self.c.text("list_sessions", {"period": "all", "project": "api"}))

    def test_burn_and_insights(self):
        self.assertIn("5-hour window", self.c.text("get_burn_rate"))
        text = self.c.text("find_insights", {"period": "all"})
        self.assertIn("Model mix", text)
        self.assertIn("Suggestions", text)
        self.assertIn("unpriced", text)
        self.assertIn("is not a parameter", self.c.error("get_burn_rate", {"window": 5}))
        self.assertIn("must be one of", self.c.error("find_insights", {"period": "decade"}))

    def test_budgets_tools(self):
        self.assertIn("No budgets set", self.c.text("get_budgets"))
        self.assertIn("daily budget is $20.00", self.c.text("set_budget", {"period": "daily", "amount_usd": 20}))
        self.assertIn("$20.00", self.c.text("get_budgets"))
        self.assertIn("removed", self.c.text("set_budget", {"period": "daily", "amount_usd": 0}))
        self.assertIn("at least 0", self.c.error("set_budget", {"period": "daily", "amount_usd": -5}))
        self.assertIn("must be one of", self.c.error("set_budget", {"period": "weekly", "amount_usd": 5}))

    def test_create_wrapped(self):
        result = self.c.call("create_wrapped", {"period": "all", "name": "@ada"})
        self.assertFalse(result.get("isError"), result)
        text = result["content"][0]["text"]
        self.assertIn("Agent Wrapped for All time", text)
        files = list((self.tmp / "work").rglob("agent-wrapped-*.svg"))
        self.assertEqual(len(files), 1)
        ET.fromstring(files[0].read_text(encoding="utf-8"))
        self.assertIn("no agent usage", self.c.error("create_wrapped", {"from": "2020-01-01", "to": "2020-01-02"}))

    def test_status(self):
        text = self.c.text("get_status")
        self.assertIn("7 requests in 3 sessions", text)
        self.assertIn("2 unreadable lines", text)
        self.assertIn("Nothing is uploaded", text)
        self.assertIn("is not a parameter", self.c.error("get_status", {"verbose": True}))


class EmptyLedger(Base):
    def test_tools_say_what_to_do(self):
        self.svc.ingestor.claude_dirs = [self.tmp / "none"]
        self.svc.ingestor.codex_dirs = []
        text = self.c.error("get_usage")
        self.assertIn("claude_dir", text)
        self.assertIn("0 requests", self.c.text("get_status"))
        self.assertTrue(self.c.get("api/summary")["empty"])


class Page(Base):
    def setUp(self):
        super().setUp()
        self.ingest()

    def test_index_and_assets(self):
        page = self.c.request("GET", "/ui/").body.decode()
        self.assertIn('src="static/app.js"', page)
        self.assertIn('href="static/app.css"', page)
        for path in ("/ui/static/app.js", "/ui/static/app.css", "/ui/kit/kit.js"):
            self.assertEqual(self.c.request("GET", path).status, 200, path)
        self.assertEqual(self.c.request("GET", "/ui/api/summary", key=None).status, 401)

    def test_routes(self):
        s = self.c.get("api/summary", period="all")
        self.assertFalse(s["empty"])
        self.assertAlmostEqual(s["totals"]["cost"], 0.14353, places=5)
        self.assertEqual(len(s["daily"]), 3)
        self.assertTrue(s["models"])
        sessions = self.c.get("api/sessions", period="all")
        self.assertEqual(sessions["total"], 3)
        one = self.c.get("api/session/" + sessions["sessions"][0]["session"][:8])
        self.assertIn("turns", one)
        b = self.c.post("api/budgets", {"daily": 5, "monthly": 100})
        self.assertEqual({x["period"]: x["amount"] for x in b["budgets"]}, {"daily": 5.0, "monthly": 100.0})
        card = self.c.get("api/wrapped", period="all", name="Ada")
        ET.fromstring(card["svg"])
        saved = self.c.post("api/wrapped/save", {"period": "all"})
        self.assertTrue(Path(saved["path"]).is_file())
        self.assertIn("status", self.c.post("api/refresh"))
        self.assertEqual(self.c.get("api/status")["requests"], 7)
        bad = self.c.request("GET", "/ui/api/summary", query={"period": "decade"})
        self.assertEqual(bad.status, 400)
        self.assertIn("Unknown period", json.loads(bad.body)["error"])
        self.assertEqual(self.c.request("POST", "/ui/api/budgets", json_body={"daily": "lots"}).status, 400)
