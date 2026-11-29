"""Config flow for Power Hog Finder.

One household entry holds the electricity price. Every device is a config
subentry ("Add device") with an energy sensor and/or a power sensor.
"""

from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    ConfigSubentryFlow,
    OptionsFlow,
    SubentryFlowResult,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import device_registry as dr, entity_registry as er
from homeassistant.helpers.selector import (
    EntitySelector,
    EntitySelectorConfig,
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
    TextSelector,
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
    WINDOW_CHOICES,
)

TITLE = "Power Hog Finder"


def _price_schema(defaults: dict[str, Any], with_window: bool) -> vol.Schema:
    fields: dict[Any, Any] = {
        vol.Required(
            CONF_PRICE, default=defaults.get(CONF_PRICE, DEFAULT_PRICE)
        ): NumberSelector(
            NumberSelectorConfig(
                min=0, max=500, step=0.01, mode=NumberSelectorMode.BOX,
                unit_of_measurement="ct/kWh",
            )
        ),
    }
    price_entity = defaults.get(CONF_PRICE_ENTITY)
    key = (
        vol.Optional(CONF_PRICE_ENTITY, description={"suggested_value": price_entity})
    )
    fields[key] = EntitySelector(EntitySelectorConfig(domain="sensor"))
    if with_window:
        fields[
            vol.Required(
                CONF_WINDOW_DAYS,
                default=str(defaults.get(CONF_WINDOW_DAYS, DEFAULT_WINDOW_DAYS)),
            )
        ] = SelectSelector(
            SelectSelectorConfig(
                options=[str(d) for d in WINDOW_CHOICES],
                mode=SelectSelectorMode.LIST,
                translation_key=CONF_WINDOW_DAYS,
            )
        )
    return vol.Schema(fields)


def _validate_price_entity(hass: HomeAssistant, entity_id: str | None) -> str | None:
    """Return an error key when the price sensor is not numeric."""
    if not entity_id:
        return None
    state = hass.states.get(entity_id)
    if state is None:
        return "price_entity_not_found"
    try:
        float(state.state)
    except (TypeError, ValueError):
        if state.state not in ("unknown", "unavailable"):
            return "price_entity_not_numeric"
    return None


class PowerHogFinderConfigFlow(ConfigFlow, domain=DOMAIN):
    """Set up the household (electricity price)."""

    VERSION = 1

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        await self.async_set_unique_id(DOMAIN)
        self._abort_if_unique_id_configured()

        errors: dict[str, str] = {}
        if user_input is not None:
            if error := _validate_price_entity(
                self.hass, user_input.get(CONF_PRICE_ENTITY)
            ):
                errors[CONF_PRICE_ENTITY] = error
            else:
                return self.async_create_entry(
                    title=TITLE,
                    data={
                        CONF_PRICE: float(user_input[CONF_PRICE]),
                        CONF_PRICE_ENTITY: user_input.get(CONF_PRICE_ENTITY),
                    },
                    options={CONF_WINDOW_DAYS: DEFAULT_WINDOW_DAYS},
                )

        return self.async_show_form(
            step_id="user",
            data_schema=_price_schema(user_input or {}, with_window=False),
            errors=errors,
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return PowerHogFinderOptionsFlow()

    @classmethod
    @callback
    def async_get_supported_subentry_types(
        cls, config_entry: ConfigEntry
    ) -> dict[str, type[ConfigSubentryFlow]]:
        return {SUBENTRY_DEVICE: DeviceSubentryFlow}


class PowerHogFinderOptionsFlow(OptionsFlow):
    """Change price and averaging window."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        entry = self.config_entry
        current = {**entry.data, **entry.options}
        errors: dict[str, str] = {}
        if user_input is not None:
            if error := _validate_price_entity(
                self.hass, user_input.get(CONF_PRICE_ENTITY)
            ):
                errors[CONF_PRICE_ENTITY] = error
            else:
                return self.async_create_entry(
                    data={
                        CONF_PRICE: float(user_input[CONF_PRICE]),
                        CONF_PRICE_ENTITY: user_input.get(CONF_PRICE_ENTITY),
                        CONF_WINDOW_DAYS: int(user_input[CONF_WINDOW_DAYS]),
                    }
                )
        return self.async_show_form(
            step_id="init",
            data_schema=_price_schema(user_input or current, with_window=True),
            errors=errors,
        )


def _suggest_name(hass: HomeAssistant, entity_id: str | None) -> str | None:
    """Name of the device the sensor belongs to, else the sensor's name."""
    if not entity_id:
        return None
    entity = er.async_get(hass).async_get(entity_id)
    if entity and entity.device_id:
        device = dr.async_get(hass).async_get(entity.device_id)
        if device:
            return device.name_by_user or device.name
    state = hass.states.get(entity_id)
    return state.name if state else entity_id


class DeviceSubentryFlow(ConfigSubentryFlow):
    """Add or change one device."""

    def _schema(self, defaults: dict[str, Any]) -> vol.Schema:
        def suggested(key: str) -> dict[str, Any]:
            return {"suggested_value": defaults.get(key)}

        return vol.Schema(
            {
                vol.Optional(CONF_NAME, description=suggested(CONF_NAME)): TextSelector(),
                vol.Optional(
                    CONF_ENERGY_ENTITY, description=suggested(CONF_ENERGY_ENTITY)
                ): EntitySelector(
                    EntitySelectorConfig(domain="sensor", device_class="energy")
                ),
                vol.Optional(
                    CONF_POWER_ENTITY, description=suggested(CONF_POWER_ENTITY)
                ): EntitySelector(
                    EntitySelectorConfig(domain="sensor", device_class="power")
                ),
            }
        )

    def _validate(self, user_input: dict[str, Any], own_id: str | None) -> dict[str, str]:
        energy = user_input.get(CONF_ENERGY_ENTITY)
        power = user_input.get(CONF_POWER_ENTITY)
        if not energy and not power:
            return {"base": "sensor_required"}
        used = {
            sensor
            for sub_id, sub in self._get_entry().subentries.items()
            if sub_id != own_id
            for sensor in (sub.data.get(CONF_ENERGY_ENTITY), sub.data.get(CONF_POWER_ENTITY))
            if sensor
        }
        if (energy and energy in used) or (power and power in used):
            return {"base": "sensor_already_used"}
        return {}

    def _data(self, user_input: dict[str, Any]) -> tuple[str, dict[str, Any]]:
        energy = user_input.get(CONF_ENERGY_ENTITY) or None
        power = user_input.get(CONF_POWER_ENTITY) or None
        name = (user_input.get(CONF_NAME) or "").strip() or _suggest_name(
            self.hass, energy or power
        )
        return name, {
            CONF_NAME: name,
            CONF_ENERGY_ENTITY: energy,
            CONF_POWER_ENTITY: power,
        }

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            errors = self._validate(user_input, None)
            if not errors:
                title, data = self._data(user_input)
                return self.async_create_entry(title=title, data=data)
        return self.async_show_form(
            step_id="user", data_schema=self._schema(user_input or {}), errors=errors
        )

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        subentry = self._get_reconfigure_subentry()
        errors: dict[str, str] = {}
        if user_input is not None:
            errors = self._validate(user_input, subentry.subentry_id)
            if not errors:
                title, data = self._data(user_input)
                return self.async_update_and_abort(
                    self._get_entry(), subentry, title=title, data=data
                )
        return self.async_show_form(
            step_id="reconfigure",
            data_schema=self._schema(user_input or dict(subentry.data)),
            errors=errors,
        )
