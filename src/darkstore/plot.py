"""Charts. matplotlib is imported lazily so the simulator works without it."""

from __future__ import annotations


def _plt():
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    return plt


def _tidy(ax, hours=None):
    ax.spines[["top", "right"]].set_visible(False)
    ax.grid(alpha=0.25, axis="y")
    if hours is not None:
        ticks = [h for h in hours if h % 2 == 0]
        ax.set_xticks(ticks, [f"{h:02d}" for h in ticks])


def day_chart(day, path: str) -> None:
    from .report import hourly_table

    plt = _plt()
    table = hourly_table(day)
    promise = day.config.promise_min
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(12, 4.2), gridspec_kw={"width_ratios": [3, 2]})

    ax1.bar(table.index, table["orders"], color="#c9d6e8", label="orders placed")
    ax1.set_xlabel("hour of day")
    ax1.set_ylabel("orders")
    ax1b = ax1.twinx()
    ax1b.plot(table.index, table["p90"], color="#c0392b", marker="o", ms=3, label="p90 delivery (min)")
    ax1b.axhline(promise, color="#c0392b", ls=":", lw=1)
    ax1b.set_ylabel("p90 delivery time (min)")
    ax1b.set_ylim(0, max(table["p90"].max(), promise) * 1.2)
    ax1.set_title("Demand and p90 delivery time by hour", fontsize=10, loc="left")
    _tidy(ax1, list(table.index))
    ax1b.spines[["top"]].set_visible(False)

    total = day.orders["total_min"]
    ax2.hist(total, bins=40, color="#5b7db1")
    ax2.axvline(promise, color="#c0392b", ls=":", lw=1.2)
    ax2.text(promise, ax2.get_ylim()[1] * 0.92, f" {promise:g}-min promise", color="#c0392b", fontsize=8)
    ax2.set_xlabel("minutes from order to doorstep")
    ax2.set_title(f"All {len(total):,} orders", fontsize=10, loc="left")
    _tidy(ax2)

    fig.tight_layout()
    fig.savefig(path, dpi=130)
    plt.close(fig)


def roster_chart(plan, cfg, path: str) -> None:
    plt = _plt()
    o, c = plan.open_hours
    hours = list(range(o, c))
    demand = [cfg.hourly_orders[h] * cfg.demand_scale for h in hours]

    fig, ax = plt.subplots(figsize=(11, 4.2))
    ax.bar(hours, demand, color="#e4e9f2", label="expected orders/hour")
    ax.set_ylabel("orders per hour")
    ax.set_xlabel("hour of day")
    ax2 = ax.twinx()
    ax2.step(hours, [plan.riders[h] for h in hours], where="mid", color="#2c6fbb", lw=2, label="riders (roster)")
    ax2.step(hours, [plan.pickers[h] for h in hours], where="mid", color="#e67e22", lw=2, label="pickers (roster)")
    ax2.axhline(plan.flat_riders, color="#2c6fbb", ls="--", lw=1, label="riders (flat)")
    ax2.axhline(plan.flat_pickers, color="#e67e22", ls="--", lw=1, label="pickers (flat)")
    ax2.set_ylabel("staff on duty")
    ax2.set_ylim(0, plan.flat_riders * 1.25)
    lines = ax.get_legend_handles_labels()
    lines2 = ax2.get_legend_handles_labels()
    ax2.legend(lines[0] + lines2[0], lines[1] + lines2[1], frameon=False, fontsize=8, loc="upper left")
    ax.set_title(f"Hourly roster for p90 ≤ {plan.target_p90:g} min in every hour", fontsize=10, loc="left")
    _tidy(ax, hours)
    ax2.spines[["top"]].set_visible(False)
    fig.tight_layout()
    fig.savefig(path, dpi=130)
    plt.close(fig)
