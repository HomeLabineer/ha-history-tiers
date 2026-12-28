"""Sorts entities into categories a person would use. No Home Assistant access here."""

from __future__ import annotations

import re

# key: (name, example)
KINDS = {
    "location": ("People and location", "where phones and people were"),
    "doors": ("Doors, locks and alarms", "opened, locked, smoke, leaks"),
    "climate": ("Heating, temperature and weather", "thermostats, rooms, outside"),
    "energy": ("Power, gas and water", "what used how much"),
    "cameras": ("Motion and cameras", "movement, people, animals"),
    "lights": ("Lights and switches", "what was on"),
    "media": ("Music and TV", "what was playing"),
    "routines": ("Automations and helpers", "what ran and when"),
    "other": ("Other sensors", "whatever fits nowhere above"),
    "noise": ("Technical noise", "signal strength, uptime, last seen, batteries"),
}

_DOMAIN = {
    "person": "location", "device_tracker": "location",
    "lock": "doors", "cover": "doors", "alarm_control_panel": "doors", "valve": "doors", "siren": "doors",
    "climate": "climate", "water_heater": "climate", "humidifier": "climate", "weather": "climate", "fan": "climate",
    "camera": "noise", "image": "cameras",
    "light": "lights", "switch": "lights",
    "media_player": "media", "remote": "media",
    "automation": "routines", "script": "routines", "scene": "routines", "timer": "routines", "counter": "routines", "schedule": "routines",
    "calendar": "routines", "todo": "routines", "input_boolean": "routines", "input_number": "routines", "input_select": "routines",
    "input_text": "routines", "input_datetime": "routines", "input_button": "routines",
    "text": "noise", "update": "noise", "button": "noise", "sun": "noise", "zone": "noise", "tts": "noise", "stt": "noise", "conversation": "noise",
    "ai_task": "noise", "assist_satellite": "noise", "wake_word": "noise", "notify": "noise", "time": "noise", "date": "noise", "datetime": "noise",
}
_CLASS = {
    **dict.fromkeys(("door", "window", "garage_door", "garage", "opening", "lock", "smoke", "carbon_monoxide", "moisture", "safety", "tamper", "problem_alarm"), "doors"),
    **dict.fromkeys(("temperature", "humidity", "atmospheric_pressure", "pressure", "wind_speed", "wind_direction", "precipitation", "precipitation_intensity",
                     "irradiance", "carbon_dioxide", "pm25", "pm10", "aqi", "volatile_organic_compounds", "heat", "cold"), "climate"),
    **dict.fromkeys(("energy", "power", "gas", "water", "energy_storage", "volume_flow_rate"), "energy"),
    **dict.fromkeys(("motion", "occupancy", "presence", "doorbell", "moving", "sound"), "cameras"),
    **dict.fromkeys(("signal_strength", "timestamp", "voltage", "current", "battery", "battery_charging", "data_rate", "data_size", "duration", "connectivity",
                     "apparent_power", "reactive_power", "power_factor", "frequency", "update", "problem", "running", "plug", "uptime"), "noise"),
}
_UNIT = {
    **dict.fromkeys(("Wh", "kWh", "MWh", "GWh", "MJ", "GJ", "W", "kW", "MW", "m³", "ft³", "CCF", "L", "gal", "m³/h", "ft³/min", "L/min", "L/h", "gal/min"), "energy"),
    **dict.fromkeys(("°C", "°F", "K", "hPa", "mbar", "inHg", "mm/h", "mm/d", "in/h", "in/d", "W/m²", "µg/m³", "μg/m³", "ppm", "ppb", "UV index"), "climate"),
    **dict.fromkeys(("dB", "dBm", "lqi", "V", "mV", "A", "mA", "Hz", "VA", "rpm", "bit", "kbit", "B", "kB", "KB", "MB", "GB", "TB", "KiB", "MiB", "GiB", "TiB",
                     "bit/s", "kbit/s", "Mbit/s", "Gbit/s", "B/s", "kB/s", "MB/s", "GB/s", "KiB/s", "MiB/s"), "noise"),
}
# What a device mainly is, strongest first. Switches don't count: nearly everything has one.
_MAIN = (("doors", {"lock", "cover", "alarm_control_panel", "valve"}), ("climate", {"climate", "water_heater", "humidifier", "weather"}),
         ("media", {"media_player"}), ("cameras", {"camera"}), ("lights", {"light"}))
_NOISY_NAME = re.compile(r"_(last_seen|last_updated|last_update_trigger|last_boot|last_restart|linkquality|link_quality|lqi|rssi|signal|uptime|ip_address|ssid|bssid|"
                         r"free_memory|memory|memory_use|memory_use_percent|memory_utilization|cpu|processor_use|processor_use_percent|cpu_utilization|distance|battery_power)$")
_CAMERA_NAME = re.compile(r"_(person|animal|pet|vehicle|package|visitor|face)(_\d+)?$")


def classify(entity_id: str, device_class: str | None, category: str | None, unit: str | None = None) -> str:
    """Best category for one entity. Names only decide when Home Assistant gives no better hint."""
    # From state attributes these can be anything an integration wrote: only text is a hint
    device_class, category, unit = (x if isinstance(x, str) else None for x in (device_class, category, unit))
    domain, _, name = entity_id.partition(".")
    if category in ("diagnostic", "config") and domain not in ("lock", "device_tracker", "person"):
        return "noise"
    if domain in ("sensor", "binary_sensor", "number", "event") and device_class in _CLASS:
        return _CLASS[device_class]
    if domain == "sensor" and unit:
        if unit in _UNIT:
            return _UNIT[unit]
        if unit.endswith(("/kWh", "/Wh", "/MWh", "/m³")):  # prices; concentrations are in the list above
            return "energy"
    if domain == "binary_sensor" and _CAMERA_NAME.search(entity_id):
        return "cameras"
    if domain == "event" and re.search(r"lock|door|code|keypad", name):
        return "doors"
    return _DOMAIN.get(domain) or ("noise" if _NOISY_NAME.search(entity_id) else "other")


def from_device(siblings: list[tuple[str, str]]) -> str | None:
    """Category for an entity that fits nowhere, from the (entity id, category) pairs on its device. Never noise."""
    domains = {entity_id.partition(".")[0] for entity_id, _ in siblings}
    if "device_tracker" in domains:  # a phone or a tracker measures all sorts of things
        return None
    for kind, main in _MAIN:
        if domains & main:
            return kind
    known = [kind for _, kind in siblings if kind not in ("noise", "other", "lights", "routines")]
    if known:
        best = max(set(known), key=known.count)
        if known.count(best) * 2 > len(known):
            return best
    return None
