"""Shared test setup: copies the fixture logs into a temp folder and builds
the module on them with a fixed clock and a recording AGI."""

import shutil
import tempfile
import unittest
from pathlib import Path

import main
from app.parsers import parse_time
from kit import RecordingAgi
from kit.testing import Client, config

HERE = Path(__file__).resolve().parent.parent
FIXTURES = Path(__file__).resolve().parent / "fixtures"
NOW = parse_time("2026-12-03T12:00:00Z")

COST_A = (100 * 4 + 200 * 20 + 2000 * 0.20 + 400 * 5 + 600 * 8) / 1e6
COST_B = (10 * 3 + 20 * 15 + 100000 * 0.30) / 1e6
COST_D = (50000 * 0.50 + 1000 * 2.50 + 60000 * 0.01) / 1e6
COST_E = (1000 * 10 + 1000 * 50 + 1000 * 1.00 + 1000 * 12.5) / 1e6
TOTAL = COST_A + COST_B + COST_D + COST_E


class Clock:
    def __init__(self, now: float = NOW):
        self.now = now

    def __call__(self) -> float:
        return self.now


class Base(unittest.TestCase):
    settings: dict = {}

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.logs = self.tmp / "logs"
        shutil.copytree(FIXTURES, self.logs)
        self.claude = self.logs / "claude"
        self.codex = self.logs / "codex"
        self.clock = Clock()
        self.agi = RecordingAgi()
        cfg = config(self.tmp, HERE, claude_dir=str(self.claude), codex_dir=str(self.codex), **self.settings)
        self.app = main.build(cfg, agi=self.agi, clock=self.clock, background=False)
        self.svc = self.app.ledger
        self.c = Client(self.app)

    def ingest(self):
        return self.svc.ingestor.run(None)

    def tearDown(self):
        self.svc.store.close()
        self._tmp.cleanup()
