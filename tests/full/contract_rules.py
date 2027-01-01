"""rules: the pure rules in policy.py and space.py, as tables of inputs and hand-worked answers.

Every expected value comes from a docstring, a comment, the README or a refusal text, or from plain arithmetic on the formula the
docstring describes. No Home Assistant state is touched, so these run anywhere in the order and take well under a second.
"""
import math
from harness import *

U = 1_000_000  # one MB, so the space sums stay readable


def _mods(C):
    return sys.modules["custom_components.history_tiers.policy"], C.mod.space


def _try(C, what, f, want):
    """f() must return want; a crash is a failure too."""
    try:
        got = f()
    except Exception as err:  # noqa: BLE001
        return C.ck(False, f"{what}: crashed with {type(err).__name__}: {str(err)[:80]}")
    return C.ck(got == want, f"{what}: {got!r}, should be {want!r}")


def _refuses(C, what, f, word):
    """f() must be refused with a PolicyError whose message has <word> in it: not accepted, not a crash, not another refusal."""
    try:
        got = f()
    except C.PE as err:
        return C.ck(word.lower() in str(err).lower(), f"{what}: refused with {str(err)[:80]!r} instead of {word!r}")
    except Exception as err:  # noqa: BLE001
        return C.ck(False, f"{what}: crashed with {type(err).__name__} instead of a refusal ({word})")
    return C.ck(False, f"{what}: not refused ({word}), became {str(got)[:80]}")


def _ok(C, what, f):
    try:
        return f()
    except Exception as err:  # noqa: BLE001
        C.ck(False, f"{what}: refused or crashed: {type(err).__name__}: {str(err)[:80]}")
        return None


def g(name, days=30, *members, **extra):
    return {"name": name, "days": days, "members": [{"type": t, "value": v} for t, v in members], **extra}


# ---------------------------------------------------------------- policy.validate


async def s_days(C):
    """'enter a whole number of days from 1 to 36500' (_days)."""
    P, _ = _mods(C)
    for bad in (True, False, 90.5, 30.0, "90", 0, -1, 36501):
        _refuses(C, f"Everything else kept {bad!r} days", lambda: P.validate({"default_days": bad}), "whole number of days")
        _refuses(C, f"a group kept {bad!r} days", lambda: P.validate({"groups": [g("Bad", bad)]}), "whole number of days")
    for good in (1, 2, 36499, 36500):
        p = _ok(C, f"Everything else kept {good} days", lambda: P.validate({"default_days": good}))
        C.ck(p is None or p["default_days"] == good, f"default_days {good} came back as {p and p['default_days']}")
        p = _ok(C, f"a group kept {good} days", lambda: P.validate({"groups": [g("Good", good)]}))
        C.ck(p is None or p["groups"][0]["days"] == good, f"group days {good} came back as {p and p['groups'][0]['days']}")
    p = _ok(C, "Everything else not given", lambda: P.validate({}))
    C.ck(p is None or p["default_days"] == 36500, f"Everything else without a number came back as {p and p['default_days']}, README: 100 years")
    p = _ok(C, "a group kept forever", lambda: P.validate({"groups": [g("Odd", None)]}))
    C.ck(p is None or p["groups"][0]["days"] is None, f"group days forever came back as {p and p['groups'][0]['days']!r}")
    _refuses(C, "a group kept as disk space allows", lambda: P.validate({"groups": [g("Odd", "space")]}), "whole number of days")  # alerts only: no such time


async def s_settings_shape(C):
    """The settings must be a mapping, without unknown keys; groups must be a list of mappings; time HH:MM. Nothing given = no groups."""
    P, _ = _mods(C)
    for raw in ({}, {"groups": None}, {"groups": []}, {"enabled": False}):
        p = _ok(C, f"settings {raw}", lambda: P.validate(raw))
        C.ck(p is None or p["groups"] == [], f"settings {raw}: groups {p and p['groups']}")
    for raw in ([], "x", None, 5):
        _refuses(C, f"settings {raw!r}", lambda: P.validate(raw), "must be a mapping")
    _refuses(C, "a typo in the settings", lambda: P.validate({"defualt_days": 30}), "Unknown setting in the settings")
    _refuses(C, "a typo in the space settings", lambda: P.validate({"space": {"reserv": 5}}), "Unknown setting in space")
    _refuses(C, "a typo in a group", lambda: P.validate({"groups": [g("Gx", 30, colour="red")]}), "Unknown setting in Gx")
    for groups in (5, "ab", [1], [{"name": "A", "days": 30}, "B"], {"a": 1}):
        _refuses(C, f"groups {groups!r}", lambda: P.validate({"groups": groups}), "Groups must be a list")
    for t in ("25:00", "3:30", "03:60", "noon"):
        _refuses(C, f"time {t}", lambda: P.validate({"time": t}), "Time: use HH:MM")
    for t in ("00:00", "23:59", "03:30"):
        p = _ok(C, f"time {t}", lambda: P.validate({"time": t}))
        C.ck(p is None or p["time"] == t, f"time {t} came back as {p and p['time']}")


async def s_group_names(C):
    """Every group needs a name; the id comes from the name unless given; two groups can't share one."""
    P, _ = _mods(C)
    for grp in ({"days": 30}, {"name": None, "days": 30}, {"name": "   ", "days": 30}):
        _refuses(C, f"group {grp}", lambda: P.validate({"groups": [grp]}), "Every group needs a name")
    p = _ok(C, "a group without an id", lambda: P.validate({"groups": [g("Front Door!", 30)]}))
    C.ck(p is None or p["groups"][0]["id"] == "front_door", f"the id of 'Front Door!' is {p and p['groups'][0]['id']!r}, should be 'front_door'")
    p = _ok(C, "a group with an id", lambda: P.validate({"groups": [g("Some Name", 30, id="x1")]}))
    C.ck(p is None or (p["groups"][0]["id"] == "x1" and p["groups"][0]["name"] == "Some Name"), f"a given id was not kept: {p and p['groups'][0]}")
    _refuses(C, "two groups with one name", lambda: P.validate({"groups": [g("Same", 30), g("Same", 60)]}), "Two groups are called")
    _refuses(C, "two groups with one id", lambda: P.validate({"groups": [g("A", 30, id="x"), g("B", 60, id="x")]}), "Two groups are called")
    _refuses(C, "a name without a letter or digit", lambda: P.validate({"groups": [g("!!!", 30)]}), "Two groups are called")
    p = _ok(C, "two groups", lambda: P.validate({"groups": [g("A", 30), g("B", 60)]}))
    C.ck(p is None or [x["id"] for x in p["groups"]] == ["a", "b"], f"two groups came back as {p and [x['id'] for x in p['groups']]}")


async def s_members(C):
    """Rules must be readable, entity IDs real IDs, categories real ones; one rule can't be in two groups."""
    P, _ = _mods(C)
    for grp in (g("G", 30, members=None), {"name": "G", "days": 30}):
        p = _ok(C, f"a group without members {grp}", lambda: P.validate({"groups": [grp]}))
        C.ck(p is None or p["groups"][0]["members"] == [], f"members of {grp}: {p and p['groups'][0]['members']}")
    for member in ({"type": "area"}, {"type": "area", "value": None}, {"type": "area", "value": "  "}, {"type": "bogus", "value": "x"}, {"value": "x"}):
        _refuses(C, f"rule {member}", lambda: P.validate({"groups": [{"name": "G", "days": 30, "members": [member]}]}), "can't read the rule")
    for bad in ("Sensor.X", "sensor", "sensor.a.b", "sensor.x y"):
        _refuses(C, f"entity rule {bad}", lambda: P.validate({"groups": [g("G", 30, ("entity", bad))]}), "is not an entity ID")
    _refuses(C, "category nope", lambda: P.validate({"groups": [g("G", 30, ("kind", "nope"))]}), "there is no category")
    p = _ok(C, "good rules", lambda: P.validate({"groups": [g("G", 30, ("entity", "sensor.x_1"), ("kind", "noise"), ("area", " kitchen "), ("integration", "mqtt"), ("device", "d1"))]}))
    C.ck(p is None or p["groups"][0]["members"] == [{"type": "entity", "value": "sensor.x_1"}, {"type": "kind", "value": "noise"}, {"type": "area", "value": "kitchen"},
                                                   {"type": "integration", "value": "mqtt"}, {"type": "device", "value": "d1"}], f"good rules came back as {p and p['groups'][0]['members']}")
    _refuses(C, "one rule in two groups", lambda: P.validate({"groups": [g("A", 30, ("integration", "hue")), g("B", 60, ("integration", "hue"))]}), "is in two groups")
    _refuses(C, "one entity in two groups", lambda: P.validate({"groups": [g("A", 30, ("entity", "sensor.q")), g("B", None, ("area", "x"), ("entity", "sensor.q"))]}), "is in two groups")
    # The same rule twice in one group is harmless: kept once
    p = _ok(C, "one rule twice in a group", lambda: P.validate({"groups": [g("A", 30, ("integration", "hue"), ("area", "x"), ("integration", "hue"))]}))
    C.ck(p is None or p["groups"][0]["members"] == [{"type": "integration", "value": "hue"}, {"type": "area", "value": "x"}], f"a rule twice in a group: {p and p['groups'][0]['members']}")
    # the same value with another type is another rule
    p = _ok(C, "same value, other type", lambda: P.validate({"groups": [g("A", 30, ("area", "x")), g("B", 60, ("device", "x"))]}))
    C.ck(p is None or [len(x["members"]) for x in p["groups"]] == [1, 1], f"same value, other type: {p and p['groups']}")


async def s_moved_and_order(C):
    """moved: entity -> category. order: the given groups first, unknown and forever groups left out, each group once."""
    P, _ = _mods(C)
    for moved in (["sensor.x"], "sensor.x", 5):
        _refuses(C, f"moved {moved!r}", lambda: P.validate({"moved": moved}), "Moved entities")
    for moved in ({"sensor.x": "nope"}, {"Bad id": "noise"}, {"sensor.x": None}, {5: "noise"}):
        _refuses(C, f"moved {moved}", lambda: P.validate({"moved": moved}), "Can't move")
    p = _ok(C, "a good move", lambda: P.validate({"moved": {"sensor.x": "noise", "light.y": "doors"}}))
    C.ck(p is None or p["moved"] == {"sensor.x": "noise", "light.y": "doors"}, f"moved came back as {p and p['moved']}")
    for gone in ("order", "default_floor"):  # alerts only: no trim order and no fewest days
        _refuses(C, f"the old setting {gone}", lambda gone=gone: P.validate({gone: []}), "Unknown setting in the settings")
    _refuses(C, "a group's old floor", lambda: P.validate({"groups": [{"name": "A", "days": 30, "floor": 7, "members": []}]}), "Unknown setting in A")


async def s_length(C):
    """'For comparing keep times: forever is longest.'"""
    P, _ = _mods(C)
    _try(C, "length of forever", lambda: P.length(None), float("inf"))
    _try(C, "forever longer than 100 years", lambda: P.length(None) > P.length(36500), True)
    for d in (1, 30, 36500):
        _try(C, f"length of {d}", lambda: P.length(d), d)


async def s_matches(C):
    """Does this rule cover this entity?"""
    P, _ = _mods(C)
    E = P.Entity
    e = E("sensor.phone_last_seen", integration="mobile_app", device_id="dev1", area_id="hall", kind="noise")
    for (t, v), want in ((("entity", "sensor.phone_last_seen"), True), (("entity", "sensor.phone"), False),
                         (("device", "dev1"), True), (("device", "dev2"), False), (("area", "hall"), True), (("area", "garage"), False),
                         (("integration", "mobile_app"), True), (("integration", "mqtt"), False),
                         (("kind", "noise"), True), (("kind", "doors"), False)):
        _try(C, f"rule {t}: {v} on {e.entity_id}", lambda: P.matches({"type": t, "value": v}, e), want)


async def s_resolve(C):
    """README: the most specific rule wins; on a tie the longest. Noise is stronger than a room or an integration; a device or the
    entity itself beats noise. Nothing matching: everything else."""
    P, _ = _mods(C)
    E = P.Entity

    def pol(*groups, rest=180):
        return P.validate({"default_days": rest, "groups": list(groups)})

    def who(p, ent):
        gid, days, member = P.resolve(p, ent)
        return gid, days, member and (member["type"], member["value"])

    garage_noise = E("sensor.garage_rssi", integration="mqtt", device_id="d1", area_id="garage", kind="noise")
    garage_energy = E("sensor.garage_power", integration="mqtt", device_id="d2", area_id="garage", kind="energy")
    for groups, ent, want, what in (
        ([g("Garage", 1825, ("area", "garage")), g("Noise", 30, ("kind", "noise"))], garage_noise, ("noise", 30, ("kind", "noise")), "noise beats a room"),
        ([g("Noise", 30, ("kind", "noise")), g("Garage", 1825, ("area", "garage"))], garage_noise, ("noise", 30, ("kind", "noise")), "noise beats a room, other order"),
        ([g("Mqtt", None, ("integration", "mqtt")), g("Noise", 30, ("kind", "noise"))], garage_noise, ("noise", 30, ("kind", "noise")), "noise beats an integration"),
        ([g("Noise", 30, ("kind", "noise")), g("Dev", 365, ("device", "d1"))], garage_noise, ("dev", 365, ("device", "d1")), "a device beats noise"),
        ([g("Noise", 30, ("kind", "noise")), g("Me", 365, ("entity", "sensor.garage_rssi"))], garage_noise, ("me", 365, ("entity", "sensor.garage_rssi")), "the entity beats noise"),
        ([g("Garage", 1825, ("area", "garage")), g("Power", 1095, ("kind", "energy"))], garage_energy, ("garage", 1825, ("area", "garage")), "a room beats a category"),
        ([g("Power", 3650, ("kind", "energy")), g("Garage", 30, ("area", "garage"))], garage_energy, ("garage", 30, ("area", "garage")), "a room beats a longer category"),
        ([g("All", None, ("integration", "mqtt")), g("One", 30, ("entity", "sensor.garage_power"))], garage_energy, ("one", 30, ("entity", "sensor.garage_power")), "entity beats integration, listed second"),
        ([g("One", 30, ("entity", "sensor.garage_power")), g("All", None, ("integration", "mqtt"))], garage_energy, ("one", 30, ("entity", "sensor.garage_power")), "entity beats integration, listed first"),
        ([g("Dev", 7, ("device", "d2")), g("Garage", 3650, ("area", "garage"))], garage_energy, ("dev", 7, ("device", "d2")), "a device beats a longer room"),
        ([g("Mq", 30, ("integration", "mqtt")), g("Power", 365, ("kind", "energy"))], garage_energy, ("power", 365, ("kind", "energy")), "a tie: the longest wins"),
        ([g("Power", 365, ("kind", "energy")), g("Mq", 30, ("integration", "mqtt"))], garage_energy, ("power", 365, ("kind", "energy")), "a tie: the longest wins, other order"),
        ([g("Mq", 3650, ("integration", "mqtt")), g("Power", None, ("kind", "energy"))], garage_energy, ("power", None, ("kind", "energy")), "a tie: forever beats 10 years"),
        ([g("Mq", 30, ("integration", "mqtt")), g("Power", 30, ("kind", "energy"))], garage_energy, ("mq", 30, ("integration", "mqtt")), "a full tie: the group listed first"),
        ([g("Power", 30, ("kind", "energy")), g("Mq", 30, ("integration", "mqtt"))], garage_energy, ("power", 30, ("kind", "energy")), "a full tie: the group listed first, other order"),
        ([g("Zwave", 30, ("integration", "zwave_js"))], garage_energy, (None, 180, None), "nothing matches: everything else"),
        ([], garage_energy, (None, 180, None), "no groups: everything else"),
    ):
        p = _ok(C, what, lambda: pol(*groups))
        if p is not None:
            _try(C, what, lambda: who(p, ent), want)


# ---------------------------------------------------------------- space.py


async def s_size_live(C):
    """live = what the database takes minus the room inside it that new rows use first."""
    _, S = _mods(C)
    for file, reusable, want in ((800, 300, 500), (300, 300, 0), (0, 0, 0), (100, 0, 100), (100, 150, 0)):
        _try(C, f"live of a {file} file with {reusable} reusable", lambda: S.Size(file, reusable).live, want)


async def s_repack_room(C):
    """'A repack writes a second copy; SQLite needs the copy and a journal of the same size.' So SQLite needs more than twice
    the file free (2.2 with margin), MariaDB and MySQL more than once (1.2). A disk that can't be seen: no."""
    _, S = _mods(C)
    for size, engine, want in ((S.Size(1000, 0), "sqlite", False), (S.Size(1000, 0), "mysql", False), (S.Size(1000, 0), None, False),
                               (S.Size(1000, 0, 10**6, 2300), "sqlite", True), (S.Size(1000, 0, 10**6, 2100), "sqlite", False),
                               (S.Size(1000, 0, 10**6, 1500), "sqlite", False), (S.Size(1000, 0, 10**6, 500), "sqlite", False),
                               (S.Size(1000, 0, 10**6, 1300), "mysql", True), (S.Size(1000, 0, 10**6, 2100), "mysql", True),
                               (S.Size(1000, 0, 10**6, 1100), "mysql", False), (S.Size(1000, 0, 10**6, 500), "mysql", False),
                               (S.Size(1000, 0, 10**6, 1500), None, True), (S.Size(1000, 0, 10**6, 1100), None, False),
                               (S.Size(1000, 0, 10**6, 2200), "sqlite", False), (S.Size(1000, 0, 10**6, 1200), "mysql", False),  # exactly: not more
                               (S.Size(1000, 900, 10**6, 1500), "sqlite", False)):  # the copy is of the whole file, gaps included
        _try(C, f"repack room, {engine}, file {size.file}, free {size.disk_free}", lambda: S.repack_room(size, engine), want)


async def s_malformed(C):
    """A save from the page or a script with the wrong shapes is refused with a message, never a crash (fixed 2026-12-17)."""
    P, _ = _mods(C)
    for raw, word, what in (
        ({"space": 5}, "Disk space", "space as a number"), ({"space": ["gb"]}, "Disk space", "space as a list"),
        ({"groups": [{"name": "G", "days": 30, "members": ["sensor.a"]}]}, "can't read the rule", "a rule that isn't a mapping"),
        ({"groups": [{"name": "G", "days": 30, "members": "sensor.a"}]}, "must be a list", "rules as text"),
        ({"groups": [{"name": "G", "days": 30, "members": [{"type": ["entity"], "value": "sensor.a"}]}]}, "can't read the rule", "a rule type that is a list"),
        ({"moved": {"sensor.a": ["noise"]}}, "Can't move", "a category that is a list"),
        ({"space": {"mode": "all"}}, "Unknown setting in space", "the old mode all"), ({"space": {"reserve": 10}}, "Unknown setting in space", "the old reserve"),
    ):
        _refuses(C, what, lambda raw=raw: P.validate(raw), word)


async def s_alert_settings(C):
    """Alerts only, one warning: the disk this full, 10 to 99 %, 80 by default, and where to send a message."""
    P, _ = _mods(C)
    p = _ok(C, "no disk settings", lambda: P.validate({}))
    C.ck(p is None or p["space"] == {"percent": 80, "alert_to": ""}, f"default disk settings: {p and p['space']}")
    for v in (10, 80, 99, 50.5):
        p = _ok(C, f"percent {v}", lambda: P.validate({"space": {"percent": v}}))
        C.ck(p is None or p["space"]["percent"] == v, f"percent {v} came back as {p and p['space']}")
    for v in (9, 100, "80", True, None):
        _refuses(C, f"percent {v!r}", lambda: P.validate({"space": {"percent": v}}), "enter a number from 10 to 99")
    p = _ok(C, "50.0 from a script", lambda: P.validate({"space": {"percent": 50.0, "alert_to": None}}))
    C.ck(p is None or (p["space"] == {"percent": 50, "alert_to": ""} and isinstance(p["space"]["percent"], int)), f"50.0 and 50 aren't the same settings: {p and p['space']}")


async def s_alert_status(C):
    """The level of the one warning; the disk almost full (over 95 %) is said whatever was chosen; unknown when the disk can't be seen."""
    _, S = _mods(C); G = 10**9; Z = S.Size
    sp = lambda percent=80: {"percent": percent, "alert_to": ""}
    for size, space, growth, level, days, what in (
        (Z(10 * G, 0, 100 * G, 50 * G), sp(), 0, "ok", None, "half full, nothing grows"),
        (Z(10 * G, 0, 100 * G, 25 * G), sp(), G, "soon", 5.0, "75 %, a GB a day: 5 days to 80 %"),
        (Z(10 * G, 0, 100 * G, 30 * G), sp(), G / 10, "ok", 100.0, "70 %, 100 days to go"),
        (Z(10 * G, 0, 100 * G, 20 * G), sp(), G, "full", None, "80 % reached"),
        (Z(10 * G, 0, 100 * G, 15 * G), sp(90), G, "soon", 5.0, "85 %, warn at 90"),
        (Z(10 * G, 0, 100 * G, 4 * G), sp(99), 0, "disk", None, "96 % full is said whatever the line"),
        (Z(10 * G, 0, 100 * G, 5 * G), sp(99), 0, "ok", None, "exactly 95 % is not almost full"),
        (Z(10 * G, 0, None, None), sp(), G, "unknown", None, "a disk that can't be seen"),
        (Z(0, 0, 100 * G, 20 * G, measured=False), sp(), 0, "full", None, "the database silent, the disk at 80 %"),
        (Z(0, 0, 100 * G, 4 * G, measured=False), sp(), G, "disk", None, "the database silent, the disk 96 % full"),
        (Z(0, 0, None, None, measured=False), sp(), G, "unknown", None, "the database silent, the disk unseen"),
    ):
        got = S.status(size, space, [(growth, math.inf)])
        C.ck(got["level"] == level and got["days"] == days, f"{what}: {got}, want {level} {days}")
    got = S.status(Z(10 * G, 0, 100 * G, 26 * G), sp(), [(G, math.inf)])
    C.ck(got["level"] == "soon" and got["days"] == 6.0, f"74 % full, a GB a day: soon in 6 days, got {got}")
    # 10 GB to go. What reaches its keep time stops adding
    for growing, days, what in (
        ([(G, 9)], None, "a GB a day for 9 days never gets there"),
        ([(G, 10)], 10.0, "a GB a day for 10 days just gets there"),
        ([(G, 5), (G / 10, math.inf)], 50.0, "5.5 GB in 5 days, then a tenth a day: 45 days more"),
        ([(G / 10, math.inf), (G, 5)], 50.0, "the same, the other way around"),
        ([(G, 5), (G, 2), (G, 0), (G, -30)], None, "7 GB, and nothing from what is at its keep time already"),
        ([(0, math.inf)], None, "nothing grows"), ([], None, "nothing is known"),
    ):
        got = S.status(Z(10 * G, 0, 100 * G, 30 * G), sp(), growing); C.ck(got["level"] == ("soon" if days and days < 14 else "ok") and got["days"] == days, f"{what}: {got}, want {days}")


async def s_d19_gone(C):
    """The old disk choices, patterns and domains are refused, not quietly dropped; trim_untested is off unless it is exactly true."""
    P, _ = _mods(C)
    for key, value in (("mode", "percent"), ("gb", 20), ("free", 10), ("disk", "auto")):
        _refuses(C, f"the old space key {key}", lambda: P.validate({"space": {"percent": 80, key: value}}), "Unknown setting in space")
    for kind, value in (("glob", "*_last_seen"), ("domain", "light")):
        _refuses(C, f"a {kind} rule", lambda: P.validate({"groups": [g("G", 30, (kind, value))]}), "can't read the rule")
    _try(C, "the rule types", lambda: sorted(P.LEVELS), ["area", "device", "entity", "integration", "kind"])
    for raw, want in (({}, False), ({"trim_untested": True}, True), ({"trim_untested": "yes"}, False), ({"trim_untested": 1}, False)):
        p = _ok(C, f"trim_untested {raw}", lambda: P.validate(raw))
        C.ck(p is None or p["trim_untested"] is want, f"trim_untested from {raw}: {p and p['trim_untested']!r}")


async def s_classify_hints(C):
    """State attributes can hold anything; only text is a hint, and nothing else breaks the category."""
    K = sys.modules[f"custom_components.{C.D}.kinds"]
    for dc, unit in ((["temperature"], None), ({"x": 1}, 5), (None, ["°C"]), (7, {"u": 1})):
        try:
            got = K.classify("sensor.odd_hint", dc, None, unit)
        except Exception as err:  # noqa: BLE001
            got = f"{type(err).__name__}"
        C.ck(got in K.KINDS, f"device_class {dc!r}, unit {unit!r}: {got}")
    C.ck(K.classify("sensor.t", "temperature", None, "°C") == K.classify("sensor.t", "temperature", None), "a real hint stopped counting")


SCENARIOS = [s_d19_gone, s_classify_hints, s_alert_settings, s_alert_status, s_days, s_settings_shape, s_group_names, s_members, s_moved_and_order, s_length, s_matches, s_resolve,
             s_size_live, s_repack_room, s_malformed]
