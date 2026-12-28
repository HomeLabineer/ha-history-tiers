"""History Tiers: a keep time per group, on top of Home Assistant's own recorder."""

from __future__ import annotations

import asyncio

import logging
from pathlib import Path

from homeassistant.components import frontend, panel_custom
from homeassistant.components.http import StaticPathConfig
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.const import __version__ as HA_VERSION
from homeassistant.exceptions import ConfigEntryError, ServiceValidationError
from homeassistant.helpers import config_validation as cv, issue_registry as ir
from homeassistant.helpers.service import async_register_admin_service
from homeassistant.helpers.storage import Store
from homeassistant.helpers.typing import ConfigType
from homeassistant.loader import async_get_integration

from . import websocket
from .const import DOMAIN, PANEL_URL, STORE_KEY, STORE_VERSION, WRITING
from .guard import GUARD, pause, release_guard
from .policy import PolicyError

try:
    from .manager import Manager
    FAILED: Exception | None = None
except Exception as err:  # noqa: BLE001 - the recorder code it uses is private and can change; the pause has to work without it
    Manager, FAILED = None, err

PLATFORMS = ["binary_sensor", "sensor"]
_LOGGER = logging.getLogger(__name__)


# The page is the only way to set it up: a history_tiers block in configuration.yaml gets Home Assistant's own notice and is ignored
CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    websocket.async_setup(hass)
    folder = Path(__file__).parent / "frontend"
    await hass.http.async_register_static_paths([StaticPathConfig(f"/{DOMAIN}", str(folder), False)])

    async def run(_call: ServiceCall) -> None:
        if (manager := hass.data.get(DOMAIN)) is None:
            raise ServiceValidationError("History Tiers isn't set up")
        try:
            await manager.async_run()
        except PolicyError as err:
            raise ServiceValidationError(str(err)) from err

    async_register_admin_service(hass, DOMAIN, "run_now", run)
    return True


def _clear_issues(hass: HomeAssistant, keep: tuple[str, ...] = ()) -> None:
    for domain, key in list(ir.async_get(hass).issues):
        if domain == DOMAIN and key not in keep:
            ir.async_delete_issue(hass, DOMAIN, key)


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    if entry.data.get("armed"):
        pause(hass)  # before anything that can fail: long history may exist that the recorder would delete
    if Manager is None:
        _LOGGER.error("History Tiers doesn't work with Home Assistant %s: %s", HA_VERSION, FAILED)
        ir.async_create_issue(hass, DOMAIN, "untested_version", is_fixable=False, severity=ir.IssueSeverity.ERROR,
                              translation_key="untested_version", translation_placeholders={"version": HA_VERSION, "why": f"History Tiers doesn't work with Home Assistant {HA_VERSION}: its code couldn't load, so it deletes nothing and gives no disk warnings until it is updated. History keeps growing meanwhile. Update History Tiers."})
        raise ConfigEntryError(f"History Tiers doesn't work with Home Assistant {HA_VERSION} yet. Nothing is trimmed. Update History Tiers")
    manager = Manager(hass, entry)
    entry.async_on_unload(manager.async_stop)  # also runs when something below fails, so no old manager keeps trimming
    await manager.async_start()
    hass.data[DOMAIN] = manager
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    version = (await async_get_integration(hass, DOMAIN)).version
    manager.page = False
    try:
        await panel_custom.async_register_panel(
            hass, PANEL_URL, "history-tiers-panel", sidebar_title="History tiers", sidebar_icon="mdi:layers-triple-outline",
            module_url=f"/{DOMAIN}/panel.js?v={version}", require_admin=True, config={},
        )
    except ValueError as err:  # the address is taken, for example by a dashboard. The protection matters more than the page
        _LOGGER.error("The History tiers page can't be shown: %s", err)
    else:
        manager.page = True
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    await hass.data[DOMAIN]._note(last=True)  # noqa: SLF001 - whatever comes next, these promises were made
    if not await hass.config_entries.async_unload_platforms(entry, PLATFORMS):
        return False
    if hass.data.pop(DOMAIN).page:  # otherwise the address belongs to someone else
        frontend.async_remove_panel(hass, PANEL_URL)
    # While the recorder is still paused, the notice that says what a restart would do has to stay
    _clear_issues(hass, ("limit_too_short", "settings_broken") if GUARD in hass.data else ())
    return True


async def async_remove_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Removing it means starting from nothing next time, and giving the recorder its own cleanup back."""
    if manager := hass.data.pop(DOMAIN, None):  # it couldn't be unloaded, but Home Assistant removes it anyway: nothing may delete after this
        manager.async_stop()
        if manager.page:
            frontend.async_remove_panel(hass, PANEL_URL)
    release_guard(hass)
    _clear_issues(hass)
    async with hass.data.setdefault(WRITING, asyncio.Lock()):  # a write still under way would bring the file back
        for key in (STORE_KEY, f"{STORE_KEY}.usage"):
            await Store(hass, STORE_VERSION, key).async_remove()
