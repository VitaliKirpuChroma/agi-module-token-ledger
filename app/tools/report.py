"""Tools that tell the story: insights with savings suggestions, the Agent
Wrapped card, and the ledger's own status."""

import datetime
import re

from kit import Result, Tool, obj, string
from kit.text import table

from .. import fmt, wrapped
from ..service import Service
from .common import note, period_params, window


class FindInsights(Tool):
    name = "find_insights"
    title = "Insights and savings"
    description = ("Find where the money goes in a period: cache hit rate, cache write cost against what cached reads "
                   "saved, model mix, most expensive projects, busiest hours, and concrete suggestions (like expensive "
                   "models on short sessions, with what a cheaper model would have cost).")
    input_schema = obj(period_params("month"))
    read_only = True

    def __init__(self, svc: Service):
        self.svc = svc

    def run(self, args, ctx):
        w = window(self.svc, args)
        got = self.svc.ledger.insights(w)
        tot, cache = got["totals"], got["cache"]
        total = tot["cost"] or 1e-12
        models = [{"model": m["key"] or "(none)", "share": fmt.pct(m["cost"], total), "usd": fmt.usd(m["cost"]),
                   "tok": fmt.tokens(m["tokens"])} for m in got["models"][:6]]
        projects = [{"project": fmt.project(p["key"]), "usd": fmt.usd(p["cost"]), "share": fmt.pct(p["cost"], total)}
                    for p in got["projects"]]
        peak = sorted(got["hours"], key=lambda h: -h["cost"])[:3]
        text = "\n".join(filter(None, [
            f"{w.label}: {fmt.usd(tot['cost'])} over {fmt.tokens(tot['tokens'])} tokens in {tot['sessions']} sessions.",
            f"Cache: {cache['hit_rate']:.0%} of prompt tokens read from cache; reads saved {fmt.usd(cache['saved'])}; "
            f"writes cost {fmt.usd(cache['write_cost'])} ({fmt.usd(cache['premium'])} above plain input).",
            "Model mix:", table(models, [("model", "model"), ("share", "share"), ("usd", "cost"), ("tok", "tokens")]),
            "Top projects:", table(projects, [("project", "project"), ("usd", "cost"), ("share", "share")]),
            "Busiest hours: " + ", ".join(f"{h['hour']:02d}:00 {fmt.usd(h['cost'])}" for h in peak if h["cost"]) if tot["cost"] else "",
            "Suggestions:" if got["tips"] else "",
            "\n".join("- " + t for t in got["tips"]),
        ]))
        return Result(note(self.svc, text), data={"totals": tot, "cache": cache, "tips": got["tips"],
                                                  "models": got["models"], "projects": got["projects"],
                                                  "hours": got["hours"]})


class CreateWrapped(Tool):
    name = "create_wrapped"
    title = "Agent Wrapped card"
    description = ("Create an Agent Wrapped card for a period: a shareable 1080x1350 SVG with total spend, tokens, top "
                   "model and project, longest session, busiest day, streak, cache savings and a daily chart. Saves it "
                   "to the work folder and gives back the path; the module's page exports it as PNG.")
    input_schema = obj({
        **period_params("month"),
        "name": string("A name or handle to show on the card, like @ada. Leave out for none.", max_length=40),
    })

    def __init__(self, svc: Service, out_dir):
        self.svc = svc
        self.out_dir = out_dir

    def run(self, args, ctx):
        w = window(self.svc, args)
        s = wrapped.stats(self.svc.ledger, w)
        if not s["requests"]:
            return Result(f"{w.label}: no agent usage to wrap. Try a longer period, like period=all.", is_error=True)
        svg = wrapped.render(s, args.get("name", ""))
        slug = re.sub(r"[^a-z0-9]+", "-", w.label.lower()).strip("-") or "period"
        path = self.out_dir() / f"agent-wrapped-{slug}-{datetime.date.today():%Y%m%d}.svg"
        path.write_text(svg, encoding="utf-8")
        headline = fmt.usd(s["cost"]) if s["priced"] else f"{fmt.tokens(s['tokens'])} tokens"
        text = (f"Agent Wrapped for {w.label}: {headline}, top model {s['top_model']}, top project {s['top_project']}, "
                f"{s['streak']}-day streak. Saved to {path}. Open the module's page, Wrapped tab, to download it as PNG.")
        return Result(text, data={k: v for k, v in s.items() if k != "series"}, files=[str(path)])


class GetStatus(Tool):
    name = "get_status"
    title = "Ledger status"
    description = ("Get the ledger's status: the log folders and whether they exist, files and requests read, the "
                   "date range, the price table in use, unpriced models and the last read. Use when numbers look "
                   "wrong or empty.")
    input_schema = obj({})
    read_only = True

    def __init__(self, svc: Service):
        self.svc = svc

    def run(self, args, ctx):
        self.svc.refresh()
        st = self.svc.status()
        day = lambda ts: datetime.datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M") if ts else "never"
        folders = [{"agent": a, "path": d["path"], "found": d["exists"]}
                   for a, key in (("claude", "claude_dirs"), ("codex", "codex_dirs")) for d in st[key]]
        last = st["last_pass"]
        sources = ", ".join("{} {:,}".format(r["source"], r["requests"]) for r in st["by_source"]) or "none yet"
        lines = [
            f"{st['requests']:,} requests in {st['sessions']:,} sessions from {st['files']:,} log files ({sources}).",
            f"Covers {day(st['first'])} to {day(st['last'])}. Last read {day(st['last_ingest'])}; "
            f"re-reads every {st['refresh_minutes']:g} minutes.",
            table(folders, [("agent", "agent"), ("path", "folder"), ("found", "found")]),
            f"Prices: {st['price_file']} ({st['price_models']} models)."
            + (f" Problem with the price_file setting: {st['price_error']}" if st["price_error"] else ""),
        ]
        if st["unpriced_models"]:
            lines.append(f"Unpriced models (tokens counted, no cost): {', '.join(st['unpriced_models'][:8])}.")
        if last:
            lines.append(f"Last pass: {last['files_read']} files read of {last['files_seen']}, {last['lines']:,} lines, "
                         f"{last['requests']:,} requests, {last['malformed']} unreadable lines skipped"
                         + ("" if last["finished"] else "; not finished yet") + ".")
            if last["errors"]:
                lines.append("Errors: " + "; ".join(last["errors"]))
        if st["progress"].get("running"):
            lines.append(f"Reading now: {st['progress']['done']} of {st['progress']['total']} files.")
        lines.append("Nothing is uploaded: the ledger reads the logs and keeps its numbers on this PC.")
        return Result("\n".join(lines), data=st)
