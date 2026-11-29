"""Power Hog Finder – electricity cost per device for Home Assistant.

Bundles its own Lovelace card (see www/) and registers it automatically as
a frontend resource on setup, so no separate HACS frontend install is needed.
"""

from __future__ import annotations

import logging
from pathlib import Path

from homeassistant.components.frontend import add_extra_js_url
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.loader import async_get_integration

from .const import CARD_FILENAME, CARD_URL_PATH, DOMAIN
from .coordinator import PowerHogCoordinator

_LOGGER = logging.getLogger(__name__)

PLATFORMS = [Platform.SENSOR]


def _get_lovelace_resources(hass: HomeAssistant):
    """Return the storage-mode Lovelace resource collection, else None."""
    lovelace = hass.data.get("lovelace")
    resources = getattr(lovelace, "resources", None)
    if resources is None and isinstance(lovelace, dict):
        resources = lovelace.get("resources")
    return resources if hasattr(resources, "async_create_item") else None


async def _async_sync_lovelace_resource(hass: HomeAssistant, url: str | None) -> None:
    """Create/update (url given) or remove (url None) our dashboard resource.

    Dashboard resources are loaded before cards render, unlike extra JS
    modules, which race against HA's ~2s wait for a card element.
    """
    resources = _get_lovelace_resources(hass)
    if resources is None:
        return  # YAML mode or no Lovelace resources: extra JS URL still applies
    try:
        if not getattr(resources, "loaded", True):
            await resources.async_load()
            resources.loaded = True
        base = f"{CARD_URL_PATH}/{CARD_FILENAME}"
        ours = [i for i in resources.async_items() if i["url"].split("?")[0] == base]
        if url is None:
            for item in ours:
                await resources.async_delete_item(item["id"])
            return
        if not ours:
            await resources.async_create_item({"res_type": "module", "url": url})
            return
        if ours[0]["url"] != url:
            await resources.async_update_item(ours[0]["id"], {"url": url})
        for extra in ours[1:]:
            await resources.async_delete_item(extra["id"])
    except Exception:  # noqa: BLE001 - never block setup over a dashboard resource
        _LOGGER.warning("Could not sync Lovelace resource for the card", exc_info=True)


async def _async_register_frontend_resources(hass: HomeAssistant) -> None:
    """Serve the bundled card from www/ and register it (once per HA run)."""
    if hass.data.get(DOMAIN, {}).get("_frontend_registered"):
        return

    from homeassistant.components.http import StaticPathConfig

    www_dir = Path(__file__).parent / "www"
    version = (await async_get_integration(hass, DOMAIN)).version
    await hass.http.async_register_static_paths(
        [StaticPathConfig(CARD_URL_PATH, str(www_dir), False)]
    )
    # Version plus file time: a changed card reaches the browser even when
    # the version number stays the same (manual installs, test builds).
    card_mtime = int(
        (await hass.async_add_executor_job((www_dir / CARD_FILENAME).stat)).st_mtime
    )
    base_url = f"{CARD_URL_PATH}/{CARD_FILENAME}?v={version}-{card_mtime}"
    add_extra_js_url(hass, base_url)
    await _async_sync_lovelace_resource(hass, f"{base_url}&via=resource")
    hass.data.setdefault(DOMAIN, {})["_frontend_registered"] = True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up Power Hog Finder from a config entry."""
    hass.data.setdefault(DOMAIN, {})
    await _async_register_frontend_resources(hass)

    coordinator = PowerHogCoordinator(hass, entry)
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    # The total's ranking links to the device sensors, which only have
    # entity IDs once all of them are registered: write the states again.
    coordinator.async_update_listeners()
    # Price, window or devices changed: reload so entities match the entry.
    entry.async_on_unload(entry.add_update_listener(_async_reload))
    return True


async def _async_reload(hass: HomeAssistant, entry: ConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload a config entry."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def async_remove_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Remove the dashboard resource when the integration is deleted."""
    await _async_sync_lovelace_resource(hass, None)
