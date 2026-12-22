"""Every assumption the model makes lives in this one dataclass.

None of these numbers come from Blinkit, Zepto, Instamart or any other
company. They are round, plausible guesses so the model has something to run
on. Change them to match whatever store you are thinking about.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace

# Orders per hour, index 0 = 00:00-01:00. Shape: quiet night, breakfast bump,
# lunch bump, big evening peak. About 1,400 orders a day in total.
DEFAULT_DEMAND = [
    10,
    4,
    2,
    1,
    1,
    2,
    10,
    45,  # 00-08
    80,
    75,
    60,
    60,
    70,
    80,
    65,
    55,  # 08-16
    60,
    80,
    110,
    130,
    125,
    110,
    80,
    40,  # 16-24
]


# Hourly speed multipliers. "peak" is a guess at Indian city traffic: slower in
# the morning commute and much slower in the evening, which is also when demand
# peaks. Not measured data.
TRAFFIC_PROFILES: dict[str, tuple[float, ...]] = {
    "none": (1.0,) * 24,
    "peak": tuple(
        0.75 if h in (8, 9, 10) else 0.65 if h in (18, 19, 20) else 0.85 if h in (17, 21) else 1.0 for h in range(24)
    ),
}


@dataclass(frozen=True)
class StoreConfig:
    # Demand
    hourly_orders: tuple[float, ...] = tuple(DEFAULT_DEMAND)
    demand_scale: float = 1.0  # 1.5 = festival day

    # Staff. Either one number for the whole day, or 24 numbers (one per hour).
    pickers: int | tuple[int, ...] = 4
    riders: int | tuple[int, ...] = 24

    # Picking: base time per order plus time per item, with random variation.
    pick_base_s: float = 45.0
    pick_per_item_s: float = 10.0
    pick_time_cv: float = 0.3  # coefficient of variation (std / mean)
    pick_distribution: str = "lognormal"  # or "exponential" (used to validate against queueing theory)
    mean_items: float = 5.0

    # Delivery
    radius_km: float = 2.0
    road_factor: float = 1.3  # road distance / straight-line distance
    rider_speed_kmph: float = 25.0  # two-wheeler in city traffic
    # Speed multiplier for each hour (1.0 = normal). See TRAFFIC_PROFILES.
    traffic: tuple[float, ...] = (1.0,) * 24
    handover_min: float = 1.0  # parking, gate, handing over
    max_batch: int = 1  # orders one rider may carry per trip
    batch_radius_km: float = 0.8  # only batch orders whose drop points are this close

    # Service promise
    promise_min: float = 10.0

    # Money (INR). Rough guesses, change freely.
    rider_pay_per_order: float = 25.0
    rider_pay_per_trip_km: float = 4.0
    rider_pay_per_hour: float = 50.0  # login guarantee, paid whether or not there are orders
    picker_wage_per_hour: float = 110.0
    hours_open: tuple[int, int] = field(default=(6, 24))

    def with_(self, **changes) -> StoreConfig:
        return replace(self, **changes)

    def rate_per_min(self, minute: float) -> float:
        """Order arrival rate (orders per minute) at a given minute of the day."""
        open_h, close_h = self.hours_open
        hour = int(minute // 60) % 24
        if not open_h <= hour < close_h:
            return 0.0
        return self.hourly_orders[hour] * self.demand_scale / 60.0

    def staff_at(self, role: str, minute: float) -> int:
        """Number of pickers or riders on duty at a given minute."""
        value = getattr(self, role)
        if isinstance(value, int):
            return value
        return int(value[int(minute // 60) % 24])

    def validate(self) -> None:
        if len(self.hourly_orders) != 24:
            raise ValueError("hourly_orders needs 24 values")
        open_h, close_h = self.hours_open
        for role in ("pickers", "riders"):
            value = getattr(self, role)
            if isinstance(value, int):
                if value < 1:
                    raise ValueError(f"need at least one of: {role}")
            else:
                if len(value) != 24 or any(v < 0 for v in value):
                    raise ValueError(f"{role} schedule needs 24 non-negative values")
                if any(value[h] < 1 for h in range(open_h, close_h)):
                    raise ValueError(f"{role} schedule has an open hour with nobody on duty")
        if self.max_batch < 1:
            raise ValueError("max_batch must be >= 1")
        if len(self.traffic) != 24 or any(t <= 0 for t in self.traffic):
            raise ValueError("traffic needs 24 positive speed multipliers")
        if self.pick_distribution not in {"lognormal", "exponential"}:
            raise ValueError("pick_distribution must be 'lognormal' or 'exponential'")
        if not 0 <= self.hours_open[0] < self.hours_open[1] <= 24:
            raise ValueError("hours_open must be (open, close) within 0..24")
