"""Build an hourly staffing roster that keeps every hour under a delivery-time target.

Why per hour: a store can hit "p90 under 10 minutes" for the day as a whole
while its 8 pm peak is a disaster, because quiet hours pad the average. So the
target here is applied to the orders placed in each hour separately.

How: greedy, one hour at a time, in order.

    for each open hour h:
        start from the previous hour's staffing (minus a little)
        simulate several random days up to the end of hour h
        while p90 of hour-h orders > target - safety margin:
            add one person to whichever stage orders waited longer for
            (picking or a rider): fix the bottleneck, not the other thing

Earlier hours are fixed when h is planned. The simulation keeps taking orders
through hour h+1 (staffed like h for now), because late orders from h compete
with early orders from h+1. An earlier version stopped arrivals at the end of h
and produced rosters that looked fine in tuning but failed on fresh days.

The finished roster is then checked on fresh random days (different seeds from
the ones used to build it) and compared with the flat alternative: enough
staff all day to cover the busiest hour.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import pandas as pd

from .config import StoreConfig
from .report import mean_ci
from .shifts import ShiftPlan, plan_shifts
from .sim import simulate_day


@dataclass
class HourCheck:
    p90: float
    wait_pick: float
    wait_rider: float
    # p90 of (picking + riding) only, i.e. what p90 would be if nobody ever waited for staff.
    # If even this misses the target, no amount of staff can meet it.
    p90_no_wait: float = 0.0


@dataclass
class Plan:
    target_p90: float
    pickers: tuple[int, ...]
    riders: tuple[int, ...]
    roster_check: dict  # metric -> (mean, 95% CI half-width)
    flat_pickers: int
    flat_riders: int
    flat_check: dict
    open_hours: tuple[int, int]
    # Whole shifts that cover the hourly roster (None if shift planning was skipped).
    picker_shifts: ShiftPlan | None = None
    rider_shifts: ShiftPlan | None = None
    shift_check: dict | None = None

    def staff_cost(self, cfg: StoreConfig, pickers, riders) -> float:
        o, c = self.open_hours
        p = sum(pickers[o:c]) if not isinstance(pickers, int) else pickers * (c - o)
        r = sum(riders[o:c]) if not isinstance(riders, int) else riders * (c - o)
        return p * cfg.picker_wage_per_hour + r * cfg.rider_pay_per_hour

    def summary(self, cfg: StoreConfig) -> str:
        o, c = self.open_hours
        roster_cost = self.staff_cost(cfg, self.pickers, self.riders)
        flat_cost = self.staff_cost(cfg, self.flat_pickers, self.flat_riders)

        def fmt(check):
            p90, p90ci = check["p90_min"]
            worst, _ = check["worst_hour_p90"]
            ok, total = check["hours_meeting_target"]
            ot, otci = check["on_time_pct"]
            cost, _ = check["cost_per_order_inr"]
            return (
                f"hours meeting target {ok}/{total} | worst hour {check['worst_hour']:02d}:00 p90 {worst:.1f} min | "
                f"day p90 {p90:.1f}±{p90ci:.1f} min | on time {ot:.1f}±{otci:.1f}% | ₹{cost:.1f}/order"
            )

        rows = [
            f"Target: in every hour, 90% of orders delivered within {self.target_p90:g} min",
            "",
            f"Flat ({self.flat_pickers} pickers, {self.flat_riders} riders all day)  hourly staff cost ₹{flat_cost:,.0f}/day",
            f"  {fmt(self.flat_check)}",
            f"Hourly roster  hourly staff cost ₹{roster_cost:,.0f}/day  ({(1 - roster_cost / flat_cost) * 100:.0f}% less)",
            f"  {fmt(self.roster_check)}",
            "",
            "hour    " + " ".join(f"{h:>3}" for h in range(o, c)),
            "pickers " + " ".join(f"{self.pickers[h]:>3}" for h in range(o, c)),
            "riders  " + " ".join(f"{self.riders[h]:>3}" for h in range(o, c)),
        ]
        if self.rider_shifts and self.picker_shifts and self.shift_check:
            ps, rs = self.picker_shifts, self.rider_shifts
            shift_cost = ps.paid_hours * cfg.picker_wage_per_hour + rs.paid_hours * cfg.rider_pay_per_hour
            rows += [
                "",
                f"As whole shifts  hourly staff cost ₹{shift_cost:,.0f}/day  ({(1 - shift_cost / flat_cost) * 100:.0f}% less than flat)",
                f"  {fmt(self.shift_check)}",
                f"  riders:  {rs.people} people, {rs.paid_hours} paid hours ({rs.idle_hours} more than the hourly roster)",
                rs.table(),
                f"  pickers: {ps.people} people, {ps.paid_hours} paid hours ({ps.idle_hours} more than the hourly roster)",
                ps.table(),
            ]
        return "\n".join(rows)


def _hour_check(cfg: StoreConfig, hour: int, seeds) -> HourCheck:
    """p90 and mean waits for orders placed in `hour`, pooled over several simulated days.

    Pooling orders before taking the 90th percentile is less noisy than averaging
    per-day percentiles. That matters because the greedy search stops at the first
    staffing level that passes, so a noisy estimate means stopping on a lucky draw.
    """
    frames = []
    for seed in seeds:
        # Keep orders coming through the NEXT hour too: late orders from `hour`
        # compete with early orders from hour+1 for the same pickers and riders.
        # Stopping arrivals at the end of `hour` made every hour look easier than it is.
        df = simulate_day(cfg, seed=seed, last_order_minute=(hour + 2) * 60).orders
        if len(df):
            frames.append(df[df["hour"] == hour])
    pooled = pd.concat(frames) if frames else pd.DataFrame()
    if pooled.empty:
        return HourCheck(0.0, 0.0, 0.0)
    no_wait = pooled["total_min"] - pooled["wait_pick_min"] - pooled["wait_rider_min"]
    return HourCheck(
        float(pooled["total_min"].quantile(0.9)),
        float(pooled["wait_pick_min"].mean()),
        float(pooled["wait_rider_min"].mean()),
        float(no_wait.quantile(0.9)),
    )


def _apply(schedule: list[int], from_hour: int, value: int, open_h: int, close_h: int) -> tuple[int, ...]:
    out = list(schedule)
    for h in range(from_hour, 24):
        out[h] = value if open_h <= h < close_h else 0
    return tuple(out)


def hourly_roster(cfg: StoreConfig, target_p90: float, seeds, max_staff: int = 60):
    open_h, close_h = cfg.hours_open
    pickers, riders = [0] * 24, [0] * 24
    prev_p, prev_r = 1, 1
    for h in range(open_h, close_h):
        p, r = max(1, prev_p - 1), max(1, prev_r - 3)
        while True:
            trial = cfg.with_(
                pickers=_apply(pickers, h, p, open_h, close_h),
                riders=_apply(riders, h, r, open_h, close_h),
            )
            check = _hour_check(trial, h, seeds)
            if check.p90 <= target_p90:
                break
            if check.p90_no_wait > target_p90:
                # Even if no order ever waited for a picker or rider, picking + riding alone
                # would miss the target. More staff cannot help.
                raise ValueError(
                    f"hour {h:02d}:00: even with zero waiting, picking + riding take {check.p90_no_wait:.1f} min "
                    f"at p90, over the {target_p90:.1f}-min target (after the safety margin). More staff can't "
                    "fix that. Try a smaller --radius, a longer --target, or less traffic."
                )
            if p + r >= 2 * max_staff:
                raise ValueError(f"hour {h}: cannot meet p90 <= {target_p90} min even with {p} pickers and {r} riders")
            if check.wait_pick > check.wait_rider:
                p += 1
            else:
                r += 1
        pickers[h], riders[h] = p, r
        prev_p, prev_r = p, r
    return tuple(pickers), tuple(riders)


def repair(cfg: StoreConfig, pickers, riders, target_p90: float, seeds, max_rounds: int = 40):
    """Second pass over a finished roster.

    The greedy pass plans hour h assuming hour h+1 keeps the same staff. When
    h+1 later gets fewer people, h's late orders can suffer. Here we simulate
    whole days with the finished roster, find the worst hour that misses the
    target, add one person where orders waited longest, and repeat.
    """
    pickers, riders = list(pickers), list(riders)
    for _ in range(max_rounds):
        frames = [simulate_day(cfg.with_(pickers=tuple(pickers), riders=tuple(riders)), seed=s).orders for s in seeds]
        pooled = pd.concat(frames)
        by_hour = pooled.groupby("hour")
        p90 = by_hour["total_min"].quantile(0.9)
        p90 = p90[by_hour.size() >= 10 * len(seeds)]  # ignore near-empty hours
        failing = p90[p90 > target_p90]
        if failing.empty:
            break
        h = int(failing.idxmax())
        hour = pooled[pooled["hour"] == h]
        # Orders placed late in h may wait on h+1's staff; credit the wait to whichever hour it happened in.
        if hour["wait_pick_min"].mean() > hour["wait_rider_min"].mean():
            pickers[h] += 1
        else:
            riders[h] += 1
            if h + 1 < cfg.hours_open[1] and riders[h + 1] < riders[h] - 1:
                riders[h + 1] += 1
    return tuple(pickers), tuple(riders)


def evaluate(cfg: StoreConfig, seeds, target_p90: float | None = None) -> dict:
    """Full-day results averaged over seeds.

    "worst_hour_p90" pools each hour's orders across all simulated days, takes
    that hour's p90, then reports the worst hour. Taking the worst hour on each
    day and averaging would be biased upwards: with 18 noisy hours, some hour is
    always unlucky on any single day.
    """
    rows, frames = [], []
    for s in seeds:
        day = simulate_day(cfg, seed=s)
        rows.append(day.summary)
        frames.append(day.orders[["hour", "total_min"]])
    keys = ("p90_min", "on_time_pct", "cost_per_order_inr", "rider_utilisation_pct")
    out: dict[str, Any] = {k: mean_ci([r[k] for r in rows]) for k in keys}
    pooled = pd.concat(frames)
    counts = pooled.groupby("hour").size()
    # Ignore hours with very few orders per day; one slow order there isn't a staffing signal.
    by_hour = pooled.groupby("hour")["total_min"].quantile(0.9)[counts >= 20 * len(rows)]
    out["worst_hour_p90"] = (float(by_hour.max()), float("nan"))
    out["worst_hour"] = int(by_hour.idxmax())
    if target_p90 is not None:
        out["hours_meeting_target"] = (int((by_hour <= target_p90).sum()), len(by_hour))
    return out


def plan(
    cfg: StoreConfig,
    target_p90: float = 10.0,
    replications: int = 12,
    check_replications: int = 12,
    safety_margin_min: float = 0.8,
    shift_lengths: tuple[int, ...] | None = (4, 8),
) -> Plan:
    """safety_margin_min: tune to (target - margin) so the roster still meets the
    target on days it wasn't tuned on. Without it, a roster that *just* passes on
    the tuning days fails about half the time on new ones."""
    tune_seeds = list(range(replications))
    check_seeds = list(range(1000, 1000 + check_replications))  # fresh days, not used for tuning

    pickers, riders = hourly_roster(cfg, target_p90 - safety_margin_min, tune_seeds)
    pickers, riders = repair(cfg, pickers, riders, target_p90 - safety_margin_min, tune_seeds)
    open_h, close_h = cfg.hours_open
    flat_p = max(pickers[open_h:close_h])
    flat_r = max(riders[open_h:close_h])

    result = Plan(
        target_p90=target_p90,
        pickers=pickers,
        riders=riders,
        roster_check=evaluate(cfg.with_(pickers=pickers, riders=riders), check_seeds, target_p90),
        flat_pickers=flat_p,
        flat_riders=flat_r,
        flat_check=evaluate(cfg.with_(pickers=flat_p, riders=flat_r), check_seeds, target_p90),
        open_hours=(open_h, close_h),
    )
    if shift_lengths:
        result.picker_shifts = plan_shifts(pickers, (open_h, close_h), shift_lengths)
        result.rider_shifts = plan_shifts(riders, (open_h, close_h), shift_lengths)
        # Shifts cover at least the roster in every hour, so service can only be as good or better.
        # Check it anyway, on the same fresh days.
        shift_cfg = cfg.with_(pickers=result.picker_shifts.coverage, riders=result.rider_shifts.coverage)
        result.shift_check = evaluate(shift_cfg, check_seeds, target_p90)
    return result
