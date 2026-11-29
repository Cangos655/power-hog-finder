"""Hourly recalculation from the recorder's long-term statistics."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta
import logging

from homeassistant.components.recorder import get_instance
from homeassistant.components.recorder.statistics import statistics_during_period
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator
from homeassistant.util import dt as dt_util

from .calc import (
    DeviceCost,
    RankedDevice,
    device_cost,
    hourly_kwh_from_power,
    price_to_eur_per_kwh,
    rank_devices,
)
from .const import (
    CONF_ENERGY_ENTITY,
    CONF_NAME,
    CONF_POWER_ENTITY,
    CONF_PRICE,
    CONF_PRICE_ENTITY,
    CONF_WINDOW_DAYS,
    DEFAULT_PRICE,
    DEFAULT_WINDOW_DAYS,
    DOMAIN,
    SUBENTRY_DEVICE,
    UPDATE_INTERVAL_MINUTES,
)

_LOGGER = logging.getLogger(__name__)


@dataclass
class HogData:
    """Result of one calculation run."""

    devices: dict[str, RankedDevice]  # by subentry id, only devices with data
    ranking: list[RankedDevice]
    fixed_price: float  # currency/kWh
    price_source: str  # "fixed", "sensor_history" or "sensor_current"
    window_days: int
    calculated_at: str


def _ts(value) -> float:
    """Statistics rows carry the hour start as a Unix timestamp (float)."""
    return value.timestamp() if hasattr(value, "timestamp") else float(value)


class PowerHogCoordinator(DataUpdateCoordinator[HogData]):
    """Calculates every device's cost once an hour."""

    config_entry: ConfigEntry

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=timedelta(minutes=UPDATE_INTERVAL_MINUTES),
        )

    @property
    def settings(self) -> dict:
        return {**self.config_entry.data, **self.config_entry.options}

    async def _async_update_data(self) -> HogData:
        settings = self.settings
        window_days = int(settings.get(CONF_WINDOW_DAYS, DEFAULT_WINDOW_DAYS))
        fixed_price = price_to_eur_per_kwh(
            float(settings.get(CONF_PRICE, DEFAULT_PRICE)), "ct/kWh"
        )
        price_entity = settings.get(CONF_PRICE_ENTITY)

        devices = {
            sub_id: sub
            for sub_id, sub in self.config_entry.subentries.items()
            if sub.subentry_type == SUBENTRY_DEVICE
        }
        energy_ids = {
            sub.data[CONF_ENERGY_ENTITY]
            for sub in devices.values()
            if sub.data.get(CONF_ENERGY_ENTITY)
        }
        power_ids = {
            sub.data[CONF_POWER_ENTITY]
            for sub in devices.values()
            if sub.data.get(CONF_POWER_ENTITY) and not sub.data.get(CONF_ENERGY_ENTITY)
        }

        # Full hours only: the running hour has no statistics yet.
        end = dt_util.utcnow().replace(minute=0, second=0, microsecond=0)
        start = end - timedelta(days=window_days)
        recorder = get_instance(self.hass)

        stats: dict = {}
        if energy_ids:
            stats.update(
                await recorder.async_add_executor_job(
                    statistics_during_period, self.hass, start, end, energy_ids,
                    "hour", {"energy": "kWh"}, {"change"},
                )
            )
        if power_ids:
            stats.update(
                await recorder.async_add_executor_job(
                    statistics_during_period, self.hass, start, end, power_ids,
                    "hour", {"power": "W"}, {"mean"},
                )
            )

        hourly_price: dict[float, float] = {}
        price_source = "fixed"
        if price_entity:
            price_unit = None
            state = self.hass.states.get(price_entity)
            if state is not None:
                price_unit = state.attributes.get("unit_of_measurement")
            price_rows = (
                await recorder.async_add_executor_job(
                    statistics_during_period, self.hass, start, end, {price_entity},
                    "hour", None, {"mean"},
                )
            ).get(price_entity, [])
            hourly_price = {
                _ts(row["start"]): price_to_eur_per_kwh(row["mean"], price_unit)
                for row in price_rows
                if row.get("mean") is not None
            }
            if hourly_price:
                price_source = "sensor_history"
                # hours before the price history started use the average
                fixed_price = sum(hourly_price.values()) / len(hourly_price)
            elif state is not None:
                try:
                    fixed_price = price_to_eur_per_kwh(float(state.state), price_unit)
                    price_source = "sensor_current"
                except (TypeError, ValueError):
                    _LOGGER.debug("Price sensor %s has no usable value", price_entity)

        results: list[RankedDevice] = []
        for sub_id, sub in devices.items():
            energy_id = sub.data.get(CONF_ENERGY_ENTITY)
            power_id = sub.data.get(CONF_POWER_ENTITY)
            cost: DeviceCost | None = None
            if energy_id:
                hourly = {
                    _ts(row["start"]): row.get("change")
                    for row in stats.get(energy_id, [])
                }
                # Hours without a row (sensor unavailable, e.g. an appliance
                # that drops off the network) are counted: their consumption
                # is in the next row's change.
                span = (end.timestamp() - min(hourly)) / 3600 if hourly else None
                cost = device_cost(
                    hourly, fixed_price, hourly_price, source="energy", span_hours=span
                )
            elif power_id:
                hourly = hourly_kwh_from_power(
                    {_ts(row["start"]): row.get("mean") for row in stats.get(power_id, [])}
                )
                cost = device_cost(hourly, fixed_price, hourly_price, source="power")
            if cost is None:
                continue
            results.append(
                RankedDevice(
                    key=sub_id,
                    name=sub.data.get(CONF_NAME) or sub.title,
                    cost=cost,
                    extra={"entity_id": energy_id or power_id},
                )
            )

        ranking = rank_devices(results)
        return HogData(
            devices={d.key: d for d in ranking},
            ranking=ranking,
            fixed_price=fixed_price,
            price_source=price_source,
            window_days=window_days,
            calculated_at=dt_util.utcnow().isoformat(),
        )
