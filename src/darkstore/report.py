"""Summary numbers for one simulated day."""

from __future__ import annotations

import numpy as np


def summarize(day) -> dict:
    df, cfg = day.orders, day.config
    if df.empty:
        return {"orders": 0}
    total = df["total_min"]
    rider_cost = (
        cfg.rider_pay_per_order * len(df)
        + cfg.rider_pay_per_trip_km * day.rider_trip_km
        + cfg.rider_pay_per_hour * day.rider_minutes_on_duty / 60
    )
    picker_cost = cfg.picker_wage_per_hour * day.picker_minutes_on_duty / 60
    return {
        "orders": len(df),
        "mean_min": float(total.mean()),
        "p50_min": float(total.quantile(0.50)),
        "p90_min": float(total.quantile(0.90)),
        "p99_min": float(total.quantile(0.99)),
        "on_time_pct": float((total <= cfg.promise_min).mean() * 100),
        "mean_wait_pick_min": float(df["wait_pick_min"].mean()),
        "mean_wait_rider_min": float(df["wait_rider_min"].mean()),
        "mean_ride_min": float(df["ride_min"].mean()),
        # Utilisation = busy time / staff time on duty during opening hours.
        # If the backlog spills past closing this can exceed 100%, which is itself a warning sign.
        "picker_utilisation_pct": float(day.picker_busy_min / day.picker_minutes_on_duty * 100),
        "rider_utilisation_pct": float(day.rider_busy_min / day.rider_minutes_on_duty * 100),
        "orders_per_trip": float(len(df) / day.trips) if day.trips else 0.0,
        "rider_hours": float(day.rider_minutes_on_duty / 60),
        "cost_per_order_inr": float((rider_cost + picker_cost) / len(df)),
    }


LABELS = {
    "orders": ("Orders", "{:,.0f}"),
    "mean_min": ("Mean delivery time", "{:.1f} min"),
    "p50_min": ("Median (p50)", "{:.1f} min"),
    "p90_min": ("p90", "{:.1f} min"),
    "p99_min": ("p99", "{:.1f} min"),
    "on_time_pct": ("Delivered within promise", "{:.1f} %"),
    "mean_wait_pick_min": ("Avg wait for a picker", "{:.2f} min"),
    "mean_wait_rider_min": ("Avg wait for a rider", "{:.2f} min"),
    "mean_ride_min": ("Avg ride time", "{:.2f} min"),
    "picker_utilisation_pct": ("Picker utilisation", "{:.0f} %"),
    "rider_utilisation_pct": ("Rider utilisation", "{:.0f} %"),
    "orders_per_trip": ("Orders per rider trip", "{:.2f}"),
    "rider_hours": ("Rider-hours on duty", "{:,.0f}"),
    "cost_per_order_inr": ("Labour cost per order", "₹{:.1f}"),
}


def format_summary(s: dict) -> str:
    return "\n".join(f"  {LABELS[k][0]:<28}{LABELS[k][1].format(v)}" for k, v in s.items() if k in LABELS)


def hourly_table(day):
    df = day.orders
    g = df.groupby("hour")["total_min"]
    out = g.agg(orders="count", p50=lambda s: s.quantile(0.5), p90=lambda s: s.quantile(0.9))
    out["on_time_pct"] = df.groupby("hour")["total_min"].apply(lambda s: (s <= day.config.promise_min).mean() * 100)
    return out.round(1)


def mean_ci(values, z: float = 1.96) -> tuple[float, float]:
    """Mean and half-width of a ~95% confidence interval across replications."""
    v = np.asarray(values, dtype=float)
    if len(v) < 2:
        return float(v.mean()), float("nan")
    return float(v.mean()), float(z * v.std(ddof=1) / np.sqrt(len(v)))
