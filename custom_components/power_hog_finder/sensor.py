"""Sensors: cost per device, the total and the biggest power hog."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .calc import RankedDevice
from .const import DOMAIN, SUBENTRY_DEVICE
from .coordinator import HogData, PowerHogCoordinator

PERIODS = ("day", "month", "year")


@dataclass(frozen=True, kw_only=True)
class DeviceSensorDescription(SensorEntityDescription):
    value: Callable[[RankedDevice], float]
    monetary: bool = True


DEVICE_SENSORS: tuple[DeviceSensorDescription, ...] = (
    DeviceSensorDescription(
        key="cost_day", translation_key="cost_day", value=lambda d: d.cost.cost_day
    ),
    DeviceSensorDescription(
        key="cost_month", translation_key="cost_month", value=lambda d: d.cost.cost_month
    ),
    DeviceSensorDescription(
        key="cost_year", translation_key="cost_year", value=lambda d: d.cost.cost_year
    ),
    DeviceSensorDescription(
        key="kwh_day",
        translation_key="kwh_day",
        value=lambda d: d.cost.kwh_day,
        monetary=False,
        native_unit_of_measurement="kWh/d",
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=2,
        icon="mdi:lightning-bolt",
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    coordinator: PowerHogCoordinator = entry.runtime_data
    currency = hass.config.currency

    async_add_entities(
        [HogTotalSensor(coordinator, currency), TopHogSensor(coordinator)]
    )
    for sub_id, sub in entry.subentries.items():
        if sub.subentry_type != SUBENTRY_DEVICE:
            continue
        async_add_entities(
            [
                DeviceCostSensor(coordinator, sub_id, sub.title, desc, currency)
                for desc in DEVICE_SENSORS
            ],
            config_subentry_id=sub_id,
        )


class _Base(CoordinatorEntity[PowerHogCoordinator], SensorEntity):
    _attr_has_entity_name = True


class DeviceCostSensor(_Base):
    """One value (cost per period or kWh per day) of one device."""

    entity_description: DeviceSensorDescription

    def __init__(
        self,
        coordinator: PowerHogCoordinator,
        subentry_id: str,
        name: str,
        description: DeviceSensorDescription,
        currency: str,
    ) -> None:
        super().__init__(coordinator)
        self.entity_description = description
        self._subentry_id = subentry_id
        self._attr_unique_id = f"{subentry_id}_{description.key}"
        if description.monetary:
            self._attr_device_class = SensorDeviceClass.MONETARY
            self._attr_native_unit_of_measurement = currency
            self._attr_suggested_display_precision = 2
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, subentry_id)},
            name=name,
            manufacturer="Power Hog Finder",
            model="Device cost",
            entry_type=DeviceEntryType.SERVICE,
        )

    @property
    def _device(self) -> RankedDevice | None:
        data = self.coordinator.data
        return data.devices.get(self._subentry_id) if data else None

    @property
    def native_value(self) -> float | None:
        device = self._device
        return None if device is None else round(self.entity_description.value(device), 4)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        device = self._device
        if device is None or self.entity_description.key != "cost_day":
            return None
        return {
            "rank": device.rank,
            "share": round(device.share, 1),
            "data_hours": device.cost.hours,
            "source": device.cost.source,
            "source_entity": device.extra.get("entity_id"),
        }


def _service_device(coordinator: PowerHogCoordinator) -> DeviceInfo:
    return DeviceInfo(
        identifiers={(DOMAIN, coordinator.config_entry.entry_id)},
        name="Power Hog Finder",
        manufacturer="Power Hog Finder",
        model="Overview",
        entry_type=DeviceEntryType.SERVICE,
    )


class HogTotalSensor(_Base):
    """Total cost per month; carries the ranking the card reads."""

    _attr_translation_key = "total_month"
    _attr_device_class = SensorDeviceClass.MONETARY
    _attr_suggested_display_precision = 2

    def __init__(self, coordinator: PowerHogCoordinator, currency: str) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{coordinator.config_entry.entry_id}_total_month"
        self._attr_native_unit_of_measurement = currency
        self._attr_device_info = _service_device(coordinator)

    @property
    def native_value(self) -> float | None:
        data: HogData | None = self.coordinator.data
        if not data or not data.ranking:
            return None
        return round(sum(d.cost.cost_month for d in data.ranking), 2)

    @callback
    def _cost_entity_ids(self) -> dict[str, str | None]:
        registry = er.async_get(self.hass)
        return {
            key: registry.async_get_entity_id("sensor", DOMAIN, f"{key}_cost_day")
            for key in self.coordinator.data.devices
        }

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        data: HogData | None = self.coordinator.data
        if data is None:
            return None
        entity_ids = self._cost_entity_ids()
        return {
            "power_hog_finder": True,  # lets the card find this sensor
            "currency": self.hass.config.currency,
            "window_days": data.window_days,
            "price_per_kwh": round(data.fixed_price, 4),
            "price_source": data.price_source,
            "calculated_at": data.calculated_at,
            "configured_devices": sum(
                1
                for sub in self.coordinator.config_entry.subentries.values()
                if sub.subentry_type == SUBENTRY_DEVICE
            ),
            "devices": [
                {
                    "name": d.name,
                    "rank": d.rank,
                    "share": round(d.share, 1),
                    "kwh_day": round(d.cost.kwh_day, 3),
                    "cost_day": round(d.cost.cost_day, 4),
                    "cost_month": round(d.cost.cost_month, 2),
                    "cost_year": round(d.cost.cost_year, 2),
                    "data_hours": d.cost.hours,
                    "entity_id": entity_ids.get(d.key),
                }
                for d in data.ranking
            ],
        }


class TopHogSensor(_Base):
    """Name of the device that costs the most."""

    _attr_translation_key = "top_hog"
    _attr_icon = "mdi:pig-variant"

    def __init__(self, coordinator: PowerHogCoordinator) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{coordinator.config_entry.entry_id}_top_hog"
        self._attr_device_info = _service_device(coordinator)

    @property
    def native_value(self) -> str | None:
        data: HogData | None = self.coordinator.data
        if not data or not data.ranking or data.ranking[0].cost.cost_day <= 0:
            return None
        return data.ranking[0].name

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        data: HogData | None = self.coordinator.data
        if not data or not data.ranking:
            return None
        top = data.ranking[0]
        return {"share": round(top.share, 1), "cost_month": round(top.cost.cost_month, 2)}
