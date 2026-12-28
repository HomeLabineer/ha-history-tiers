"""The pause on the recorder's own cleanup. Apart from the rest and without private recorder code, so that it still works when a
Home Assistant update breaks the rest."""

from __future__ import annotations

from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.recorder import get_instance

from .const import DOMAIN, FOREVER_DAYS

GUARD = f"{DOMAIN}_guard"  # the recorder's own settings while its cleanup is paused: {"auto_purge", "keep_days"}


@callback
def pause(hass: HomeAssistant) -> None:
    """The recorder's own cleanup off, keeping everything, until async_check_limit says what is really needed."""
    instance = get_instance(hass)
    if GUARD not in hass.data:
        hass.data[GUARD] = {"auto_purge": instance.auto_purge, "keep_days": instance.keep_days, "provisional": True}
    instance.auto_purge, instance.keep_days = False, FOREVER_DAYS


@callback
def release_guard(hass: HomeAssistant) -> None:
    """Give the recorder its own cleanup back."""
    if before := hass.data.pop(GUARD, None):
        instance = get_instance(hass)
        instance.auto_purge, instance.keep_days = before["auto_purge"], before["keep_days"]
