"""Cost calculation for Power Hog Finder.

Pure functions without Home Assistant imports, so they can be tested on
their own. All series are keyed by the start of the hour (any hashable key,
the coordinator uses Unix timestamps).
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .const import DAYS_PER_MONTH, DAYS_PER_YEAR


@dataclass
class DeviceCost:
    """Average consumption and cost of one device."""

    kwh_day: float
    cost_day: float
    hours: int  # hours of data the average is based on
    source: str  # "energy" or "power"
    dynamic_price: bool = False

    @property
    def cost_month(self) -> float:
        return self.cost_day * DAYS_PER_MONTH

    @property
    def cost_year(self) -> float:
        return self.cost_day * DAYS_PER_YEAR


@dataclass
class RankedDevice:
    """A device's cost plus its place in the ranking."""

    key: str
    name: str
    cost: DeviceCost
    rank: int = 0
    share: float = 0.0  # percent of the total cost per day
    extra: dict = field(default_factory=dict)


def price_to_eur_per_kwh(value: float, unit: str | None) -> float:
    """Convert a price to currency/kWh.

    Accepts e.g. "EUR/kWh", "€/kWh", "ct/kWh", "Cent/kWh", "EUR/MWh".
    Without a unit the value is taken as currency/kWh.
    """
    u = (unit or "").strip().lower()
    if u.startswith(("ct", "cent", "c/")):
        value = value / 100
    if u.endswith("/mwh"):
        value = value / 1000
    elif u.endswith("/wh"):
        value = value * 1000
    return value


def hourly_kwh_from_power(mean_watts: dict) -> dict:
    """Turn hourly mean power (W) into energy per hour (kWh)."""
    return {
        hour: max(watts, 0.0) / 1000
        for hour, watts in mean_watts.items()
        if watts is not None
    }


def device_cost(
    hourly_kwh: dict,
    fixed_price: float,
    hourly_price: dict | None = None,
    source: str = "energy",
    span_hours: float | None = None,
) -> DeviceCost | None:
    """Average daily consumption and cost from hourly energy.

    fixed_price is in currency/kWh and is used for every hour that has no
    entry in hourly_price (or for all hours when hourly_price is empty).
    Negative hourly changes (meter reset) are ignored.

    span_hours: the hours the data covers. For a meter (energy sensor) the
    consumption of hours without a row (sensor unavailable) shows up in the
    next row, so the average must be taken over the whole span, not over the
    rows. Without it the number of rows is used (power sensors, where a
    missing hour really is unknown).
    Returns None when there is no data.
    """
    values = {h: v for h, v in hourly_kwh.items() if v is not None}
    if not values:
        return None

    prices = hourly_price or {}
    kwh_total = 0.0
    cost_total = 0.0
    priced_dynamically = 0
    for hour, kwh in values.items():
        kwh = max(kwh, 0.0)
        price = prices.get(hour)
        if price is None:
            price = fixed_price
        else:
            priced_dynamically += 1
        kwh_total += kwh
        cost_total += kwh * price

    hours = max(span_hours or 0, len(values))
    return DeviceCost(
        kwh_day=kwh_total / hours * 24,
        cost_day=cost_total / hours * 24,
        hours=round(hours),
        source=source,
        dynamic_price=priced_dynamically > 0,
    )


def rank_devices(devices: list[RankedDevice]) -> list[RankedDevice]:
    """Sort by cost per day (highest first) and fill rank and share."""
    ranked = sorted(devices, key=lambda d: d.cost.cost_day, reverse=True)
    total = sum(d.cost.cost_day for d in ranked)
    for index, device in enumerate(ranked, start=1):
        device.rank = index
        device.share = (device.cost.cost_day / total * 100) if total > 0 else 0.0
    return ranked
