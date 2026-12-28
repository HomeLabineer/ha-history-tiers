"""Registers made-up devices, areas and entities, and gives them a state. Dev only."""
import random
from homeassistant.core import callback
from homeassistant.helpers import area_registry as ar, device_registry as dr, entity_registry as er
from homeassistant.const import EntityCategory
from .const import DEVICES, UNITS, device_class, diagnostic, platform
def value(kind):
    return {"temp": lambda: f"{random.uniform(60,75):.1f}", "hum": lambda: str(random.randint(30,60)), "power": lambda: str(random.choice([0,0,1,450])), "onoff": lambda: random.choice(["on","off"]), "lock": lambda: random.choice(["locked","unlocked"]), "cover": lambda: random.choice(["open","closed"]), "hvac": lambda: random.choice(["heat","off"]), "gps": lambda: random.choice(["home","not_home"])}.get(kind, lambda: str(random.randint(1,9999)))()
def attrs(kind):
    if kind == "gps": return {"source_type": "gps", "latitude": round(random.uniform(-1,1),4), "longitude": round(random.uniform(-1,1),4), "gps_accuracy": random.randint(5,60)}
    if kind == "hvac": return {"hvac_action": random.choice(["heating","idle"]), "current_temperature": random.randint(64,72)}
    if kind == "temp": return {"unit_of_measurement": "°F", "state_class": "measurement", "device_class": "temperature"}
    if kind == "power": return {"unit_of_measurement": "W", "state_class": "measurement", "device_class": "power"}
    return {}
async def async_setup_entry(hass, entry):
    areas, devs, ents = ar.async_get(hass), dr.async_get(hass), er.async_get(hass)
    for area, device, entities in DEVICES:
        d = devs.async_get_or_create(config_entry_id=entry.entry_id, identifiers={("fake_house", device)}, name=device)
        if area: devs.async_update_device(d.id, area_id=areas.async_get_or_create(area).id)
        for dom, oid, name, _n, kind in entities:
            e = ents.async_get_or_create(dom, platform(device), oid, original_device_class=device_class(oid), unit_of_measurement=UNITS.get(oid), entity_category=EntityCategory.DIAGNOSTIC if diagnostic(oid) else None, suggested_object_id=oid, config_entry=entry, device_id=d.id, original_name=name)
            hass.states.async_set(e.entity_id, value(kind), {"friendly_name": name, **attrs(kind)})
    def follow(event):  # like a real integration: the state goes where the registry says
        d = event.data
        if d["action"] == "update" and (old := d.get("old_entity_id")) and (state := hass.states.get(old)):
            hass.states.async_remove(old); hass.states.async_set(d["entity_id"], state.state, state.attributes)
        elif d["action"] == "remove": hass.states.async_remove(d["entity_id"])
    entry.async_on_unload(hass.bus.async_listen(er.EVENT_ENTITY_REGISTRY_UPDATED, callback(follow)))
    return True
async def async_unload_entry(hass, entry): return True
