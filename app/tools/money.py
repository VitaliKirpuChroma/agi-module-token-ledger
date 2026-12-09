"""Tools for pace and limits: the burn rate (5-hour window, today, this
month) and the daily and monthly budgets."""

import datetime

from kit import Result, Tool, number, obj, string
from kit.text import table

from .. import fmt
from ..service import Service


def _clock(ts: float) -> str:
    return datetime.datetime.fromtimestamp(ts).strftime("%H:%M")


class GetBurnRate(Tool):
    name = "get_burn_rate"
    title = "Burn rate"
    description = ("Get the current pace: spend in the rolling 5-hour usage window (when it started and resets, $/hour, "
                   "projected window total), today's spend and projected end of day, this month's projected total, "
                   "and how that compares with the budgets. Use before a big task or when limits feel close.")
    input_schema = obj({})
    read_only = True

    def __init__(self, svc: Service):
        self.svc = svc

    def run(self, args, ctx):
        self.svc.refresh()
        self.svc.require_data()
        b = self.svc.ledger.burn()
        lines = []
        blk = b["block"]
        if blk:
            lines.append(f"5-hour window: started {_clock(blk['start'])}, resets {_clock(blk['resets'])} "
                         f"({fmt.duration(blk['minutes_left'] * 60)} left). {fmt.usd(blk['cost'])} so far over "
                         f"{fmt.tokens(blk['tokens'])} tokens and {blk['requests']} requests, {fmt.usd(blk['rate'])}/hour; "
                         f"at this pace {fmt.usd(blk['projected'])} by the reset.")
        else:
            lines.append("5-hour window: none active (nothing in the last 5 hours).")
        lines.append(f"Last hour: {fmt.usd(b['last_hour'])}. Today: {fmt.usd(b['today'])} "
                     f"({fmt.usd(b['today_rate'])}/hour since midnight), projected {fmt.usd(b['today_projected'])} "
                     f"by end of day.")
        lines.append(f"This month: {fmt.usd(b['month'])}, projected {fmt.usd(b['month_projected'])} "
                     f"over {b['days_in_month']} days.")
        budgets = {x["period"]: x for x in self.svc.budgets.status()}
        for period, projected in (("daily", b["today_projected"]), ("monthly", b["month_projected"])):
            x = budgets[period]
            if x["amount"]:
                verdict = "over" if projected > x["amount"] else "within"
                lines.append(f"{period.title()} budget {fmt.usd(x['amount'])}: {x['share']:.0%} used; the projection "
                             f"is {verdict} it.")
        lines.append("API-equivalent list prices; subscription plans meter the 5-hour window by their own limits.")
        return Result("\n".join(lines), data=b)


class SetBudget(Tool):
    name = "set_budget"
    title = "Set a budget"
    description = ("Set the daily or monthly spend budget in USD (0 removes it). Once it is set, the module sends "
                   "budget_warning at 80% and budget_exceeded at 100%, checked every few minutes. Gives back the "
                   "budget and what is spent so far.")
    input_schema = obj({
        "period": string("Which budget: daily or monthly.", enum=("daily", "monthly")),
        "amount_usd": number("The budget in US dollars, like 25. 0 removes it.", minimum=0, maximum=1_000_000),
    }, required=["period", "amount_usd"])
    idempotent = True

    def __init__(self, svc: Service):
        self.svc = svc

    def run(self, args, ctx):
        old = self.svc.budgets.set(args["period"], float(args["amount_usd"]))
        now = {x["period"]: x for x in self.svc.budgets.status()}[args["period"]]
        if not args["amount_usd"]:
            return f"The {args['period']} budget is removed" + (f" (it was {fmt.usd(old)})." if old else ".")
        sent = self.svc.budgets.check()
        text = (f"The {args['period']} budget is {fmt.usd(now['amount'])}" + (f" (was {fmt.usd(old)})" if old else "")
                + f". Spent so far: {fmt.usd(now['spent'])} ({now['share']:.0%}); projected {fmt.usd(now['projected'])}.")
        if sent:
            text += f" Sent now: {', '.join(sent)}."
        return Result(text, data=now)


class GetBudgets(Tool):
    name = "get_budgets"
    title = "Budgets"
    description = ("Get the daily and monthly budgets with what is spent, the share used, the projection and the state "
                   "(ok, warning, exceeded). Use to check headroom; set one with set_budget.")
    input_schema = obj({})
    read_only = True

    def __init__(self, svc: Service):
        self.svc = svc

    def run(self, args, ctx):
        self.svc.refresh()
        rows = self.svc.budgets.status()
        if not any(r["amount"] for r in rows):
            spent = {r["period"]: r["spent"] for r in rows}
            return Result(f"No budgets set. Today so far {fmt.usd(spent['daily'])}, this month {fmt.usd(spent['monthly'])}. "
                          "Call set_budget with period daily or monthly and amount_usd.", data=rows)
        for r in rows:
            r["budget"] = fmt.usd(r["amount"]) if r["amount"] else "none"
            r["used"] = fmt.usd(r["spent"])
            r["pct"] = f"{r['share']:.0%}" if r["amount"] else ""
            r["proj"] = fmt.usd(r["projected"])
        return Result(table(rows, [("period", "budget"), ("budget", "amount"), ("used", "spent"), ("pct", "used"),
                                   ("proj", "projected"), ("state", "state")]), data=rows)
