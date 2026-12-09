"""Agent Wrapped: a period's story in numbers (spend, tokens, top model and
project, longest session, busiest day, streak, cache savings) drawn as a
self-contained 1080x1350 SVG card made to be shared."""

import datetime
import re
from typing import Any, Dict, List
from xml.sax.saxutils import escape

from . import fmt
from .ledger import Ledger
from .periods import Window
from .pricing import normalize

W, H = 1080, 1350
FONT = "'Segoe UI', Inter, 'Helvetica Neue', Arial, sans-serif"


def pretty_model(model: str) -> str:
    name = normalize(model)
    m = re.match(r"^claude-([a-z]+)-(\d+(?:-\d+)*)", name)
    if m:
        return f"{m.group(1).title()} {m.group(2).replace('-', '.')}"
    return name or "unknown"


def stats(ledger: Ledger, window: Window) -> Dict[str, Any]:
    tot = ledger.totals(window)
    models = ledger.usage(window, "model")
    projects = ledger.usage(window, "project")
    days = ledger.daily(window)
    active = ledger.active_times(window)
    priced = tot["cost"] > 0
    score = (lambda r: r["cost"]) if priced else (lambda r: r["tokens"])
    top_model = max(models, key=score) if models else None
    top_project = max(projects, key=score) if projects else None
    longest_id = max(active, key=active.get) if active else ""
    longest_project = ""
    if longest_id:
        longest_project = ledger.store.value("SELECT MAX(project) FROM messages WHERE session = ?", (longest_id,), "")
    busiest = max(days, key=(lambda d: d["cost"]) if priced else (lambda d: d["tokens"])) if days else None
    streak = run = 0
    for d in days:
        run = run + 1 if d["requests"] else 0
        streak = max(streak, run)
    cache = ledger.store.one("SELECT COALESCE(SUM(saved), 0) AS saved FROM messages WHERE ts >= ? AND ts < ?",
                             (window.start, window.end))
    prompt = tot["input"] + tot["cache_read"] + tot["cache_write"]
    whole = sum(score(r) for r in models) or 1
    return {
        "label": window.label, "priced": priced, "cost": tot["cost"], "tokens": tot["tokens"],
        "requests": tot["requests"], "sessions": tot["sessions"], "output": tot["output"],
        "top_model": pretty_model(top_model["key"]) if top_model else "",
        "top_model_share": score(top_model) / whole if top_model else 0.0,
        "top_project": fmt.project(top_project["key"]) if top_project else "",
        "top_project_cost": top_project["cost"] if top_project else 0.0,
        "top_project_tokens": top_project["tokens"] if top_project else 0,
        "longest": active.get(longest_id, 0.0), "longest_project": fmt.project(longest_project) if longest_id else "",
        "busiest_day": busiest["day"] if busiest and (busiest["cost"] or busiest["tokens"]) else "",
        "busiest_cost": busiest["cost"] if busiest else 0.0, "busiest_tokens": busiest["tokens"] if busiest else 0,
        "streak": streak, "active_days": sum(1 for d in days if d["requests"]),
        "saved": cache["saved"] if cache else 0.0, "hit_rate": tot["cache_read"] / prompt if prompt else 0.0,
        "unpriced_tokens": tot["unpriced_tokens"],
        "series": [{"day": d["day"], "value": d["cost"] if priced else d["tokens"]} for d in days],
    }


def _t(text: Any, limit: int = 28) -> str:
    s = str(text or "")
    return escape(s if len(s) <= limit else s[: limit - 1] + "…")


def _day(day: str, long: bool = False) -> str:
    try:
        d = datetime.date.fromisoformat(day)
    except ValueError:
        return day
    return f"{d:%a, %b} {d.day}" if long else f"{d:%b} {d.day}"


def _chart(series: List[Dict[str, Any]], x: float, y: float, w: float, h: float) -> str:
    if not series:
        return ""
    values = [max(0.0, float(p["value"])) for p in series]
    top = max(values) or 1.0
    n = len(values)
    step = w / max(1, n - 1)
    pts = [(x + (i * step if n > 1 else w / 2), y + h - (v / top) * h * 0.92) for i, v in enumerate(values)]
    if n == 1:
        pts = [(x, pts[0][1]), (x + w, pts[0][1])]
    line = "M" + " L".join(f"{px:.1f},{py:.1f}" for px, py in pts)
    area = line + f" L{pts[-1][0]:.1f},{y + h:.1f} L{pts[0][0]:.1f},{y + h:.1f} Z"
    peak = max(range(n), key=lambda i: values[i])
    px, py = pts[min(peak, len(pts) - 1)]
    grid = "".join(f'<line x1="{x}" y1="{y + h * f:.1f}" x2="{x + w}" y2="{y + h * f:.1f}" stroke="#ffffff" '
                   f'stroke-opacity="0.06" stroke-width="1"/>' for f in (0.25, 0.5, 0.75))
    first, last = series[0]["day"], series[-1]["day"]
    return (
        f'{grid}<path d="{area}" fill="url(#area)"/>'
        f'<path d="{line}" fill="none" stroke="url(#stroke)" stroke-width="4" stroke-linejoin="round" stroke-linecap="round"/>'
        f'<circle cx="{px:.1f}" cy="{py:.1f}" r="16" fill="#ff5fa2" fill-opacity="0.25"/>'
        f'<circle cx="{px:.1f}" cy="{py:.1f}" r="7" fill="#ffffff"/>'
        f'<text x="{x}" y="{y + h + 34}" fill="#ffffff" fill-opacity="0.45" font-size="22">{escape(_day(first))}</text>'
        f'<text x="{x + w}" y="{y + h + 34}" fill="#ffffff" fill-opacity="0.45" font-size="22" text-anchor="end">'
        f'{escape(_day(last))}</text>')


def _tile(x: float, y: float, label: str, value: str, note: str, accent: str) -> str:
    return (
        f'<g transform="translate({x},{y})">'
        f'<rect width="456" height="150" rx="28" fill="#ffffff" fill-opacity="0.06" stroke="#ffffff" stroke-opacity="0.10"/>'
        f'<rect x="28" y="30" width="8" height="34" rx="4" fill="{accent}"/>'
        f'<text x="50" y="56" fill="#ffffff" fill-opacity="0.6" font-size="22" font-weight="600" letter-spacing="2">'
        f'{escape(label.upper())}</text>'
        f'<text x="28" y="108" fill="#ffffff" font-size="40" font-weight="700">{value}</text>'
        f'<text x="28" y="136" fill="#ffffff" fill-opacity="0.55" font-size="21">{note}</text>'
        f'</g>')


def render(s: Dict[str, Any], name: str = "") -> str:
    hero = fmt.usd(s["cost"]) if s["priced"] else fmt.tokens(s["tokens"])
    hero_size = 156 if len(hero) <= 7 else 132 if len(hero) <= 9 else 112
    lead = "You spent" if s["priced"] else "You used"
    sub = (f"API-equivalent on {fmt.tokens(s['tokens'])} tokens across {s['sessions']:,} sessions"
           if s["priced"] else f"tokens across {s['sessions']:,} sessions and {s['requests']:,} requests")
    who = f"for {_t(name, 32)}" if name else "Token Ledger"
    if s["priced"]:
        project_note = f"{fmt.usd(s['top_project_cost'])} spent there"
        busiest_note = f"{fmt.usd(s['busiest_cost'])} in one day"
        saved_value = fmt.usd(s["saved"])
    else:
        project_note = f"{fmt.tokens(s['top_project_tokens'])} tokens there"
        busiest_note = f"{fmt.tokens(s['busiest_tokens'])} tokens in one day"
        saved_value = f"{s['hit_rate']:.0%}"
    tiles = [
        ("Top model", _t(s["top_model"] or "-", 18), f"{s['top_model_share']:.0%} of {'spend' if s['priced'] else 'tokens'}", "#ff5fa2"),
        ("Top project", _t(s["top_project"] or "-", 18), _t(project_note, 34), "#7c6cff"),
        ("Longest session", escape(fmt.duration(s["longest"])) if s["longest"] else "-",
         _t(f"active, in {s['longest_project']}" if s["longest_project"] else "no sessions yet", 34), "#36d6c3"),
        ("Busiest day", escape(_day(s["busiest_day"], True)) if s["busiest_day"] else "-", _t(busiest_note, 34), "#ffb547"),
        ("Streak", f"{s['streak']} day{'s' if s['streak'] != 1 else ''}", f"{s['active_days']} active days in all", "#5fb4ff"),
        ("Cache saved" if s["priced"] else "Cache hit rate", saved_value,
         f"{s['hit_rate']:.0%} of prompt tokens from cache" if s["priced"] else "of prompt tokens from cache", "#9be15d"),
    ]
    grid = "".join(_tile(64 + (i % 2) * 496, 560 + (i // 2) * 174, *t) for i, t in enumerate(tiles))
    chart = _chart(s["series"], 92, 1128, 896, 110)
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" '
        f'font-family="{FONT}">'
        '<defs>'
        '<linearGradient id="bg" x1="0" y1="0" x2="1" y2="1">'
        '<stop offset="0" stop-color="#140a33"/><stop offset="0.55" stop-color="#0c0a1f"/><stop offset="1" stop-color="#04131f"/>'
        '</linearGradient>'
        '<radialGradient id="glow1" cx="0.5" cy="0.5" r="0.5"><stop offset="0" stop-color="#ff4fa0" stop-opacity="0.55"/>'
        '<stop offset="1" stop-color="#ff4fa0" stop-opacity="0"/></radialGradient>'
        '<radialGradient id="glow2" cx="0.5" cy="0.5" r="0.5"><stop offset="0" stop-color="#6a5cff" stop-opacity="0.6"/>'
        '<stop offset="1" stop-color="#6a5cff" stop-opacity="0"/></radialGradient>'
        '<radialGradient id="glow3" cx="0.5" cy="0.5" r="0.5"><stop offset="0" stop-color="#21d4c4" stop-opacity="0.4"/>'
        '<stop offset="1" stop-color="#21d4c4" stop-opacity="0"/></radialGradient>'
        '<linearGradient id="hero" x1="0" y1="0" x2="1" y2="0"><stop offset="0" stop-color="#ffffff"/>'
        '<stop offset="0.5" stop-color="#ffd1ea"/><stop offset="1" stop-color="#b9b2ff"/></linearGradient>'
        '<linearGradient id="stroke" x1="0" y1="0" x2="1" y2="0"><stop offset="0" stop-color="#36d6c3"/>'
        '<stop offset="0.5" stop-color="#7c6cff"/><stop offset="1" stop-color="#ff5fa2"/></linearGradient>'
        '<linearGradient id="area" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#7c6cff" stop-opacity="0.55"/>'
        '<stop offset="1" stop-color="#7c6cff" stop-opacity="0"/></linearGradient>'
        '</defs>'
        f'<rect width="{W}" height="{H}" fill="url(#bg)"/>'
        '<circle cx="930" cy="170" r="420" fill="url(#glow1)"/>'
        '<circle cx="120" cy="520" r="460" fill="url(#glow2)"/>'
        '<circle cx="860" cy="1220" r="420" fill="url(#glow3)"/>'
        f'<rect x="24" y="24" width="{W - 48}" height="{H - 48}" rx="44" fill="none" stroke="#ffffff" stroke-opacity="0.12" stroke-width="2"/>'
        '<g transform="translate(64,104)">'
        '<rect width="58" height="58" rx="16" fill="#ffffff" fill-opacity="0.12"/>'
        '<path d="M17 38 L25 26 L32 33 L42 19" fill="none" stroke="#ffffff" stroke-width="4.5" stroke-linecap="round" stroke-linejoin="round"/>'
        '<text x="80" y="27" fill="#ffffff" font-size="26" font-weight="800" letter-spacing="6">AGENT WRAPPED</text>'
        f'<text x="80" y="54" fill="#ffffff" fill-opacity="0.6" font-size="22">{_t(s["label"], 40)} · {who}</text>'
        '</g>'
        f'<text x="64" y="282" fill="#ffffff" fill-opacity="0.7" font-size="34" font-weight="500">{lead}</text>'
        f'<text x="58" y="{282 + hero_size * 0.95:.0f}" fill="url(#hero)" font-size="{hero_size}" font-weight="800" '
        f'letter-spacing="-4">{escape(hero)}</text>'
        f'<text x="64" y="500" fill="#ffffff" fill-opacity="0.72" font-size="30">{_t(sub, 60)}</text>'
        f'{grid}'
        f'<text x="92" y="1104" fill="#ffffff" fill-opacity="0.6" font-size="22" font-weight="600" letter-spacing="2">'
        f'{"SPEND" if s["priced"] else "TOKENS"} PER DAY</text>'
        f'{chart}'
        f'<text x="64" y="{H - 44}" fill="#ffffff" fill-opacity="0.45" font-size="20">Token Ledger for SINNON.NET AGI'
        ' · list API prices, not your subscription bill</text>'
        '</svg>')
