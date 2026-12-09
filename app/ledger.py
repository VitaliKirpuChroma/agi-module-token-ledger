"""Questions asked of the ledger: totals and breakdowns for a period,
sessions with their active time, one session's prompts over time, the
5-hour window and today's pace, and where the money goes (insights)."""

import calendar
import datetime
import time
from typing import Any, Callable, Dict, List, Optional, Tuple

from kit import Store, ToolError

from . import fmt
from .periods import Window
from .pricing import PriceTable, normalize

SUMS = ("COUNT(*) AS requests, COALESCE(SUM(input), 0) AS input, COALESCE(SUM(output), 0) AS output, "
        "COALESCE(SUM(cache_read), 0) AS cache_read, COALESCE(SUM(cache_5m + cache_1h), 0) AS cache_write, "
        "COALESCE(SUM(cost), 0) AS cost, "
        "COALESCE(SUM(CASE WHEN cost IS NULL THEN input + output + cache_read + cache_5m + cache_1h END), 0) "
        "AS unpriced_tokens")
GROUPS = {"day": "day", "model": "model", "project": "project", "session": "session", "source": "source",
          "hour": "hour"}
IDLE_CAP = 1800
BLOCK = 5 * 3600
PREMIUM = ("fable", "mythos", "opus")
SHORT_SESSION = 15 * 60


def family(model: str) -> str:
    name = normalize(model)
    for word in ("fable", "mythos", "opus", "sonnet", "haiku"):
        if word in name:
            return word
    return name.split("-")[0] if name else "unknown"


def _row(r: Any) -> Dict[str, Any]:
    out = dict(r)
    out["tokens"] = int(out.get("input", 0) + out.get("output", 0) + out.get("cache_read", 0) + out.get("cache_write", 0))
    return out


class Ledger:
    def __init__(self, store: Store, prices: Callable[[], PriceTable], clock: Callable[[], float] = time.time):
        self.store = store
        self.prices = prices
        self.clock = clock

    @staticmethod
    def _where(window: Window, source: str = "", extra: str = "") -> Tuple[str, list]:
        sql, args = "ts >= ? AND ts < ?", [window.start, window.end]
        if source and source != "all":
            sql += " AND source = ?"
            args.append(source)
        if extra:
            sql += " AND " + extra
        return sql, args

    def first_ts(self) -> Optional[float]:
        return self.store.value("SELECT MIN(ts) FROM messages")

    def totals(self, window: Window, source: str = "") -> Dict[str, Any]:
        where, args = self._where(window, source)
        out = _row(self.store.one(f"SELECT {SUMS}, COUNT(DISTINCT session) AS sessions FROM messages WHERE {where}", args))
        out["unpriced_models"] = [r[0] for r in self.store.rows(
            f"SELECT model FROM messages WHERE {where} AND cost IS NULL GROUP BY model ORDER BY SUM(input + output) DESC",
            args)]
        return out

    def usage(self, window: Window, group: str = "day", source: str = "") -> List[Dict[str, Any]]:
        col = GROUPS.get(group)
        if col is None:
            raise ToolError(f"Cannot group by '{group}': use one of {', '.join(GROUPS)}.")
        where, args = self._where(window, source)
        order = "key" if group in ("day", "hour") else "cost DESC, tokens DESC"
        rows = self.store.rows(
            f"SELECT {col} AS key, {SUMS}, SUM(input + output + cache_read + cache_5m + cache_1h) AS tokens, "
            f"MIN(ts) AS first, MAX(ts) AS last FROM messages WHERE {where} GROUP BY {col} ORDER BY {order}", args)
        return [_row(r) for r in rows]

    def daily(self, window: Window, source: str = "") -> List[Dict[str, Any]]:
        got = {r["key"]: r for r in self.usage(window, "day", source)}
        first = window.first_day
        if window.start <= 0:
            first_ts = self.first_ts()
            first = datetime.datetime.fromtimestamp(first_ts).date() if first_ts else window.last_day
        out = []
        day = first
        last = window.last_day
        while day <= last and len(out) < 4000:
            key = day.isoformat()
            r = got.get(key)
            out.append({"day": key, "cost": r["cost"] if r else 0.0, "tokens": r["tokens"] if r else 0,
                        "requests": r["requests"] if r else 0})
            day += datetime.timedelta(days=1)
        return out

    def active_times(self, window: Window, sessions: Optional[List[str]] = None) -> Dict[str, float]:
        where, args = self._where(window)
        if sessions is not None:
            if not sessions:
                return {}
            where += f" AND session IN ({','.join('?' * len(sessions))})"
            args += sessions
        rows = self.store.rows(
            "SELECT session, COALESCE(SUM(MIN(gap, ?)), 0) AS active FROM ("
            "SELECT session, ts - LAG(ts) OVER (PARTITION BY session ORDER BY ts) AS gap "
            f"FROM messages WHERE {where}) GROUP BY session", [IDLE_CAP] + args)
        return {r["session"]: float(r["active"] or 0) for r in rows}

    def sessions(self, window: Window, project: str = "", source: str = "", limit: int = 10, offset: int = 0,
                 order: str = "cost") -> Tuple[List[Dict[str, Any]], int]:
        extra, extra_args = "", []
        if project:
            extra = "project LIKE ?"
            extra_args = [f"%{project}%"]
        where, args = self._where(window, source, extra)
        args += extra_args
        total = self.store.value(f"SELECT COUNT(DISTINCT session) FROM messages WHERE {where}", args, 0)
        by = {"cost": "cost DESC, tokens DESC", "recent": "last DESC", "tokens": "tokens DESC"}.get(order, "cost DESC")
        rows = [_row(r) for r in self.store.rows(
            f"SELECT session, MAX(project) AS project, MAX(source) AS source, MIN(ts) AS first, MAX(ts) AS last, {SUMS}, "
            f"SUM(input + output + cache_read + cache_5m + cache_1h) AS tokens FROM messages WHERE {where} "
            f"GROUP BY session ORDER BY {by} LIMIT ? OFFSET ?", args + [limit, offset])]
        ids = [r["session"] for r in rows]
        if ids:
            marks = ",".join("?" * len(ids))
            active = self.active_times(window, ids)
            models: Dict[str, Tuple[str, float]] = {}
            for m in self.store.rows(
                    f"SELECT session, model, COALESCE(SUM(cost), 0) AS cost, SUM(input + output) AS tok FROM messages "
                    f"WHERE session IN ({marks}) AND ts >= ? AND ts < ? GROUP BY session, model",
                    ids + [window.start, window.end]):
                score = m["cost"] * 1e12 + m["tok"]
                if m["session"] not in models or score > models[m["session"]][1]:
                    models[m["session"]] = (m["model"], score)
            turns = {t["session"]: t for t in self.store.rows(
                f"SELECT session, COUNT(*) AS n, MIN(prompt) AS any_prompt FROM turns WHERE session IN ({marks}) "
                f"AND ts >= ? AND ts < ? GROUP BY session", ids + [window.start, window.end])}
            titles = {t["session"]: t["prompt"] for t in self.store.rows(
                f"SELECT session, prompt FROM turns t WHERE session IN ({marks}) AND ts = "
                f"(SELECT MIN(ts) FROM turns u WHERE u.session = t.session)", ids)}
            for r in rows:
                r["active"] = active.get(r["session"], 0.0)
                r["model"] = models.get(r["session"], ("", 0))[0]
                r["turns"] = turns[r["session"]]["n"] if r["session"] in turns else 0
                r["title"] = titles.get(r["session"], "")
        return rows, int(total)

    def find_session(self, ident: str) -> str:
        ident = (ident or "").strip()
        if len(ident) < 4:
            raise ToolError("Give at least the first 4 characters of the session id (list_sessions shows them).")
        found = [r[0] for r in self.store.rows(
            "SELECT DISTINCT session FROM messages WHERE session LIKE ? LIMIT 5", (ident.replace("%", "") + "%",))]
        if not found:
            raise ToolError(f"No session starts with '{ident}'. Call list_sessions to see the ids.")
        if len(found) > 1 and ident not in found:
            raise ToolError(f"'{ident}' matches several sessions ({', '.join(f[:12] for f in found)}): give more of the id.")
        return ident if ident in found else found[0]

    def session(self, ident: str, limit: int = 20, offset: int = 0) -> Dict[str, Any]:
        sid = self.find_session(ident)
        everything = Window(0.0, self.clock() + 1e9, "", "all")
        head = _row(self.store.one(
            f"SELECT MAX(project) AS project, MAX(source) AS source, MIN(ts) AS first, MAX(ts) AS last, {SUMS} "
            "FROM messages WHERE session = ?", (sid,)))
        head["session"] = sid
        head["active"] = self.active_times(everything, [sid]).get(sid, 0.0)
        head["models"] = [_row(r) for r in self.store.rows(
            f"SELECT model, {SUMS} FROM messages WHERE session = ? GROUP BY model ORDER BY cost DESC", (sid,))]
        head["tools"] = [dict(r) for r in self.store.rows(
            "SELECT name, COUNT(*) AS n FROM tool_uses WHERE session = ? GROUP BY name ORDER BY n DESC LIMIT 8", (sid,))]
        turns = [dict(r) for r in self.store.rows(
            "SELECT m.turn AS turn, COALESCE(t.prompt, '') AS prompt, COALESCE(MIN(t.ts), MIN(m.ts)) AS ts, "
            "COUNT(*) AS requests, COALESCE(SUM(m.cost), 0) AS cost, "
            "SUM(m.input + m.output + m.cache_read + m.cache_5m + m.cache_1h) AS tokens, MAX(m.ts) AS last "
            "FROM messages m LEFT JOIN turns t ON t.id = m.turn WHERE m.session = ? GROUP BY m.turn ORDER BY ts",
            (sid,))]
        tools = {r["turn"]: r["n"] for r in self.store.rows(
            "SELECT turn, COUNT(*) AS n FROM tool_uses WHERE session = ? GROUP BY turn", (sid,))}
        running = 0.0
        for t in turns:
            running += t["cost"]
            t["cumulative"] = running
            t["tools"] = tools.get(t["turn"], 0)
            t["prompt"] = t["prompt"] or "(no prompt: background or subagent work)"
        head["turn_count"] = len(turns)
        head["turns"] = turns[offset:offset + limit]
        head["heavy"] = sorted([t for t in turns if t["tools"]], key=lambda t: (-t["tools"], -t["cost"]))[:5]
        return head

    def burn(self) -> Dict[str, Any]:
        now = self.clock()
        rows = self.store.rows("SELECT ts, COALESCE(cost, 0) AS cost, input + output + cache_read + cache_5m + cache_1h "
                               "AS tokens FROM messages WHERE ts >= ? AND ts <= ? ORDER BY ts", (now - 2 * BLOCK, now + 60))
        block_start = None
        for r in rows:
            if block_start is None or r["ts"] >= block_start + BLOCK:
                block_start = r["ts"] - (r["ts"] % 3600)
        out: Dict[str, Any] = {"now": now, "block": None}
        if block_start is not None and now < block_start + BLOCK:
            inside = [r for r in rows if r["ts"] >= block_start]
            spent = sum(r["cost"] for r in inside)
            elapsed = max(now - block_start, 900)
            rate = spent / (elapsed / 3600)
            out["block"] = {"start": block_start, "resets": block_start + BLOCK, "cost": spent,
                            "tokens": sum(r["tokens"] for r in inside), "requests": len(inside),
                            "rate": rate, "projected": spent + rate * max(0.0, (block_start + BLOCK - now) / 3600),
                            "minutes_left": max(0.0, (block_start + BLOCK - now) / 60)}
        today = datetime.datetime.fromtimestamp(now).date()
        midnight = datetime.datetime.combine(today, datetime.time()).timestamp()
        month_start = datetime.datetime.combine(today.replace(day=1), datetime.time()).timestamp()
        spent_today = self.store.value("SELECT SUM(cost) FROM messages WHERE ts >= ? AND ts <= ?", (midnight, now + 60), 0.0)
        spent_month = self.store.value("SELECT SUM(cost) FROM messages WHERE ts >= ? AND ts <= ?", (month_start, now + 60), 0.0)
        last_hour = self.store.value("SELECT SUM(cost) FROM messages WHERE ts >= ? AND ts <= ?", (now - 3600, now + 60), 0.0)
        hours = max((now - midnight) / 3600, 0.25)
        days_in_month = calendar.monthrange(today.year, today.month)[1]
        days = max((now - month_start) / 86400, 0.25)
        out.update({
            "today": spent_today, "today_rate": spent_today / hours, "today_projected": spent_today / hours * 24,
            "month": spent_month, "month_projected": spent_month / days * days_in_month,
            "last_hour": last_hour, "days_in_month": days_in_month,
        })
        return out

    def hourly_baseline(self, now: float, days: int = 7) -> Tuple[float, int]:
        rows = self.store.rows(
            "SELECT CAST(ts / 3600 AS INTEGER) AS h, SUM(cost) AS c FROM messages WHERE ts >= ? AND ts < ? "
            "AND cost IS NOT NULL GROUP BY h HAVING c > 0", (now - days * 86400, now - 3600))
        values = [r["c"] for r in rows]
        return (sum(values) / len(values) if values else 0.0), len(values)

    def insights(self, window: Window) -> Dict[str, Any]:
        tot = self.totals(window)
        where, args = self._where(window)
        cache = dict(self.store.one(
            "SELECT COALESCE(SUM(cost_write), 0) AS write_cost, COALESCE(SUM(write_premium), 0) AS premium, "
            "COALESCE(SUM(saved), 0) AS saved, COALESCE(SUM(cost_out), 0) AS output_cost, "
            "COALESCE(SUM(cache_1h), 0) AS w1h, COALESCE(SUM(cache_5m), 0) AS w5m "
            f"FROM messages WHERE {where}", args))
        prompt = tot["input"] + tot["cache_read"] + tot["cache_write"]
        cache["hit_rate"] = tot["cache_read"] / prompt if prompt else 0.0
        models = self.usage(window, "model")
        projects = self.usage(window, "project")[:5]
        hours = {r["key"]: r for r in self.usage(window, "hour")}
        by_hour = [{"hour": h, "cost": hours[h]["cost"] if h in hours else 0.0,
                    "tokens": hours[h]["tokens"] if h in hours else 0} for h in range(24)]
        sessions, _ = self.sessions(window, limit=1)
        active = self.active_times(window)
        short = [s for s, secs in active.items() if secs < SHORT_SESSION]
        short_premium = self._short_premium(window, short)
        tips = self._tips(tot, cache, models, projects, sessions, short_premium, by_hour)
        return {"totals": tot, "cache": cache, "models": models, "projects": projects, "hours": by_hour,
                "top_session": sessions[0] if sessions else None, "short_premium": short_premium, "tips": tips}

    def _short_premium(self, window: Window, short: List[str]) -> Dict[str, Any]:
        out = {"cost": 0.0, "families": {}, "alt_cost": None, "alt_model": "", "sessions": 0}
        if not short:
            return out
        table = self.prices()
        alt = next((k for k in ("claude-sonnet-5-5", "claude-sonnet-5", "claude-sonnet-4-6") if k in table.models), "")
        where, args = self._where(window)
        alt_cost = 0.0
        seen = set()
        for i in range(0, len(short), 500):
            part = short[i:i + 500]
            for r in self.store.rows(
                    f"SELECT session, model, SUM(cost) AS cost, SUM(input) AS input, SUM(output) AS output, "
                    f"SUM(cache_read) AS cr, SUM(cache_5m) AS w5, SUM(cache_1h) AS w1 FROM messages "
                    f"WHERE {where} AND cost IS NOT NULL AND session IN ({','.join('?' * len(part))}) "
                    f"GROUP BY session, model", args + part):
                fam = family(r["model"])
                if fam not in PREMIUM:
                    continue
                seen.add(r["session"])
                out["cost"] += r["cost"]
                out["families"][fam] = out["families"].get(fam, 0.0) + r["cost"]
                if alt:
                    priced = table.cost(alt, r["input"], r["output"], r["cr"], r["w5"], r["w1"])
                    alt_cost += priced["total"] if priced else 0.0
        out["sessions"] = len(seen)
        if alt and seen:
            out["alt_cost"], out["alt_model"] = alt_cost, alt
        return out

    def _tips(self, tot, cache, models, projects, sessions, short, by_hour) -> List[str]:
        tips: List[str] = []
        total = tot["cost"]
        if total > 0 and short["cost"] / total >= 0.25:
            fam = max(short["families"], key=short["families"].get)
            line = (f"{fmt.pct(short['cost'], total)} of spend ({fmt.usd(short['cost'])}) is {fam} on short sessions "
                    f"(under 15 active minutes, {short['sessions']} of them).")
            if short["alt_cost"] is not None:
                line += (f" The same tokens on {short['alt_model']} would have cost {fmt.usd(short['alt_cost'])}: "
                         f"use it for quick tasks.")
            tips.append(line)
        prompt = tot["input"] + tot["cache_read"] + tot["cache_write"]
        if prompt > 1_000_000 and cache["hit_rate"] < 0.6:
            tips.append(f"Only {cache['hit_rate']:.0%} of prompt tokens came from the cache. Long-lived sessions and a "
                        "stable CLAUDE.md and tool set keep the prefix cached; fresh sessions for every small step do not.")
        if cache["premium"] > 0 and cache["premium"] > cache["saved"]:
            tips.append(f"Cache writes cost {fmt.usd(cache['premium'])} more than plain input but reads saved only "
                        f"{fmt.usd(cache['saved'])}: sessions end before their cache is reused.")
        elif cache["saved"] > 0 and total > 0:
            tips.append(f"Prompt caching saved {fmt.usd(cache['saved'])} on reads ({cache['hit_rate']:.0%} hit rate) "
                        f"for {fmt.usd(cache['premium'])} of write premium.")
        if cache["w1h"] > 0 and cache["w1h"] >= 2 * max(1, cache["w5m"]) and cache["premium"] > 0.2 * max(total, 1e-9):
            tips.append("Most cache writes use the 1-hour cache (2x input price). For bursts of work under 5 minutes "
                        "apart the 5-minute cache (1.25x) is cheaper.")
        if total > 0 and cache["output_cost"] / total >= 0.4:
            tips.append(f"Output is {fmt.pct(cache['output_cost'], total)} of spend: lower effort or thinking for routine "
                        "work, and ask for diffs rather than whole files.")
        if total > 0 and projects and projects[0]["cost"] / total >= 0.5 and len(projects) > 1:
            tips.append(f"{fmt.project(projects[0]['key'])} takes {fmt.pct(projects[0]['cost'], total)} of spend.")
        if total > 0 and sessions and sessions[0]["cost"] / total >= 0.2 and tot["sessions"] > 3:
            s = sessions[0]
            tips.append(f"One session cost {fmt.usd(s['cost'])} ({fmt.pct(s['cost'], total)} of the period): "
                        f"call show_session with id {s['session'][:8]} to see which prompts drove it.")
        if total > 0:
            peak = max(by_hour, key=lambda h: h["cost"])
            tips.append(f"Busiest hour of the day: {peak['hour']:02d}:00 ({fmt.pct(peak['cost'], total)} of spend).")
        if tot["unpriced_models"]:
            tips.append(f"{fmt.tokens(tot['unpriced_tokens'])} tokens are unpriced ({', '.join(tot['unpriced_models'][:4])}): "
                        "add those models to your own price table (the price_file setting) to count them.")
        return tips
