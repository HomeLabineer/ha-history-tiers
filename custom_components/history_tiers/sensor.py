"""Figures to put on a dashboard or use in automations."""

from homeassistant.components.sensor import SensorEntity, SensorStateClass
from homeassistant.const import EntityCategory, UnitOfTime
from homeassistant.core import callback
from homeassistant.helpers.dispatcher import async_dispatcher_connect

from .const import DOMAIN, REVISION_AGAIN



class Figure(SensorEntity):
    """One number from the last space check."""

    _attr_should_poll = False

    def __init__(self, manager, key, name, unit, read, icon, device_class=None, state_class=SensorStateClass.MEASUREMENT):
        self._manager, self._read = manager, read
        self._attr_unique_id, self._attr_name = f"{DOMAIN}_{key}", f"History tiers {name}"
        self._attr_native_unit_of_measurement, self._attr_icon = unit, icon
        self._attr_device_class, self._attr_state_class = device_class, state_class
        self._attr_suggested_display_precision = 1

    async def async_added_to_hass(self):
        self.async_on_remove(async_dispatcher_connect(self.hass, DOMAIN, self.async_write_ha_state))

    @property
    def native_value(self):
        value = self._read(self._manager) if self._manager.size else None
        return None if value is None else round(value, 2)

    @callback
    def async_entity_id_changed(self, old_entity_id):
        """Nothing here is keyed on the entity id, so a rename can happen in place (Home Assistant 2026.12+). Without this,
        Home Assistant removes and re-adds the entity, and that re-add is refused: the entity vanishes until a restart."""
        super().async_entity_id_changed(old_entity_id)


class Revision(SensorEntity):
    """The number of the current settings. Because it is recorded, the database knows when older settings come back from a backup."""

    _attr_should_poll = False
    _attr_unique_id = f"{DOMAIN}_revision"
    _attr_name = "History tiers settings revision"
    _attr_icon = "mdi:counter"
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, manager):
        self._manager = manager

    async def async_added_to_hass(self):
        self.async_on_remove(async_dispatcher_connect(self.hass, DOMAIN, self.async_write_ha_state))
        self.async_on_remove(async_dispatcher_connect(self.hass, REVISION_AGAIN, self._again))

    @callback
    def _again(self):
        """The same number once more as a new row: a cleanup by age never leaves the database without one."""
        self._attr_force_update = True
        try:
            self.async_write_ha_state()
        finally:
            self._attr_force_update = False

    @property
    def native_value(self):
        return self._manager.marker

    @callback
    def async_entity_id_changed(self, old_entity_id):
        """Nothing here is keyed on the entity id, so a rename can happen in place (Home Assistant 2026.12+). Without this,
        Home Assistant removes and re-adds the entity, and that re-add is refused: the entity vanishes until a restart."""
        super().async_entity_id_changed(old_entity_id)


async def async_setup_entry(hass, _entry, async_add_entities):
    m = hass.data[DOMAIN]
    async_add_entities([  # the problem binary sensor and this one are for automations; sizes are on the page
        Revision(m),
        Figure(m, "days", "days until the disk warning", UnitOfTime.DAYS, lambda m: m.space_status.get("days"), "mdi:calendar-alert"),
    ])
