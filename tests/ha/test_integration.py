"""Integration tests with a real Home Assistant core.

Needs:  pip install pytest-homeassistant-custom-component
Run from the repository root:  PYTHONPATH=. pytest tests/ha -o asyncio_mode=auto
"""

from __future__ import annotations

from datetime import timedelta
from unittest.mock import patch

import pytest
from homeassistant import config_entries
from homeassistant.components.recorder.models import StatisticMeanType
from homeassistant.components.recorder.statistics import async_import_statistics
from homeassistant.config_entries import ConfigSubentryData
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.components.recorder.common import (
    async_wait_recording_done,
)

from custom_components.power_hog_finder.const import (
    CONF_ENERGY_ENTITY,
    CONF_NAME,
    CONF_POWER_ENTITY,
    CONF_PRICE,
    CONF_PRICE_ENTITY,
    CONF_WINDOW_DAYS,
    DOMAIN,
    SUBENTRY_DEVICE,
)


@pytest.fixture
def no_frontend(hass):
    """The card registration needs the real frontend; not part of these tests."""
    hass.config.components.update({"frontend", "lovelace", "http"})
    with patch(
        "custom_components.power_hog_finder._async_register_frontend_resources"
    ):
        yield


# --- config flow -----------------------------------------------------------


async def test_user_flow_fixed_price(recorder_mock, enable_custom_integrations, hass: HomeAssistant, no_frontend) -> None:
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM
    with patch("custom_components.power_hog_finder.async_setup_entry", return_value=True):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_PRICE: 32.5}
        )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"][CONF_PRICE] == 32.5
    assert result["data"][CONF_PRICE_ENTITY] is None
    assert result["options"][CONF_WINDOW_DAYS] == 7

    # only one household entry
    again = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    assert again["type"] is FlowResultType.ABORT
    assert again["reason"] == "already_configured"


async def test_user_flow_rejects_text_price_sensor(recorder_mock, enable_custom_integrations, hass: HomeAssistant, no_frontend) -> None:
    hass.states.async_set("sensor.not_a_price", "cheap")
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_PRICE: 30, CONF_PRICE_ENTITY: "sensor.not_a_price"}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {CONF_PRICE_ENTITY: "price_entity_not_numeric"}


async def test_device_subentry_flow(recorder_mock, enable_custom_integrations, hass: HomeAssistant, no_frontend) -> None:
    entry = MockConfigEntry(domain=DOMAIN, data={CONF_PRICE: 30.0}, unique_id=DOMAIN)
    entry.add_to_hass(hass)
    hass.states.async_set(
        "sensor.freezer_energy", "12.5",
        {"device_class": "energy", "unit_of_measurement": "kWh", "friendly_name": "Freezer energy"},
    )

    result = await hass.config_entries.subentries.async_init(
        (entry.entry_id, SUBENTRY_DEVICE), context={"source": config_entries.SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM

    result = await hass.config_entries.subentries.async_configure(result["flow_id"], {})
    assert result["errors"] == {"base": "sensor_required"}

    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {CONF_ENERGY_ENTITY: "sensor.freezer_energy"}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "Freezer energy"  # no device: falls back to the sensor
    sub = next(iter(entry.subentries.values()))
    assert sub.data[CONF_ENERGY_ENTITY] == "sensor.freezer_energy"

    # the same sensor cannot be added twice
    result = await hass.config_entries.subentries.async_init(
        (entry.entry_id, SUBENTRY_DEVICE), context={"source": config_entries.SOURCE_USER}
    )
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {CONF_NAME: "Again", CONF_ENERGY_ENTITY: "sensor.freezer_energy"}
    )
    assert result["errors"] == {"base": "sensor_already_used"}


# --- calculation from recorder statistics ----------------------------------


def _hours(count: int):
    end = dt_util.utcnow().replace(minute=0, second=0, microsecond=0)
    return [end - timedelta(hours=count - i) for i in range(count)]


async def _import(hass, statistic_id, unit, rows, mean_type, has_sum):
    async_import_statistics(
        hass,
        {
            "has_sum": has_sum,
            "mean_type": mean_type,
            "name": statistic_id,
            "source": "recorder",
            "statistic_id": statistic_id,
            "unit_of_measurement": unit,
            "unit_class": "energy" if unit in ("kWh", "Wh") else ("power" if unit in ("W", "kW") else None),
        },
        rows,
    )


async def test_costs_from_statistics(
    recorder_mock, enable_custom_integrations, hass: HomeAssistant, no_frontend
) -> None:
    hours = _hours(48)
    # Freezer: 0.05 kWh every hour -> 1.2 kWh/day
    total = 0.0
    energy_rows = []
    for start in hours:
        total += 0.05
        energy_rows.append({"start": start, "state": total, "sum": total})
    await _import(hass, "sensor.freezer_energy", "kWh", energy_rows, StatisticMeanType.NONE, True)
    # Router: power only, 10 W -> 0.24 kWh/day
    power_rows = [{"start": s, "mean": 10.0, "min": 10.0, "max": 10.0} for s in hours]
    await _import(hass, "sensor.router_power", "W", power_rows, StatisticMeanType.ARITHMETIC, False)
    await async_wait_recording_done(hass)

    entry = MockConfigEntry(
        domain=DOMAIN,
        data={CONF_PRICE: 30.0, CONF_PRICE_ENTITY: None},
        options={CONF_WINDOW_DAYS: 7},
        unique_id=DOMAIN,
        subentries_data=[
            ConfigSubentryData(
                data={CONF_NAME: "Freezer", CONF_ENERGY_ENTITY: "sensor.freezer_energy", CONF_POWER_ENTITY: None},
                subentry_type=SUBENTRY_DEVICE, title="Freezer", unique_id=None,
            ),
            ConfigSubentryData(
                data={CONF_NAME: "Router", CONF_ENERGY_ENTITY: None, CONF_POWER_ENTITY: "sensor.router_power"},
                subentry_type=SUBENTRY_DEVICE, title="Router", unique_id=None,
            ),
        ],
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    freezer = hass.states.get("sensor.freezer_cost_per_day")
    assert freezer is not None, sorted(hass.states.async_entity_ids("sensor"))
    assert float(freezer.state) == pytest.approx(1.2 * 0.30, rel=1e-3)
    assert freezer.attributes["rank"] == 1
    assert freezer.attributes["unit_of_measurement"] == hass.config.currency

    router = hass.states.get("sensor.router_cost_per_month")
    assert float(router.state) == pytest.approx(0.24 * 0.30 * 365.25 / 12, rel=1e-3)
    assert float(hass.states.get("sensor.router_energy_per_day").state) == pytest.approx(0.24)

    total = hass.states.get("sensor.power_hog_finder_total_cost_per_month")
    assert total.attributes["power_hog_finder"] is True
    names = [d["name"] for d in total.attributes["devices"]]
    assert names == ["Freezer", "Router"]
    assert total.attributes["devices"][0]["entity_id"] == "sensor.freezer_cost_per_day"
    assert hass.states.get("sensor.power_hog_finder_biggest_power_hog").state == "Freezer"

    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_dynamic_price_from_sensor_history(
    recorder_mock, enable_custom_integrations, hass: HomeAssistant, no_frontend
) -> None:
    hours = _hours(24)
    total = 0.0
    energy_rows = []
    price_rows = []
    for i, start in enumerate(hours):
        # energy only in the second half of the day, when power is cheap
        kwh = 0.2 if i >= 12 else 0.0
        total += kwh
        energy_rows.append({"start": start, "state": total, "sum": total})
        price = 10.0 if i >= 12 else 50.0  # ct/kWh
        price_rows.append({"start": start, "mean": price, "min": price, "max": price})
    await _import(hass, "sensor.ev_energy", "kWh", energy_rows, StatisticMeanType.NONE, True)
    await _import(hass, "sensor.tibber_price", "ct/kWh", price_rows, StatisticMeanType.ARITHMETIC, False)
    await async_wait_recording_done(hass)
    hass.states.async_set("sensor.tibber_price", "12.0", {"unit_of_measurement": "ct/kWh"})

    entry = MockConfigEntry(
        domain=DOMAIN,
        data={CONF_PRICE: 30.0, CONF_PRICE_ENTITY: "sensor.tibber_price"},
        options={CONF_WINDOW_DAYS: 7},
        unique_id=DOMAIN,
        subentries_data=[
            ConfigSubentryData(
                data={CONF_NAME: "EV", CONF_ENERGY_ENTITY: "sensor.ev_energy", CONF_POWER_ENTITY: None},
                subentry_type=SUBENTRY_DEVICE, title="EV", unique_id=None,
            ),
        ],
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    # 24 hours: 12 x 0.2 kWh at 0.10 = 0.24 per day (at the fixed 0.30 it would be 0.72)
    state = hass.states.get("sensor.ev_cost_per_day")
    assert float(state.state) == pytest.approx(0.24, rel=1e-3)
    total = hass.states.get("sensor.power_hog_finder_total_cost_per_month")
    assert total.attributes["price_source"] == "sensor_history"


async def test_device_without_data_is_unknown(
    recorder_mock, enable_custom_integrations, hass: HomeAssistant, no_frontend
) -> None:
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={CONF_PRICE: 30.0, CONF_PRICE_ENTITY: None},
        unique_id=DOMAIN,
        subentries_data=[
            ConfigSubentryData(
                data={CONF_NAME: "New plug", CONF_ENERGY_ENTITY: "sensor.new_energy", CONF_POWER_ENTITY: None},
                subentry_type=SUBENTRY_DEVICE, title="New plug", unique_id=None,
            ),
        ],
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert hass.states.get("sensor.new_plug_cost_per_day").state == "unknown"
    total = hass.states.get("sensor.power_hog_finder_total_cost_per_month")
    assert total.state == "unknown"
    assert total.attributes["configured_devices"] == 1
    assert total.attributes["devices"] == []


async def test_options_and_device_reconfigure(
    recorder_mock, enable_custom_integrations, hass: HomeAssistant, no_frontend
) -> None:
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={CONF_PRICE: 30.0, CONF_PRICE_ENTITY: None},
        options={CONF_WINDOW_DAYS: 7},
        unique_id=DOMAIN,
        subentries_data=[
            ConfigSubentryData(
                data={CONF_NAME: "Plug", CONF_ENERGY_ENTITY: "sensor.plug_energy", CONF_POWER_ENTITY: None},
                subentry_type=SUBENTRY_DEVICE, title="Plug", unique_id=None,
            ),
        ],
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["type"] is FlowResultType.FORM
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {CONF_PRICE: 28.0, CONF_WINDOW_DAYS: "30"}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    assert entry.options[CONF_WINDOW_DAYS] == 30
    assert entry.options[CONF_PRICE] == 28.0
    total = hass.states.get("sensor.power_hog_finder_total_cost_per_month")
    assert total.attributes["window_days"] == 30
    assert total.attributes["price_per_kwh"] == pytest.approx(0.28)

    sub_id = next(iter(entry.subentries))
    result = await entry.start_subentry_reconfigure_flow(hass, sub_id)
    assert result["type"] is FlowResultType.FORM
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {CONF_NAME: "Freezer", CONF_ENERGY_ENTITY: "sensor.plug_energy"}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    assert entry.subentries[sub_id].title == "Freezer"
