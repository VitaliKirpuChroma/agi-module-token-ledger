"""Token Ledger: the composition root. build(cfg) wires the store, the price
table, the ingestor, the tools and the page; serve() runs it."""

import time
from pathlib import Path
from typing import Any, Callable, Optional

from kit import App, Config, HttpAgi, ToolRegistry, serve

from app.db import open_store
from app.ingest import split_dirs
from app.routes import mount
from app.service import Service
from app.tools import all_tools

INSTRUCTIONS = ("Token Ledger reads Claude Code and Codex logs on this PC and answers what they cost (API-equivalent "
                "list prices), where and when. Start with get_usage or get_burn_rate; list_sessions then show_session "
                "to dig in; find_insights for savings; create_wrapped for a shareable card.")


def build(cfg: Config, agi: Any = None, clock: Callable[[], float] = time.time, background: bool = True,
          service: Optional[Service] = None) -> App:
    svc = service or Service(
        open_store(cfg.data_path("ledger.db")),
        split_dirs(cfg.setting("claude_dir", "~/.claude/projects")),
        split_dirs(cfg.setting("codex_dir", "~/.codex/sessions")),
        agi if agi is not None else HttpAgi(cfg.agi_url, cfg.key),
        price_file=cfg.setting("price_file"), clock=clock,
        refresh_minutes=cfg.number("refresh_minutes", 3.0),
        spike_factor=cfg.number("spike_factor", 3.0), spike_min=cfg.number("spike_min_usd", 2.0))
    app = App(cfg, ToolRegistry(all_tools(svc, cfg.out_dir)), instructions=INSTRUCTIONS)
    app.page(Path(__file__).resolve().parent / "ui", subtitle="What your coding agents cost, where and when")
    mount(app, svc, cfg.out_dir)
    app.ledger = svc
    if background:
        svc.start()
    return app


if __name__ == "__main__":
    serve(build(Config.from_env()))
