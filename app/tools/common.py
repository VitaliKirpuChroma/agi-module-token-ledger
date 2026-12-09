"""What the ledger's tools share: the period parameters and turning them
into a window, after a bounded catch-up on new log lines."""

from typing import Any, Dict

from kit import string

from ..periods import NAMES, PERIOD_HELP, Window, resolve
from ..service import Service

DATE = r"^\d{4}-\d{2}-\d{2}$"


def period_params(default: str = "week") -> Dict[str, dict]:
    return {
        "period": string(f"The period: {PERIOD_HELP}.", enum=NAMES, default=default),
        "from": string("First day, like 2026-11-01; with to, replaces period.", pattern=DATE),
        "to": string("Last day, like 2026-11-30 (default today).", pattern=DATE),
    }


def window(svc: Service, args: Dict[str, Any], fresh: bool = True) -> Window:
    if fresh:
        svc.refresh()
    svc.require_data()
    return resolve(args.get("period", "week"), args.get("from", ""), args.get("to", ""),
                   now=svc.clock(), first=svc.ledger.first_ts())


def note(svc: Service, text: str) -> str:
    extra = svc.note()
    return text + ("\n" + extra if extra else "")
