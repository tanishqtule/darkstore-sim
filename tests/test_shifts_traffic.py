import itertools

import pytest

from darkstore.config import TRAFFIC_PROFILES, StoreConfig
from darkstore.planner import plan
from darkstore.shifts import plan_shifts
from darkstore.sim import Simulation, simulate_day

ROSTER = (0,) * 6 + (4, 10, 17, 17, 16, 14, 16, 18, 18, 15, 14, 17, 22, 26, 24, 23, 20, 17)


def brute_force_min_hours(need, open_hours, lengths, max_each=3):
    """Try every combination of shift counts (tiny cases only) and return the fewest paid hours."""
    o, c = open_hours
    cands = [(s, n) for n in lengths for s in range(o, c - n + 1)]
    best = None
    for counts in itertools.product(range(max_each + 1), repeat=len(cands)):
        cover = [0] * 24
        for (s, n), k in zip(cands, counts, strict=True):
            for h in range(s, s + n):
                cover[h] += k
        if all(cover[h] >= need[h] for h in range(o, c)):
            hours = sum(n * k for (_, n), k in zip(cands, counts, strict=True))
            best = hours if best is None else min(best, hours)
    return best


@pytest.mark.parametrize(
    "hours_need,lengths",
    [
        ((1, 2, 2, 1, 0, 1), (2, 3)),
        ((2, 0, 0, 0, 0, 2), (3,)),
        ((1, 1, 3, 1, 1, 1), (2, 4)),
        ((0, 1, 1, 1, 1, 0), (2, 3)),
    ],
)
def test_matches_brute_force_on_small_cases(hours_need, lengths):
    need = [0] * 24
    need[8:14] = hours_need
    result = plan_shifts(need, (8, 14), lengths)
    assert result.paid_hours == brute_force_min_hours(need, (8, 14), lengths)


def test_flexible_lengths_waste_nothing_on_the_default_roster():
    p = plan_shifts(ROSTER, (6, 24), (4, 5, 6, 7, 8))
    assert p.idle_hours == 0 and p.paid_hours == sum(ROSTER)


def test_fewer_allowed_lengths_cost_more_hours():
    flexible = plan_shifts(ROSTER, (6, 24), (4, 5, 6, 7, 8)).paid_hours
    half_and_full = plan_shifts(ROSTER, (6, 24), (4, 8)).paid_hours
    full_only = plan_shifts(ROSTER, (6, 24), (8,)).paid_hours
    assert flexible <= half_and_full <= full_only


def test_coverage_meets_need_and_stays_inside_opening_hours():
    p = plan_shifts(ROSTER, (6, 24), (4, 8))
    assert all(p.coverage[h] >= ROSTER[h] for h in range(24))
    assert all(p.coverage[h] == 0 for h in range(6))
    assert all(s.start >= 6 and s.end <= 24 and s.length in (4, 8) for s in p.shifts)


def test_lengths_longer_than_opening_hours_are_ignored():
    need = [0] * 24
    need[10:13] = [1, 1, 1]
    p = plan_shifts(need, (10, 13), (3, 8))
    assert [s.length for s in p.shifts] == [3]


@pytest.mark.parametrize(
    "bad", [{"need": [1] * 23}, {"lengths": ()}, {"lengths": (0,)}, {"open_hours": (10, 12), "lengths": (4,)}]
)
def test_bad_shift_inputs(bad):
    args = {"need": [1] * 24, "open_hours": (0, 24), "lengths": (4,), **bad}
    with pytest.raises(ValueError):
        plan_shifts(**args)


def test_planner_reports_shifts_that_meet_target():
    small = StoreConfig(hourly_orders=tuple([0] * 8 + [40] * 4 + [80] * 4 + [0] * 8), hours_open=(8, 16))
    result = plan(small, target_p90=10, replications=5, check_replications=6, shift_lengths=(4, 8))
    assert result.rider_shifts is not None and result.shift_check is not None
    assert all(result.rider_shifts.coverage[h] >= result.riders[h] for h in range(24))
    ok, total = result.shift_check["hours_meeting_target"]
    assert ok == total
    assert "As whole shifts" in result.summary(small)


# --- traffic -----------------------------------------------------------------


def test_peak_traffic_slows_evening_trips_only():
    sim = Simulation(StoreConfig(traffic=TRAFFIC_PROFILES["peak"]))
    sim.now = 12 * 60
    midday = sim._travel_min(1.0)
    sim.now = 19 * 60 + 30
    evening = sim._travel_min(1.0)
    assert evening == pytest.approx(midday / 0.65)


def test_peak_traffic_makes_evening_slower_in_simulation():
    calm = simulate_day(StoreConfig(), seed=3).orders
    jam = simulate_day(StoreConfig(traffic=TRAFFIC_PROFILES["peak"]), seed=3).orders
    assert jam.loc[jam["hour"] == 19, "ride_min"].mean() > 1.3 * calm.loc[calm["hour"] == 19, "ride_min"].mean()
    # Midday is unaffected (same seed, same orders, same speed at 13:00).
    assert jam.loc[jam["hour"] == 13, "ride_min"].mean() == pytest.approx(
        calm.loc[calm["hour"] == 13, "ride_min"].mean(), rel=0.05
    )


@pytest.mark.parametrize("bad", [(1.0,) * 23, (1.0,) * 23 + (0.0,)])
def test_bad_traffic_rejected(bad):
    with pytest.raises(ValueError):
        StoreConfig(traffic=bad).validate()
