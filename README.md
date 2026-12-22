# darkstore-sim

**A discrete-event simulation and staffing planner for a quick-commerce dark store.**

The model follows an order from arrival to picking, packing, rider dispatch and delivery. A planning layer estimates hourly staffing needs, converts them into practical shifts, and checks the resulting roster against independent simulated days.

![One simulated operating day](docs/day.png)

![Example staffing roster](docs/roster.png)

## Problem being modelled

A daily average can conceal a service-level failure during a peak hour. `darkstore-sim` therefore measures delivery-time distributions hour by hour and models the picker and rider stages separately, so the planner can add capacity where the queue is actually forming.

## Engineering highlights

- **Discrete-event engine:** a priority queue advances directly between order arrivals, picking completions, rider returns and shift events.
- **Two-stage operations model:** FIFO picking and ready-order queues feed rider trips.
- **Service-level planning:** the planner targets a per-hour delivery-time percentile rather than relying only on a daily average.
- **Bottleneck-aware staffing:** staffing additions are directed to the stage with the longer observed wait.
- **Feasibility checks:** detects when travel and handling time alone make a target impossible, even with no queue.
- **Shift optimisation:** converts hourly staffing requirements into whole shifts using an integer optimisation model.
- **Simulation validation:** includes a comparison with the Erlang C result for an M/M/c queue under matching assumptions.

## Quick start

Requires Python 3.10 or newer.

```bash
git clone https://github.com/tanishqtule/darkstore-sim.git
cd darkstore-sim
python -m pip install -e ".[plot]"
```

Run a default day, experiment with staffing and batching, or create a plan:

```bash
darkstore-sim run
darkstore-sim run --riders 18 --batch 2
darkstore-sim run --hourly --chart day.png --csv orders.csv
darkstore-sim plan --target 10 --chart roster.png
darkstore-sim plan --shifts 4,5,6,7,8
```

## Model assumptions

Demand is sampled by hour; basket sizes and handling times are stochastic; delivery locations are sampled within a configurable service area; road distance is estimated from straight-line distance; and rider speed, wages, order fees and staffing rules are explicit configuration inputs.

**The default values are illustrative assumptions, not operational data from Blinkit, Zepto, Instamart or another company.** Change the configuration and rerun the simulation before drawing conclusions from a scenario.

## How planning works

1. Estimate hourly staffing by simulating candidate picker/rider counts.
2. Repair hours that still miss the service-level target when the full day is simulated.
3. Cover the hourly roster with allowed shift lengths while minimising paid hours.
4. Validate the completed shifts on fresh random seeds not used for tuning.

The hourly roster search is heuristic; the shift-covering optimisation is the exact optimisation stage. The README and tests document this distinction.

## Architecture

| Module | Responsibility |
|---|---|
| `config.py` | Explicit assumptions and scenario settings |
| `sim.py` | Discrete-event operating model |
| `report.py` | Delivery, queue and cost statistics |
| `planner.py` | Hourly staffing search and fresh-day validation |
| `shifts.py` | Whole-shift optimisation |
| `theory.py` | Erlang C reference calculation |
| `plot.py` / `cli.py` | Visual reports and command line |

## Tests

```bash
python -m pip install -e ".[dev]"
pytest
```

The suite checks event invariants, queue behaviour, planner outcomes, shift coverage and the theoretical queueing reference case.

## Limitations

The current model represents one store and one operating day at a time. It does not model stockouts, substitutions, cancellations, rider preferences, breaks, weather or detailed road networks. Traffic and wage inputs are simplified assumptions. Near-capacity percentile estimates are stochastic, so a real operational decision would require calibrated data and a conservative safety margin.

## Learning notes

See [`docs/LEARNING.md`](docs/LEARNING.md) for the simulation, queueing and optimisation concepts used in the project.

## License

MIT. See [`LICENSE`](LICENSE).
