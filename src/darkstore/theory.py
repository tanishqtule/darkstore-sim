"""Closed-form queueing results used to check the simulator.

An M/M/c queue has Poisson arrivals (rate lam), exponential service times
(rate mu per server) and c servers. Its average waiting time has an exact
formula (Erlang C). If our simulation is set up the same way, its average
picker wait must match this formula. That's how we know the event engine
is correct, not just plausible-looking.
"""

from __future__ import annotations

import math


def erlang_c(lam: float, mu: float, c: int) -> float:
    """Probability an arriving customer has to wait (all c servers busy)."""
    a = lam / mu  # offered load in "servers' worth" of work
    rho = a / c
    if rho >= 1:
        return 1.0
    # Sum computed iteratively to avoid huge factorials.
    term, total = 1.0, 1.0
    for k in range(1, c):
        term *= a / k
        total += term
    top = term * a / c / (1 - rho)  # a^c / c! / (1 - rho)
    return top / (total + top)


def mmc_mean_wait(lam: float, mu: float, c: int) -> float:
    """Expected time in queue (before service starts), same time unit as 1/lam."""
    if lam / (c * mu) >= 1:
        return math.inf
    return erlang_c(lam, mu, c) / (c * mu - lam)
