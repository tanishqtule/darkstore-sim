"""darkstore-sim command line.

darkstore-sim run                          # one day with default staffing
darkstore-sim run --riders 18 --batch 2    # what if riders carry 2 orders?
darkstore-sim run --demand-scale 1.5       # festival day
darkstore-sim plan --target 10             # hourly roster vs flat staffing
"""

from __future__ import annotations

import argparse
import sys

from .config import TRAFFIC_PROFILES, StoreConfig
from .planner import plan
from .report import format_summary, hourly_table
from .sim import simulate_day


def _config(args) -> StoreConfig:
    changes = {
        "demand_scale": args.demand_scale,
        "max_batch": args.batch,
        "promise_min": args.promise,
        "traffic": TRAFFIC_PROFILES[args.traffic],
    }
    if getattr(args, "pickers", None) is not None:
        changes["pickers"] = args.pickers
    if getattr(args, "riders", None) is not None:
        changes["riders"] = args.riders
    if args.radius is not None:
        changes["radius_km"] = args.radius
    return StoreConfig().with_(**changes)


def build_parser():
    p = argparse.ArgumentParser(prog="darkstore-sim", description="Simulate a 10-minute-delivery dark store.")
    sub = p.add_subparsers(dest="cmd", required=True)

    def common(sp):
        sp.add_argument("--demand-scale", type=float, default=1.0, help="multiply the default demand curve")
        sp.add_argument("--batch", type=int, default=1, help="max orders per rider trip (default 1)")
        sp.add_argument("--radius", type=float, help="delivery radius in km (default 2.0)")
        sp.add_argument("--promise", type=float, default=10.0, help="delivery promise in minutes")
        sp.add_argument(
            "--traffic",
            choices=TRAFFIC_PROFILES,
            default="none",
            help="'peak' slows riders at commute and evening hours (default: none)",
        )

    r = sub.add_parser("run", help="simulate one day")
    common(r)
    r.add_argument("--pickers", type=int)
    r.add_argument("--riders", type=int)
    r.add_argument("--seed", type=int, default=1)
    r.add_argument("--hourly", action="store_true", help="also print an hour-by-hour table")
    r.add_argument("--chart", help="save a PNG chart here")
    r.add_argument("--csv", help="save every order to this CSV")

    pl = sub.add_parser("plan", help="build an hourly staffing roster")
    common(pl)
    pl.add_argument("--target", type=float, default=10.0, help="p90 target in minutes for every hour")
    pl.add_argument(
        "--replications", type=int, default=12, help="simulated days used to tune (more = slower, more robust)"
    )
    pl.add_argument("--margin", type=float, default=0.8, help="tune to target minus this many minutes (default 0.8)")
    pl.add_argument(
        "--shifts",
        default="4,8",
        help="allowed shift lengths in hours, e.g. 4,8 or 4,5,6,7,8; 'none' to skip (default 4,8)",
    )
    pl.add_argument("--chart", help="save a PNG of the roster here")
    return p


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    try:
        cfg = _config(args)
        if args.cmd == "run":
            day = simulate_day(cfg, seed=args.seed)
            staff = f"{cfg.pickers} pickers, {cfg.riders} riders, batch {cfg.max_batch}"
            print(f"One simulated day ({staff}, demand x{cfg.demand_scale:g}, seed {args.seed})")
            print(format_summary(day.summary))
            if args.hourly:
                print()
                print(hourly_table(day).to_string())
            if args.csv:
                day.orders.to_csv(args.csv, index=False)
                print(f"\norders saved to {args.csv}")
            if args.chart:
                from .plot import day_chart

                day_chart(day, args.chart)
                print(f"chart saved to {args.chart}")
        else:
            print("Planning... (simulating many days, takes ~20-40 s)", file=sys.stderr)
            lengths = None if args.shifts == "none" else tuple(int(x) for x in args.shifts.split(","))
            result = plan(
                cfg,
                target_p90=args.target,
                replications=args.replications,
                safety_margin_min=args.margin,
                shift_lengths=lengths,
            )
            print(result.summary(cfg))
            if args.chart:
                from .plot import roster_chart

                roster_chart(result, cfg, args.chart)
                print(f"\nchart saved to {args.chart}")
    except ValueError as exc:
        print(f"darkstore-sim: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
