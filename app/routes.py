"""The page's JSON routes: the dashboard summary, sessions, one session,
budgets, the Wrapped card and a refresh."""

import datetime
import re
from typing import Any, Callable, Dict

from kit import App, Request, ToolError

from . import fmt, wrapped
from .periods import resolve
from .service import Service


def _window(svc: Service, req: Request):
    return resolve(req.arg("period", "month"), req.arg("from"), req.arg("to"), now=svc.clock(),
                   first=svc.ledger.first_ts())


def _empty(svc: Service) -> bool:
    return svc.store.value("SELECT 1 FROM messages LIMIT 1") is None


def mount(app: App, svc: Service, out_dir: Callable) -> None:
    def summary(req: Request) -> Dict[str, Any]:
        svc.refresh()
        if _empty(svc):
            return {"empty": True, "note": svc.note(), "status": svc.status()}
        w = _window(svc, req)
        led = svc.ledger
        models = led.usage(w, "model")
        projects = led.usage(w, "project")[:12]
        for p in projects:
            p["name"] = fmt.project(p["key"])
        return {"empty": False, "label": w.label, "totals": led.totals(w), "daily": led.daily(w),
                "models": models[:8], "projects": projects, "burn": led.burn(), "budgets": svc.budgets.status(),
                "note": svc.note()}

    def sessions(req: Request) -> Dict[str, Any]:
        if _empty(svc):
            return {"total": 0, "sessions": []}
        w = _window(svc, req)
        rows, total = svc.ledger.sessions(w, req.arg("project"), "", req.int_arg("limit", 50, 1, 200),
                                          req.int_arg("offset", 0, 0), req.arg("order", "cost"))
        for r in rows:
            r["name"] = fmt.project(r["project"])
        return {"total": total, "sessions": rows}

    def session(req: Request) -> Dict[str, Any]:
        return svc.ledger.session(req.params["id"], 500, 0)

    def budgets(req: Request) -> Any:
        return {"budgets": svc.budgets.status()}

    def set_budgets(req: Request) -> Any:
        body = req.json() or {}
        for period in ("daily", "monthly"):
            if period in body:
                try:
                    amount = float(body[period] or 0)
                except (TypeError, ValueError):
                    raise ToolError(f"The {period} budget must be a number of dollars.") from None
                svc.budgets.set(period, amount)
        svc.budgets.check()
        return {"budgets": svc.budgets.status()}

    def card(req: Request) -> Any:
        if _empty(svc):
            raise ToolError("No agent usage yet: check the log folders on the Status tab.")
        w = _window(svc, req)
        s = wrapped.stats(svc.ledger, w)
        return {"svg": wrapped.render(s, req.arg("name")[:40]), "stats": {k: v for k, v in s.items() if k != "series"}}

    def save_card(req: Request) -> Any:
        body = req.json() or {}
        w = resolve(str(body.get("period") or "month"), now=svc.clock(), first=svc.ledger.first_ts())
        s = wrapped.stats(svc.ledger, w)
        slug = re.sub(r"[^a-z0-9]+", "-", w.label.lower()).strip("-") or "period"
        path = out_dir() / f"agent-wrapped-{slug}-{datetime.date.today():%Y%m%d}.svg"
        path.write_text(wrapped.render(s, str(body.get("name") or "")[:40]), encoding="utf-8")
        return {"path": str(path)}

    def refresh(req: Request) -> Any:
        done = svc.refresh(budget=20.0, force=True)
        return {"ran": done is not None, "status": svc.status(), "note": svc.note()}

    app.route("GET", "api/summary", summary)
    app.route("GET", "api/sessions", sessions)
    app.route("GET", "api/session/{id}", session)
    app.route("GET", "api/budgets", budgets)
    app.route("POST", "api/budgets", set_budgets)
    app.route("GET", "api/wrapped", card)
    app.route("POST", "api/wrapped/save", save_card)
    app.route("POST", "api/refresh", refresh)
    app.route("GET", "api/status", lambda req: svc.status())
