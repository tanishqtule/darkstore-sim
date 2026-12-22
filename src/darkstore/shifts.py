"""Turn an hour-by-hour staffing requirement into real shifts.

The planner says e.g. "need 15 riders at 09:00, 12 at 11:00, 24 at 19:00".
Nobody works a one-hour shift, so we need whole shifts (say 4 to 8 hours)
whose combined coverage meets the requirement in every hour, paying for as
few hours as possible.

As an integer program:

    variables  x[s, L] = number of shifts starting at hour s lasting L hours
    minimise   sum of L * x[s, L]                      (paid hours)
    subject to for every open hour h:
                   sum of x[s, L] over shifts covering h  >=  need[h]
               x[s, L] >= 0 and whole numbers

Why this is solved exactly, and fast: each shift covers a run of
*consecutive* hours, so every column of the constraint matrix has its 1s in
one unbroken block ("consecutive ones property"). Such matrices are totally
unimodular, which guarantees the plain linear program already has a
whole-number optimal solution. We still ask the solver for integers
(scipy's MILP / HiGHS), but it never has to branch.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from scipy.optimize import Bounds, LinearConstraint, milp


@dataclass(frozen=True)
class Shift:
    start: int  # hour of day
    length: int  # hours
    count: int  # how many people work this shift

    @property
    def end(self) -> int:
        return self.start + self.length


@dataclass
class ShiftPlan:
    shifts: list[Shift]
    need: tuple[int, ...]
    coverage: tuple[int, ...]

    @property
    def paid_hours(self) -> int:
        return sum(s.length * s.count for s in self.shifts)

    @property
    def people(self) -> int:
        return sum(s.count for s in self.shifts)

    @property
    def idle_hours(self) -> int:
        """Hours paid beyond the hourly requirement, the price of whole shifts."""
        return int(sum(c - n for c, n in zip(self.coverage, self.need, strict=True)))

    def table(self) -> str:
        rows = [f"  {s.count:>3} × {s.start:02d}:00–{s.end:02d}:00  ({s.length} h)" for s in self.shifts]
        return "\n".join(rows)


def plan_shifts(
    need: tuple[int, ...] | list[int],
    open_hours: tuple[int, int],
    lengths: tuple[int, ...] = (4, 5, 6, 7, 8),
) -> ShiftPlan:
    """Cheapest set of shifts covering `need` (24 hourly values).

    `lengths` lists the shift lengths a store actually uses, e.g. (4, 8) for
    half and full shifts. Fewer allowed lengths means simpler rosters but more
    idle paid hours; the plan reports that trade-off as `idle_hours`.
    """
    open_h, close_h = open_hours
    if len(need) != 24:
        raise ValueError("need must have 24 hourly values")
    if not lengths or any(n < 1 for n in lengths):
        raise ValueError("shift lengths must be positive whole hours")
    usable = sorted({n for n in lengths if n <= close_h - open_h})
    if not usable:
        raise ValueError(f"the store is open {close_h - open_h} h, shorter than every allowed shift length")

    candidates = [(s, length) for length in usable for s in range(open_h, close_h - length + 1)]
    hours = list(range(open_h, close_h))
    # A[i, j] = 1 if candidate shift j is on duty during open hour i.
    a = np.array([[1 if s <= h < s + length else 0 for s, length in candidates] for h in hours])
    demand = np.array([need[h] for h in hours], dtype=float)
    # Paid hours, plus a tiny cost per shift so that between equally cheap plans
    # the solver prefers fewer, longer shifts (fewer people to hire and manage).
    # This changes only the objective, so the constraint matrix stays totally unimodular.
    cost = np.array([length + 0.001 for _, length in candidates], dtype=float)

    res = milp(
        c=cost,
        constraints=LinearConstraint(a, lb=demand, ub=np.inf),
        integrality=np.ones(len(candidates)),
        bounds=Bounds(0, np.inf),
    )
    if not res.success:  # pragma: no cover - always feasible once one shift fits in opening hours
        raise RuntimeError(f"shift planning failed: {res.message}")

    counts = np.round(res.x).astype(int)
    shifts = sorted(
        (Shift(s, length, int(n)) for (s, length), n in zip(candidates, counts, strict=True) if n > 0),
        key=lambda sh: (sh.start, sh.length),
    )
    coverage = [0] * 24
    for sh in shifts:
        for h in range(sh.start, sh.end):
            coverage[h] += sh.count
    return ShiftPlan(shifts, tuple(int(n) for n in need), tuple(coverage))
