import numpy as np
import pytest

from darkstore.config import StoreConfig
from darkstore.sim import Simulation, simulate_day
from darkstore.theory import erlang_c, mmc_mean_wait


def flat_demand(per_hour, **kw):
    return StoreConfig(hourly_orders=(per_hour,) * 24, hours_open=(0, 24), **kw)


# --- validation against theory ----------------------------------------------


def test_erlang_c_known_values():
    # Textbook check: M/M/1 waiting probability equals utilisation.
    assert erlang_c(lam=0.5, mu=1.0, c=1) == pytest.approx(0.5)
    # Overloaded system always waits.
    assert erlang_c(lam=5, mu=1, c=4) == 1.0
    # Published value: a = 2 Erlangs, c = 3 servers -> P(wait) = 4/9.
    assert erlang_c(lam=2, mu=1, c=3) == pytest.approx(4 / 9)


def test_picker_queue_matches_mmc_theory():
    """With exponential picks, constant demand and plenty of riders, the picking
    stage is an M/M/c queue, so mean picker wait must match the Erlang C formula."""
    lam_per_hour, mean_pick_min, c = 84, 2.0, 4
    cfg = flat_demand(
        lam_per_hour,
        pickers=c,
        riders=500,
        pick_base_s=mean_pick_min * 60,
        pick_per_item_s=0,
        pick_distribution="exponential",
    )
    waits = [simulate_day(cfg, seed=s).orders["wait_pick_min"].mean() for s in range(20)]
    theory = mmc_mean_wait(lam_per_hour / 60, 1 / mean_pick_min, c)
    assert np.mean(waits) == pytest.approx(theory, rel=0.12)


def test_arrival_count_matches_demand_curve():
    cfg = StoreConfig(riders=200, pickers=50)
    expected = sum(cfg.hourly_orders[h] for h in range(*cfg.hours_open))
    counts = [len(simulate_day(cfg, seed=s).orders) for s in range(10)]
    # Poisson: std of a day's total is sqrt(expected), so 10-day mean is tight.
    assert np.mean(counts) == pytest.approx(expected, rel=0.03)


def test_arrivals_follow_hourly_shape():
    cfg = StoreConfig(riders=200, pickers=50)
    df = simulate_day(cfg, seed=3).orders
    by_hour = df.groupby("hour").size()
    assert by_hour.get(19, 0) > 3 * by_hour.get(6, 0)  # evening peak vs early morning
    assert by_hour.index.min() >= cfg.hours_open[0] and by_hour.index.max() < cfg.hours_open[1]


# --- invariants ---------------------------------------------------------------


@pytest.fixture(scope="module")
def day():
    return simulate_day(StoreConfig(max_batch=2, riders=16), seed=11)


def test_every_order_is_delivered(day):
    assert day.orders["delivered"].notna().all()


def test_timestamps_are_in_order(day):
    o = day.orders
    assert (o["placed"] <= o["pick_start"]).all()
    assert (o["pick_start"] < o["pick_end"]).all()
    assert (o["pick_end"] <= o["dispatched"]).all()
    assert (o["dispatched"] < o["delivered"]).all()


def test_drop_points_inside_radius(day):
    r = np.hypot(day.orders["x_km"], day.orders["y_km"])
    assert (r <= day.config.radius_km + 1e-9).all()


def test_batch_size_respected(day):
    assert day.orders["batch_size"].between(1, 2).all()


def test_same_seed_same_day_and_different_seed_different_day():
    a = simulate_day(StoreConfig(), seed=5).orders
    b = simulate_day(StoreConfig(), seed=5).orders
    c = simulate_day(StoreConfig(), seed=6).orders
    assert a.equals(b)
    assert len(a) != len(c) or not a["placed"].equals(c["placed"])


def test_never_more_busy_than_on_duty():
    """Instrument the sim: at every event, busy staff must not exceed capacity
    unless capacity just dropped (then nobody new may start)."""
    sim = Simulation(StoreConfig(riders=tuple([3] * 12 + [8] * 12), pickers=2), seed=2)
    original = sim._dispatch
    peaks = []

    def watched():
        before = sim.riders_out
        original()
        if sim.riders_out > before:  # someone was sent out just now
            peaks.append(sim.riders_out <= sim.rider_capacity)

    sim._dispatch = watched
    sim.run()
    assert peaks and all(peaks)


# --- behaviour ----------------------------------------------------------------


def test_more_riders_never_hurts_much():
    p90 = [simulate_day(StoreConfig(riders=n), seed=4).summary["p90_min"] for n in (12, 18, 30)]
    assert p90[0] > p90[1] >= p90[2] - 0.3


def test_batching_reduces_trips():
    one = simulate_day(StoreConfig(riders=14, max_batch=1), seed=1).summary
    two = simulate_day(StoreConfig(riders=14, max_batch=2), seed=1).summary
    assert two["orders_per_trip"] > one["orders_per_trip"] == 1.0


def test_festival_demand_hurts_service():
    normal = simulate_day(StoreConfig(), seed=2).summary
    festival = simulate_day(StoreConfig(demand_scale=1.6), seed=2).summary
    assert festival["orders"] > normal["orders"]
    assert festival["p90_min"] > normal["p90_min"]


def test_ride_time_formula():
    cfg = StoreConfig()
    sim = Simulation(cfg)
    # 1 km straight line * 1.3 road factor at 25 km/h = 3.12 minutes
    assert sim._travel_min(1.0) == pytest.approx(1.3 / 25 * 60)


def test_route_visits_nearest_first():
    from darkstore.sim import Order

    far = Order(0, 0, 1, 2.0, 0.0)
    near = Order(1, 0, 1, 0.5, 0.0)
    assert [o.id for o in Simulation._route([far, near])] == [1, 0]


# --- config validation --------------------------------------------------------


@pytest.mark.parametrize(
    "bad",
    [
        {"hourly_orders": (1,) * 23},
        {"riders": 0},
        {"pickers": (1,) * 10},
        {"riders": tuple([0] * 24)},
        {"max_batch": 0},
        {"pick_distribution": "uniform"},
    ],
)
def test_bad_config_rejected(bad):
    with pytest.raises(ValueError):
        StoreConfig(**bad).validate()


def test_schedule_allows_zero_outside_opening_hours():
    sched = tuple(0 if h < 6 else 5 for h in range(24))
    StoreConfig(riders=sched).validate()
    assert StoreConfig(riders=sched).staff_at("riders", 60 * 3) == 0
    assert StoreConfig(riders=sched).staff_at("riders", 60 * 7.5) == 5


def test_orders_near_closing_still_delivered():
    """Regression: with a 16:00 close, late orders used to be stranded when riders went off duty."""
    cfg = StoreConfig(
        hourly_orders=(60,) * 24, hours_open=(8, 16), riders=tuple([0] * 8 + [6] * 8 + [0] * 8), pickers=3
    )
    df = simulate_day(cfg, seed=1).orders
    assert df["delivered"].notna().all()
    assert df["placed"].max() > 15.5 * 60
