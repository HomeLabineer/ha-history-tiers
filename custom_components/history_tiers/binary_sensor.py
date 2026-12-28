"""On when space needs attention. Use it to trigger your own alerts."""

from homeassistant.components.binary_sensor import BinarySensorDeviceClass, BinarySensorEntity
from homeassistant.core import callback
from homeassistant.helpers.dispatcher import async_dispatcher_connect

from .const import DOMAIN


class SpaceProblem(BinarySensorEntity):
    _attr_should_poll = False
    _attr_unique_id = f"{DOMAIN}_space_problem"
    _attr_name = "History tiers space problem"
    _attr_device_class = BinarySensorDeviceClass.PROBLEM

    def __init__(self, manager):
        self._manager = manager

    async def async_added_to_hass(self):
        self.async_on_remove(async_dispatcher_connect(self.hass, DOMAIN, self.async_write_ha_state))

    @property
    def is_on(self):
        level = self._manager.space_status.get("level", "ok")
        return None if not self._manager.size or level == "unknown" else level != "ok"  # a disk that can't be seen isn't a problem for ever

    @property
    def extra_state_attributes(self):
        return {"level": self._manager.space_status.get("level")}

    @callback
    def async_entity_id_changed(self, old_entity_id):
        """Nothing here is keyed on the entity id, so a rename can happen in place (Home Assistant 2026.12+). Without this,
        Home Assistant removes and re-adds the entity, and that re-add is refused: the entity vanishes until a restart."""
        super().async_entity_id_changed(old_entity_id)


async def async_setup_entry(hass, _entry, async_add_entities):
    async_add_entities([SpaceProblem(hass.data[DOMAIN])])
