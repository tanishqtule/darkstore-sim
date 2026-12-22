"""Discrete-event simulation of one dark store for one day.

Instead of stepping through time minute by minute, the simulation jumps from
event to event. Events sit in a priority queue (a heap) ordered by time:

    ARRIVAL    a customer places an order
    PICK_DONE  a picker finishes packing an order
    RIDER_BACK a rider returns to the store
    SHIFT      top of the hour: staffing levels may change

Each handler updates the state and schedules future events. Time is measured
in minutes since midnight.
"""

from __future__ import annotations

import heapq
import itertools
import math
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import numpy as np
import pandas as pd

from .config import StoreConfig

ARRIVAL, PICK_DONE, RIDER_BACK, SHIFT = "arrival", "pick_done", "rider_back", "shift"


@dataclass
class Order:
    id: int
    placed: float
    items: int
    x_km: float  # drop location relative to the store
    y_km: float
    pick_start: float = math.nan
    pick_end: float = math.nan
    dispatched: float = math.nan
    delivered: float = math.nan
    batch_size: int = 0

    @property
    def straight_km(self) -> float:
        return math.hypot(self.x_km, self.y_km)


@dataclass
class DayResult:
    config: StoreConfig
    orders: pd.DataFrame
    picker_busy_min: float
    rider_busy_min: float
    rider_trip_km: float
    trips: int
    picker_minutes_on_duty: float
    rider_minutes_on_duty: float
    summary: dict = field(default_factory=dict)


class Simulation:
    def __init__(self, config: StoreConfig, seed: int = 0, last_order_minute: float | None = None):
        config.validate()
        # Optional early stop for arrivals; the planner uses it to simulate only part of a day.
        self.last_order_minute = last_order_minute
        self.cfg = config
        self.rng = np.random.default_rng(seed)
        self._events: list = []
        self._tie = itertools.count()  # breaks ties so equal times never compare payloads

        self.now = 0.0
        # Capacity can change every hour, so track "how many are busy" rather than "how many are free".
        # If capacity drops below busy, nobody new starts until enough people finish.
        self.picker_capacity = config.staff_at("pickers", 0)
        self.rider_capacity = config.staff_at("riders", 0)
        self.pickers_busy = 0
        self.riders_out = 0
        self.pick_queue: deque[Order] = deque()
        self.ready: deque[Order] = deque()
        self.orders: list[Order] = []

        self.picker_busy = 0.0
        self.rider_busy = 0.0
        self.trip_km = 0.0
        self.trips = 0

    # -- event queue ----------------------------------------------------------

    def schedule(self, at: float, kind: str, payload=None) -> None:
        heapq.heappush(self._events, (at, next(self._tie), kind, payload))

    # -- random draws ---------------------------------------------------------

    def _next_arrival(self, after: float) -> float | None:
        """Next arrival of a non-homogeneous Poisson process, by thinning.

        Draw candidate times at the peak rate, keep each one with probability
        rate(t) / peak. Accepted points follow the hourly demand curve exactly.
        """
        peak = max(self.cfg.rate_per_min(h * 60) for h in range(24))
        if peak == 0:
            return None
        t = after
        end: float = self.cfg.hours_open[1] * 60
        if self.last_order_minute is not None:
            end = min(end, self.last_order_minute)
        while True:
            t += self.rng.exponential(1 / peak)
            if t >= end:
                return None
            if self.rng.random() < self.cfg.rate_per_min(t) / peak:
                return t

    def _items(self) -> int:
        # Geometric distribution: many small baskets, a few large ones. Minimum 1.
        return int(self.rng.geometric(1 / self.cfg.mean_items))

    def _drop_point(self) -> tuple[float, float]:
        # Uniform over a disc: radius = R * sqrt(U), otherwise points bunch near the centre.
        r = self.cfg.radius_km * math.sqrt(self.rng.random())
        theta = self.rng.uniform(0, 2 * math.pi)
        return r * math.cos(theta), r * math.sin(theta)

    def _pick_minutes(self, items: int) -> float:
        mean_s = self.cfg.pick_base_s + self.cfg.pick_per_item_s * items
        if self.cfg.pick_distribution == "exponential":
            return self.rng.exponential(mean_s) / 60
        # Lognormal with the requested mean and coefficient of variation.
        sigma2 = math.log(1 + self.cfg.pick_time_cv**2)
        mu = math.log(mean_s) - sigma2 / 2
        return self.rng.lognormal(mu, math.sqrt(sigma2)) / 60

    def _travel_min(self, km_straight: float) -> float:
        # Speed for the hour the rider sets off; a trip is short enough to ignore changes mid-ride.
        speed = self.cfg.rider_speed_kmph * self.cfg.traffic[int(self.now // 60) % 24]
        return km_straight * self.cfg.road_factor / speed * 60

    # -- handlers -------------------------------------------------------------

    def _on_arrival(self, _payload) -> None:
        x, y = self._drop_point()
        order = Order(id=len(self.orders), placed=self.now, items=self._items(), x_km=x, y_km=y)
        self.orders.append(order)
        self.pick_queue.append(order)
        self._start_picks()
        nxt = self._next_arrival(self.now)
        if nxt is not None:
            self.schedule(nxt, ARRIVAL)

    def _start_picks(self) -> None:
        while self.pickers_busy < self.picker_capacity and self.pick_queue:
            order = self.pick_queue.popleft()
            self.pickers_busy += 1
            order.pick_start = self.now
            duration = self._pick_minutes(order.items)
            self.picker_busy += duration
            self.schedule(self.now + duration, PICK_DONE, order)

    def _on_pick_done(self, order: Order) -> None:
        order.pick_end = self.now
        self.pickers_busy -= 1
        self.ready.append(order)
        self._start_picks()
        self._dispatch()

    def _choose_batch(self) -> list[Order]:
        """Oldest ready order first, then add the nearest other ready orders that are close enough."""
        first = self.ready.popleft()
        batch = [first]
        if self.cfg.max_batch > 1 and self.ready:
            candidates = sorted(
                self.ready,
                key=lambda o: math.hypot(o.x_km - first.x_km, o.y_km - first.y_km),
            )
            for o in candidates:
                if len(batch) >= self.cfg.max_batch:
                    break
                if math.hypot(o.x_km - first.x_km, o.y_km - first.y_km) <= self.cfg.batch_radius_km:
                    batch.append(o)
                    self.ready.remove(o)
        return batch

    @staticmethod
    def _route(batch: list[Order]) -> list[Order]:
        """Nearest-neighbour route starting from the store. Fine for 2-3 stops."""
        route, x, y, left = [], 0.0, 0.0, list(batch)
        while left:
            nxt = min(left, key=lambda o: math.hypot(o.x_km - x, o.y_km - y))
            route.append(nxt)
            left.remove(nxt)
            x, y = nxt.x_km, nxt.y_km
        return route

    def _dispatch(self) -> None:
        while self.riders_out < self.rider_capacity and self.ready:
            batch = self._choose_batch()
            self.riders_out += 1
            t, x, y, km = self.now, 0.0, 0.0, 0.0
            for order in self._route(batch):
                leg = math.hypot(order.x_km - x, order.y_km - y)
                km += leg
                t += self._travel_min(leg) + self.cfg.handover_min
                order.dispatched = self.now
                order.delivered = t
                order.batch_size = len(batch)
                x, y = order.x_km, order.y_km
            back = math.hypot(x, y)
            km += back
            t += self._travel_min(back)
            self.rider_busy += t - self.now
            self.trip_km += km * self.cfg.road_factor
            self.trips += 1
            self.schedule(t, RIDER_BACK)

    def _on_rider_back(self, _payload) -> None:
        self.riders_out -= 1
        self._dispatch()

    def _on_shift(self, hour: int) -> None:
        # After closing, the last shift stays until the backlog is cleared.
        staffed_hour = min(hour, self.cfg.hours_open[1] - 1)
        self.picker_capacity = self.cfg.staff_at("pickers", staffed_hour * 60)
        self.rider_capacity = self.cfg.staff_at("riders", staffed_hour * 60)
        self._start_picks()
        self._dispatch()
        if hour < 23:
            self.schedule((hour + 1) * 60, SHIFT, hour + 1)

    # -- main loop ------------------------------------------------------------

    def run(self) -> DayResult:
        handlers: dict[str, Callable[[Any], None]] = {
            ARRIVAL: self._on_arrival,
            PICK_DONE: self._on_pick_done,
            RIDER_BACK: self._on_rider_back,
            SHIFT: self._on_shift,
        }
        self.schedule(0, SHIFT, 0)
        first = self._next_arrival(self.cfg.hours_open[0] * 60)
        if first is not None:
            self.schedule(first, ARRIVAL)
        while self._events:
            self.now, _, kind, payload = heapq.heappop(self._events)
            handlers[kind](payload)
            # Stop once the only thing left is the hourly shift clock.
            if all(e[2] == SHIFT for e in self._events) and not self.pick_queue and not self.ready:
                break
        if self.pick_queue or self.ready:
            raise RuntimeError("simulation ended with undelivered orders")  # should be impossible

        df = pd.DataFrame([vars(o) for o in self.orders])
        if len(df):
            df["total_min"] = df["delivered"] - df["placed"]
            df["wait_pick_min"] = df["pick_start"] - df["placed"]
            df["pick_min"] = df["pick_end"] - df["pick_start"]
            df["wait_rider_min"] = df["dispatched"] - df["pick_end"]
            df["ride_min"] = df["delivered"] - df["dispatched"]
            df["hour"] = (df["placed"] // 60).astype(int)
        open_h, close_h = self.cfg.hours_open
        hours = range(open_h, close_h)
        result = DayResult(
            config=self.cfg,
            orders=df,
            picker_busy_min=self.picker_busy,
            rider_busy_min=self.rider_busy,
            rider_trip_km=self.trip_km,
            trips=self.trips,
            picker_minutes_on_duty=sum(self.cfg.staff_at("pickers", h * 60) for h in hours) * 60,
            rider_minutes_on_duty=sum(self.cfg.staff_at("riders", h * 60) for h in hours) * 60,
        )
        from .report import summarize

        result.summary = summarize(result)
        return result


def simulate_day(config: StoreConfig, seed: int = 0, last_order_minute: float | None = None) -> DayResult:
    return Simulation(config, seed, last_order_minute).run()
