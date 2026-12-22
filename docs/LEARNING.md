# Learning notes: darkstore-sim

Tick a box only when you can explain it out loud without looking.

## Read in this order

1. `config.py`: every assumption. Change one number, rerun `darkstore-sim run`, and predict the effect first.
2. `sim.py`: start at `run()`, then each `_on_*` handler. Trace 3 orders by hand with 1 picker and 1 rider.
3. `theory.py`: Erlang C. Work the `erlang_c(2, 1, 3) = 4/9` example on paper.
4. `report.py`: percentiles, utilisation, cost per order.
5. `planner.py`: read the module docstring, then `hourly_roster`, then `repair`.
6. `shifts.py`: the integer program. Write the matrix `a` out by hand for a 4-hour store with 2-hour shifts.
7. `tests/test_sim.py` (M/M/c test, closing-time regression) and `tests/test_shifts_traffic.py` (brute-force check).

## Concepts to be able to explain

- [ ] Discrete-event simulation vs time-stepped simulation
- [ ] Priority queue / heap, and why ties need the counter (`itertools.count`)
- [ ] Poisson process; non-homogeneous Poisson by **thinning**
- [ ] Why `r = R·√U` gives uniform points on a disc (and `R·U` doesn't)
- [ ] Lognormal distribution; mean and coefficient of variation
- [ ] Little's law (L = λW)
- [ ] Utilisation and why queues explode as it approaches 100%
- [ ] M/M/c notation and what Erlang C computes
- [ ] p50 vs p90 vs mean: why companies promise on percentiles
- [ ] Bottleneck analysis (theory of constraints)
- [ ] Overfitting in a planner: tuning seeds vs check seeds, winner's curse, safety margin
- [ ] Nearest-neighbour heuristic for routing (and why it's fine for 2 stops)
- [ ] Linear programming vs integer programming
- [ ] Total unimodularity and the consecutive-ones property: why this integer program is easy
- [ ] Why checking "p90 with zero waiting" tells you when more staff can't help
- [ ] Sampling noise in percentiles: why a p90 from 12 days can move by a minute

## Questions an interviewer could ask

- "How do you know your simulation is correct?" (Erlang C validation + invariants)
- "Why did adding riders not fix the 8 pm peak?"
- "Your roster passed tuning but failed on new days. Why, and what did you change?"
- "What would you need from a real company to make this useful?"
- "How do you know your shift plan is optimal?" (TU argument + brute-force tests)
- "Your planner said a 10-minute promise is impossible in traffic. How did it decide that?"

## Try this

- [ ] Change `radius_km` to 3 and re-plan. How many more riders?
- [ ] Make the evening peak 50% bigger only (edit `DEFAULT_DEMAND`).
- [ ] Add rain: a lower rider speed between 18:00 and 21:00.

## My notes

_(write here as you go)_
