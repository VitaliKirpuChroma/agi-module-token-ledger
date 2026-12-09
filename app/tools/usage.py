"""Reading tools for spend: totals and breakdowns, the most expensive
sessions, and one session's prompts over time."""

import datetime

from kit import Result, Tool, integer, obj, string
from kit.text import more, table

from .. import fmt
from ..service import Service
from .common import note, period_params, window

SOURCES = ("all", "claude", "codex")


def _hm(ts: float) -> str:
    return datetime.datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M") if ts else ""


def _headline(label: str, t: dict) -> str:
    text = (f"{label}: {fmt.usd(t['cost'])} API-equivalent over {fmt.tokens(t['tokens'])} tokens "
            f"(input {fmt.tokens(t['input'])}, output {fmt.tokens(t['output'])}, cache read {fmt.tokens(t['cache_read'])}, "
            f"cache write {fmt.tokens(t['cache_write'])}), {t['requests']:,} requests in {t['sessions']:,} sessions.")
    if t["unpriced_models"]:
        text += (f" Unpriced: {fmt.tokens(t['unpriced_tokens'])} tokens of {', '.join(t['unpriced_models'][:5])} "
                 "(not in the price table; not counted in the cost).")
    return text


class GetUsage(Tool):
    name = "get_usage"
    title = "Spend and tokens"
    description = ("Spend (API-equivalent USD) and tokens of Claude Code and Codex for a period, split into input, output, "
                   "cache read and cache write, grouped by day, model, project or session. Use for 'what did I spend "
                   "this week' or 'which model costs most'. Gives a headline total and a table.")
    input_schema = obj({
        **period_params("week"),
        "group_by": string("How to split it: day, model, project, session, source or hour (of day).",
                           enum=("day", "model", "project", "session", "source", "hour"), default="day"),
        "source": string("Which agent: all, claude or codex.", enum=SOURCES, default="all"),
        "limit": integer("Rows to show.", minimum=1, maximum=200, default=31),
        "offset": integer("Rows to skip, for the next page.", minimum=0, default=0),
    })
    read_only = True

    def __init__(self, svc: Service):
        self.svc = svc

    def run(self, args, ctx):
        w = window(self.svc, args)
        source = "" if args["source"] == "all" else args["source"]
        tot = self.svc.ledger.totals(w, source)
        rows = self.svc.ledger.usage(w, args["group_by"], source)
        group = args["group_by"]
        for r in rows:
            r["name"] = (fmt.project(r["key"]) if group == "project" else str(r["key"])[:12] if group == "session"
                         else f"{r['key']:02d}:00" if group == "hour" else r["key"] or "(none)")
            r["usd"] = fmt.usd(r["cost"]) if r["unpriced_tokens"] < r["tokens"] else "unpriced"
            for k in ("input", "output", "cache_read", "cache_write"):
                r[k + "_h"] = fmt.tokens(r[k])
        page = rows[args["offset"]:args["offset"] + args["limit"]]
        text = "\n".join(filter(None, [
            _headline(w.label, tot),
            table(page, [("name", group), ("usd", "cost"), ("input_h", "input"), ("output_h", "output"),
                         ("cache_read_h", "cache read"), ("cache_write_h", "cache write"), ("requests", "requests")])
            if page else "Nothing in this period.",
            more(len(page), len(rows), args["offset"]),
            "Costs are list API prices (API-equivalent); a subscription plan bills differently.",
        ]))
        data = {"period": w.label, "totals": tot,
                "rows": [{k: r[k] for k in ("key", "cost", "input", "output", "cache_read", "cache_write", "tokens",
                                             "requests", "unpriced_tokens")} for r in page]}
        return Result(note(self.svc, text), data=data)


class ListSessions(Tool):
    name = "list_sessions"
    title = "Most expensive sessions"
    description = ("List agent sessions of a period, most expensive first, with project, start, active time, prompts, "
                   "top model and cost. Use to find what drove spend; then call show_session with an id.")
    input_schema = obj({
        **period_params("month"),
        "project": string("Only sessions whose project folder contains this text, like 'webapp'."),
        "order": string("Sort by cost, tokens or recent.", enum=("cost", "tokens", "recent"), default="cost"),
        "limit": integer("Sessions to show.", minimum=1, maximum=100, default=10),
        "offset": integer("Sessions to skip, for the next page.", minimum=0, default=0),
    })
    read_only = True

    def __init__(self, svc: Service):
        self.svc = svc

    def run(self, args, ctx):
        w = window(self.svc, args)
        rows, total = self.svc.ledger.sessions(w, args.get("project", ""), "", args["limit"], args["offset"],
                                               args["order"])
        if not rows:
            return note(self.svc, f"{w.label}: no sessions" + (f" in projects matching '{args['project']}'." if args.get("project") else "."))
        for r in rows:
            r["id"] = r["session"][:8]
            r["proj"] = fmt.project(r["project"])
            r["start"] = _hm(r["first"])
            r["time"] = fmt.duration(r["active"])
            r["usd"] = fmt.usd(r["cost"]) if r["unpriced_tokens"] < r["tokens"] else "unpriced"
            r["tok"] = fmt.tokens(r["tokens"])
            r["what"] = (r["title"] or "")[:48]
        text = "\n".join(filter(None, [
            f"{w.label}: {total} sessions" + (f" in projects matching '{args['project']}'" if args.get("project") else "")
            + f", by {args['order']}.",
            table(rows, [("id", "id"), ("proj", "project"), ("start", "started"), ("time", "active"),
                         ("turns", "prompts"), ("model", "top model"), ("tok", "tokens"), ("usd", "cost"),
                         ("what", "first prompt")]),
            more(len(rows), total, args["offset"], "sessions"),
            f"Call show_session with id \"{rows[0]['id']}\" for its prompts over time.",
        ]))
        data = [{k: r[k] for k in ("session", "project", "first", "last", "active", "turns", "model", "tokens", "cost",
                                   "requests", "title")} for r in rows]
        return Result(note(self.svc, text), data={"total": total, "sessions": data})


class ShowSession(Tool):
    name = "show_session"
    title = "One session in detail"
    description = ("Show one session: project, span and active time, cost per model, its prompts over time with "
                   "running cost, the most tool-heavy prompts and the tools used. Give the id (or its first 8 "
                   "characters) from list_sessions.")
    input_schema = obj({
        "id": string("The session id or its first characters (at least 4), from list_sessions."),
        "limit": integer("Prompts to list on the timeline.", minimum=1, maximum=200, default=20),
        "offset": integer("Prompts to skip on the timeline, for the next page.", minimum=0, default=0),
    }, required=["id"])
    read_only = True

    def __init__(self, svc: Service):
        self.svc = svc

    def run(self, args, ctx):
        self.svc.refresh()
        self.svc.require_data()
        s = self.svc.ledger.session(args["id"], args["limit"], args["offset"])
        for m in s["models"]:
            m["usd"] = fmt.usd(m["cost"]) if m["unpriced_tokens"] < m["tokens"] else "unpriced"
            m["tok"] = fmt.tokens(m["tokens"])
        for t in s["turns"] + s["heavy"]:
            t["at"] = _hm(t["ts"])[11:] if t["ts"] else ""
            t["usd"] = fmt.usd(t["cost"])
            t["run"] = fmt.usd(t["cumulative"])
            t["what"] = t["prompt"][:60]
        tools = ", ".join(f"{t['name']} {t['n']}" for t in s["tools"]) or "none"
        text = "\n".join(filter(None, [
            f"Session {s['session']} ({s['source']}) in {fmt.project(s['project'])}: {fmt.usd(s['cost'])} over "
            f"{fmt.tokens(s['tokens'])} tokens, {s['requests']:,} requests, {s['turn_count']} prompts.",
            f"From {_hm(s['first'])} to {_hm(s['last'])}, {fmt.duration(s['active'])} active.",
            table(s["models"], [("model", "model"), ("requests", "requests"), ("tok", "tokens"), ("usd", "cost")]),
            "Timeline:",
            table(s["turns"], [("at", "time"), ("what", "prompt"), ("requests", "requests"), ("tools", "tools"),
                               ("usd", "cost"), ("run", "running")]),
            more(len(s["turns"]), s["turn_count"], args["offset"], "prompts"),
            "Most tool-heavy prompts:" if s["heavy"] else "",
            table(s["heavy"], [("at", "time"), ("what", "prompt"), ("tools", "tools"), ("usd", "cost")]) if s["heavy"] else "",
            f"Tools used: {tools}.",
        ]))
        data = {k: s[k] for k in ("session", "project", "source", "first", "last", "active", "cost", "tokens",
                                  "requests", "turn_count")}
        data["turns"] = [{k: t[k] for k in ("ts", "prompt", "requests", "tools", "cost", "cumulative")} for t in s["turns"]]
        return Result(text, data=data)
