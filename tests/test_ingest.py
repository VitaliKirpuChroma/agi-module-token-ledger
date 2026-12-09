"""Tests for ingest: both log formats, duplicates, unknown models, bad
lines, pricing in the store, and reading only what was added."""

import json
import os

from app.ingest import local_day
from app.parsers import parse_time
from tests.helpers import COST_A, COST_B, COST_D, COST_E, TOTAL, Base


class Ingest(Base):
    def test_reads_both_formats_and_dedupes(self):
        p = self.ingest()
        self.assertEqual(p.files_seen, 3)
        self.assertEqual(p.malformed, 2)
        s = self.svc.store
        self.assertEqual(s.value("SELECT COUNT(*) FROM messages"), 7)
        self.assertEqual(s.value("SELECT COUNT(*) FROM messages WHERE source = 'codex'"), 2)
        a = s.one("SELECT * FROM messages WHERE key = 'claude:msg_A:req_1'")
        self.assertEqual((a["output"], a["cache_5m"], a["cache_1h"], a["cache_read"]), (200, 400, 600, 2000))
        self.assertEqual(a["project"], "C:\\work\\webapp")
        self.assertEqual(a["day"], local_day(parse_time("2026-12-01T10:00:05Z"))[0])
        self.assertEqual(s.value("SELECT COUNT(*) FROM tool_uses"), 4)
        self.assertEqual(s.value("SELECT COUNT(*) FROM turns"), 4)
        self.assertEqual(s.value("SELECT prompt FROM turns WHERE id = 'u2'"), "/review review")
        self.assertIsNone(s.value("SELECT key FROM messages WHERE model = '<synthetic>'"))

    def test_costs_in_the_store(self):
        self.ingest()
        s = self.svc.store
        cost = lambda key: s.value("SELECT cost FROM messages WHERE key = ?", (key,))
        self.assertAlmostEqual(cost("claude:msg_A:req_1"), COST_A)
        self.assertAlmostEqual(cost("claude:msg_B:req_2"), COST_B)
        self.assertAlmostEqual(cost("claude:msg_D:req_4"), COST_D)
        self.assertAlmostEqual(cost("claude:msg_E:req_9"), COST_E)
        self.assertIsNone(cost("claude:msg_C:req_3"))
        self.assertAlmostEqual(s.value("SELECT SUM(cost) FROM messages"), TOTAL)
        self.assertEqual(s.value("SELECT COUNT(*) FROM messages WHERE cost IS NULL"), 3)

    def test_codex_tokens(self):
        self.ingest()
        rows = self.svc.store.rows("SELECT input, output, cache_read, model, turn, project FROM messages "
                                   "WHERE source = 'codex' ORDER BY ts")
        self.assertEqual([(r["input"], r["output"], r["cache_read"]) for r in rows], [(1000, 300, 200), (200, 100, 800)])
        self.assertEqual(rows[0]["model"], "gpt-5.6-luna")
        self.assertEqual(rows[0]["project"], "/home/ada/work/cli")
        self.assertTrue(rows[0]["turn"].startswith("codex:"))

    def test_incremental(self):
        self.ingest()
        again = self.ingest()
        self.assertEqual(again.files_read, 0)
        path = next(self.claude.rglob("2222*.jsonl"))
        line = {"type": "assistant", "sessionId": "22222222-bbbb-4bbb-8bbb-bbbbbbbbbbbb", "requestId": "req_10",
                "timestamp": "2026-12-02T09:05:00Z",
                "message": {"id": "msg_F", "model": "claude-sonnet-5-5", "usage": {"input_tokens": 1000000, "output_tokens": 0}}}
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(line))
        st = path.stat()
        os.utime(path, (st.st_atime, st.st_mtime + 5))
        partial = self.ingest()
        self.assertEqual(partial.files_read, 1)
        self.assertEqual(partial.requests, 0)
        with open(path, "a", encoding="utf-8") as fh:
            fh.write("\n")
        os.utime(path, (st.st_atime, st.st_mtime + 10))
        done = self.ingest()
        self.assertEqual(done.requests, 1)
        self.assertEqual(done.lines, 1)
        self.assertAlmostEqual(self.svc.store.value("SELECT cost FROM messages WHERE key = 'claude:msg_F:req_10'"), 2.0)
        self.assertEqual(self.svc.store.value("SELECT COUNT(*) FROM messages"), 8)

    def test_rewritten_file_is_read_again(self):
        self.ingest()
        path = next(self.claude.rglob("2222*.jsonl"))
        first = path.read_text(encoding="utf-8").splitlines()[0]
        path.write_text(first + "\n", encoding="utf-8")
        again = self.ingest()
        self.assertEqual(again.files_read, 1)
        self.assertEqual(self.svc.store.value("SELECT COUNT(*) FROM messages"), 7)

    def test_price_change_reprices(self):
        self.ingest()
        custom = self.tmp / "prices.json"
        custom.write_text(json.dumps({"models": {"gpt-5.6": {"input": 1, "output": 10, "cache_read": 0.1}}}), encoding="utf-8")
        self.svc.price_file = str(custom)
        self.svc.ingestor.reprice()
        expected = (1000 * 1 + 300 * 10 + 200 * 0.1 + 200 * 1 + 100 * 10 + 800 * 0.1) / 1e6
        self.assertAlmostEqual(self.svc.store.value("SELECT SUM(cost) FROM messages"), expected)

    def test_rows_are_priced_as_they_land(self):
        rec = {"key": "claude:x:y", "source": "claude", "session": "s", "project": "/p", "turn": None, "ts": 1.7e9,
               "model": "claude-opus-5-5", "input": 1_000_000, "output": 0, "cache_read": 0, "cache_5m": 0, "cache_1h": 0}
        self.assertEqual(self.svc.ingestor._save([("msg", rec)], 0), 1)
        self.assertAlmostEqual(self.svc.store.value("SELECT cost FROM messages WHERE key = 'claude:x:y'"), 4.0)

    def test_missing_folders(self):
        self.svc.ingestor.claude_dirs = [self.tmp / "nope"]
        self.svc.ingestor.codex_dirs = []
        p = self.ingest()
        self.assertEqual(p.files_seen, 0)
