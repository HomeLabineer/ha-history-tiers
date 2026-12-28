"""Made-up house. (area, device, [(domain, object_id, name, rows per day, kind)])."""
# Which integration each device pretends to come from; everything else is mqtt
PLATFORM = {"light": "hue", "Thermostat": "ecobee", "lock": "zwave_js", "Garage door": "zwave_js", "LED strip": "wled", "Washer": "shelly", "camera": "reolink", "Weather": "nws", "phone": "mobile_app", "Server": "systemmonitor", "Speaker": "sonos"}
CLASSES = {"_temperature": "temperature", "_humidity": "humidity", "washer_power": "power", "washer_energy": "energy", "_battery": "battery", "_contact": "door", "_motion": "motion", "wind_speed": "wind_speed"}
DIAGNOSTIC = ("_last_seen", "_signal", "_battery", "server_")


def platform(device): return next((p for k, p in PLATFORM.items() if k in device), "mqtt")
def device_class(oid): return next((c for k, c in CLASSES.items() if oid.endswith(k)), None)
def diagnostic(oid): return any(k in oid for k in DIAGNOSTIC)


ROOMS = ["Kitchen", "Living room", "Bedroom", "Office", "Garage"]
DEVICES = []
for r in ROOMS:
    k = r.lower().replace(" ", "_")
    DEVICES.append((r, f"{r} climate sensor", [("sensor", f"{k}_temperature", "Temperature", 48, "temp"), ("sensor", f"{k}_humidity", "Humidity", 48, "hum"), ("sensor", f"{k}_sensor_last_seen", "Last seen", 160, "n")]))
    DEVICES.append((r, f"{r} light", [("light", f"{k}_light", "Light", 6, "onoff"), ("sensor", f"{k}_light_signal", "Signal", 60, "n")]))
DEVICES += [
    ("Hallway", "Thermostat", [("climate", "thermostat", "Thermostat", 90, "hvac"), ("sensor", "thermostat_program", "Program", 6, "n")]),
    ("Hallway", "Front door lock", [("lock", "front_door", "Front door", 8, "lock"), ("binary_sensor", "front_door_contact", "Front door contact", 12, "onoff"), ("event", "front_door_code_slot_1", "Code slot 1", 2, "n"), ("sensor", "front_door_alarm_type", "Alarm type", 8, "n")]),
    ("Garage", "Garage door", [("cover", "garage_door", "Garage door", 8, "cover")]),
    ("Garage", "LED strip", [("light", "led_strip", "LED strip", 40, "onoff"), ("select", "led_strip_preset", "Preset", 60, "n")]),
    ("Laundry", "Washer plug", [("sensor", "washer_power", "Washer power", 300, "power"), ("sensor", "washer_energy", "Washer energy", 60, "n")]),
    ("Outside", "Side camera", [("binary_sensor", "side_camera_person", "Person", 6, "onoff"), ("binary_sensor", "side_camera_animal", "Animal", 10, "onoff"), ("binary_sensor", "side_camera_motion", "Motion", 400, "onoff")]),
    ("Outside", "Weather", [("sensor", "outside_temperature", "Outside temperature", 72, "temp"), ("sensor", "wind_speed", "Wind speed", 72, "n")]),
    (None, "Alex phone", [("device_tracker", "alex_phone", "Alex phone", 120, "gps"), ("sensor", "alex_phone_battery", "Alex phone battery", 80, "n")]),
    (None, "Sam phone", [("device_tracker", "sam_phone", "Sam phone", 120, "gps"), ("sensor", "sam_phone_battery", "Sam phone battery", 80, "n")]),
    (None, "Server", [("sensor", "server_cpu", "CPU", 1440, "n"), ("sensor", "server_memory", "Memory", 1440, "n")]),
    ("Living room", "Speaker", [("media_player", "living_room_speaker", "Speaker", 90, "onoff")]),
]
DEVICES.append((None, "Power prices", [("sensor", "price_now", "Price now", 24, "n"), ("sensor", "price_rank", "Price rank", 24, "n")]))
UNITS = {"price_now": "EUR/kWh"}
GONE = [("sensor.old_printer_fan", 200, "n"), ("binary_sensor.removed_window", 5, "onoff")]
