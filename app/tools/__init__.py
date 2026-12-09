"""The module's tools, in the order the agent sees them."""

from typing import Callable, List

from kit import Tool

from ..service import Service
from .money import GetBudgets, GetBurnRate, SetBudget
from .report import CreateWrapped, FindInsights, GetStatus
from .usage import GetUsage, ListSessions, ShowSession


def all_tools(svc: Service, out_dir: Callable) -> List[Tool]:
    return [GetUsage(svc), ListSessions(svc), ShowSession(svc), GetBurnRate(svc), FindInsights(svc),
            CreateWrapped(svc, out_dir), SetBudget(svc), GetBudgets(svc), GetStatus(svc)]
