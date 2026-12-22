import pytest

from darkstore.cli import main
from darkstore.config import StoreConfig
from darkstore.planner import evaluate, plan
from darkstore.report import mean_ci

# A small, quick store so planner tests don't take long.
SMALL = StoreConfig(hourly_orders=tuple([0] * 8 + [40] * 4 + [80] * 4 + [0] * 8), hours_open=(8, 16))


@pytest.fixture(scope="module")
def small_plan():
    return plan(SMALL, target_p90=10, replications=5, check_replications=8)


def test_roster_is_zero_when_closed(small_plan):
    assert all(small_plan.riders[h] == 0 for h in range(8))
    assert all(small_plan.riders[h] >= 1 for h in range(8, 16))


def test_busier_hours_get_more_riders(small_plan):
    quiet = max(small_plan.riders[8:12])
    busy = min(small_plan.riders[12:16])
    assert busy >= quiet


def test_roster_cheaper_than_flat(small_plan):
    roster = small_plan.staff_cost(SMALL, small_plan.pickers, small_plan.riders)
    flat = small_plan.staff_cost(SMALL, small_plan.flat_pickers, small_plan.flat_riders)
    assert roster < flat


def test_roster_meets_target_on_fresh_days(small_plan):
    # The safety margin exists so this holds on days the planner never saw.
    assert small_plan.roster_check["worst_hour_p90"][0] <= 10.5


def test_summary_mentions_both_options(small_plan):
    text = small_plan.summary(SMALL)
    assert "Flat" in text and "Hourly roster" in text


def test_impossible_target_raises():
    with pytest.raises(ValueError, match="even with zero waiting"):
        plan(SMALL, target_p90=2, replications=1, check_replications=1)


def test_evaluate_reports_hours_meeting_target():
    out = evaluate(SMALL.with_(riders=30, pickers=6), seeds=[1, 2], target_p90=10)
    ok, total = out["hours_meeting_target"]
    assert ok == total == 8


def test_mean_ci():
    m, half = mean_ci([10, 10, 10])
    assert m == 10 and half == 0
    assert mean_ci([1, 3])[1] > 0


def test_cli_run(capsys, tmp_path):
    out_csv = tmp_path / "orders.csv"
    assert main(["run", "--riders", "20", "--hourly", "--csv", str(out_csv)]) == 0
    text = capsys.readouterr().out
    assert "p90" in text and out_csv.exists()


def test_cli_bad_config_exits_2(capsys):
    assert main(["run", "--riders", "0"]) == 2


def test_charts_are_written(tmp_path, small_plan):
    from darkstore.plot import day_chart, roster_chart
    from darkstore.sim import simulate_day

    day_png, roster_png = tmp_path / "day.png", tmp_path / "roster.png"
    day_chart(simulate_day(SMALL, seed=1), str(day_png))
    roster_chart(small_plan, SMALL, str(roster_png))
    assert day_png.stat().st_size > 10_000 and roster_png.stat().st_size > 10_000


def test_cli_run_with_traffic_and_chart(tmp_path, capsys):
    chart = tmp_path / "d.png"
    assert main(["run", "--traffic", "peak", "--batch", "2", "--chart", str(chart)]) == 0
    assert "batch 2" in capsys.readouterr().out and chart.exists()


def test_cli_plan_reports_impossible_target(capsys):
    assert main(["plan", "--traffic", "peak", "--replications", "2", "--shifts", "none"]) == 2
    assert "even with zero waiting" in capsys.readouterr().err
