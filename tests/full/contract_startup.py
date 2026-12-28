"""startup: starting from the saved file (revision check, broken/suspect, first settings, the late start after Home Assistant
started), stopping, writing the file, the nightly timer, renames (rules, moves, promises, counts and ids follow, also swaps and
chains while Home Assistant was off), the entity list, and the listeners that keep queued deletions and the file up to date.

Expected values come from README.md, docstrings and comments in manager.py, the public rules (policy.validate, kinds.classify) and
hand arithmetic on the made-up history (one row per day, row d is d.5 days old).
"""
from harness import *  # noqa: F403
import os, sys, threading
from datetime import timedelta
from homeassistant.const import EVENT_HOMEASSISTANT_STARTED
from homeassistant.core import CoreState, State
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.storage import Store

P = "sensor.startup_"
AT = "2026-12-01T00:00:00+00:00"


# --- small helpers (copied here, not shared) ------------------------------------------------------

async def start(C, data=None, usage=None, limit=36500, armed=False, rev=None, starting=False):
    """Like C.fresh, but can leave a usage file (so the start doesn't count rows) and start while Home Assistant is still starting."""
    h = C.h
    await C.unload(); h.data.pop(C.mod.GUARD, None); C.i.keep_days, C.i.auto_purge, C.i.auto_repack = limit, True, True
    for key in (C.D, f"{C.D}.usage"):
        await Store(h, 1, key).async_remove()
    if data is not None:
        await Store(h, 1, C.D).async_save(data)
    if usage is not None:
        await Store(h, 1, f"{C.D}.usage").async_save(usage)
    await no_numbers(h)
    h.states.async_set(C.rev_entity, str(rev if rev is not None else (data or {}).get("rev", 0))); await drain(h)  # what the database last saw
    h.states.async_remove(C.rev_entity)
    h.config_entries.async_update_entry(h.config_entries.async_get_entry("e1"), data={"armed": True} if armed else {} if data is None and usage is None else {"saved": True})
    for (dom, key) in list(ir.async_get(h).issues):
        if dom == C.D:
            ir.async_delete_issue(h, C.D, key)
    if starting:
        h.set_state(CoreState.starting)
    try:
        return await C.setup()
    except BaseException:
        h.set_state(CoreState.running)
        raise


def running(C):
    if C.h.state is not CoreState.running:
        C.h.set_state(CoreState.running)


def usage_of(*names, rows=500):
    return {"usage": {n: {"rows": rows, "bytes": rows * 100, "week": 7, "oldest": time.time() - rows * 86400} for n in names}, "at": AT}


async def history(C, eid, days):
    """History only: rows, no state, no registry entry."""
    def f(s, now=time.time()):
        mm = StatesMeta(entity_id=eid); s.add(mm); s.flush()
        s.add_all([States(metadata_id=mm.metadata_id, state=str(d), last_updated_ts=now - d * 86400 - 43200) for d in range(days)])
    await job(C.h, f)


def bare(C, name):
    """A registry entity without a state and without any history."""
    C.reg.async_get_or_create("sensor", "mqtt", name, suggested_object_id=name)
    return f"sensor.{name}"


def members(policy):
    return {g["id"]: g["members"] for g in policy["groups"]}


def ent_rule(v):
    return {"type": "entity", "value": v}


def rows(x):
    return {r["id"]: r for r in x.overview()["entities"]}


def handles(C, x, name):
    """Timers that will call x.<name>, with their due time."""
    tag = f"Manager.{name} of <custom_components.{C.D}.manager.Manager object at {hex(id(x))}>"

    def reaches(o, depth):
        if depth > 6 or o is None:
            return False
        if getattr(o, "__self__", None) is x and getattr(o, "__name__", "") == name:
            return True
        for a in ("job", "_job", "_run_job", "target", "func", "_callback", "action", "__self__", "args", "_args"):
            v = getattr(o, a, None)
            if isinstance(v, tuple):
                if any(reaches(z, depth + 1) for z in v):
                    return True
            elif v is not None and v is not o and reaches(v, depth + 1):
                return True
        return False
    return [t for t in C.h.loop._scheduled if not t.cancelled() and (tag in repr(t) or reaches(t, 0))]


async def settle(C):
    for _ in range(3):
        await asyncio.sleep(0)
    await C.h.async_block_till_done()


class HeldSize:
    """The first space check waits at the disk measurement until released, so what the start itself wrote can be looked at."""

    def __init__(self, C):
        self.C, self.go, self.real = C, threading.Event(), C.mod.engine.read_size

    def __enter__(self):
        real, go = self.real, self.go
        def held(*a):
            go.wait(10)
            return real(*a)
        self.C.mod.engine.read_size = held
        return self

    def __exit__(self, *_exc):
        self.go.set(); self.C.mod.engine.read_size = self.real


def fixed_size(C):
    """A database on a disk that can't be seen: no free-space figures."""
    real = C.mod.engine.read_size
    C.mod.engine.read_size = lambda *_a: C.mod.space.Size(10 ** 6, 0)
    return real


# --- first start, fields of the saved file ----------------------------------------------------------

async def s_first_start(C):
    """A new install is not broken, writes no promises, and starts with everything kept 100 years, whatever the recorder keeps now (README: Simple and Advanced)."""
    x = await C.fresh()
    C.ck(not x.broken and not C.issue("settings_broken"), f"a first start without any file is broken: {x.broken}")
    for limit, days, shared in ((1, 36500, 36500), (366, 36500, 36500), (40000, 36500, 36500)):
        x = await C.fresh(limit=limit)
        C.ck(x.policy["default_days"] == days and x.policy["events_days"] == shared == x.policy["stats_days"],
             f"first settings with purge_keep_days {limit}: rest {x.policy['default_days']}, events {x.policy['events_days']} (want {days}, {shared})")
    x = await C.fresh(armed=True)
    C.ck(x.broken and x.overview()["broken"] == x.broken["error"], f"a broken setup isn't shown as such on the page: {x.broken}")
    # Never armed: nothing promised, also after a change is written down ("nothing was promised before trimming was turned on")
    un = await C.ent("startup_un", rows=0)
    x = await start(C, data={"rev": 2, "policy": C.pol(on=False, rest=400)}, rev=2)
    C.ck(not x.ledger.promises and not (await C.store()).get("ledger"), f"promises while trimming was never on: {list(x.ledger.promises)[:4]}")
    C.devs.async_update_device(C.made[un], name_by_user="startup un"); await settle(C); await later(C.h, x)
    C.ck(not x.ledger.promises and not (await C.store()).get("ledger"), f"writing down a change promised something while never on: {list(x.ledger.promises)[:4]}")
    # Broken: writing down a change must not promise what the default settings say
    x = await C.fresh(armed=True)
    C.devs.async_update_device(C.made[un], name_by_user="startup un 2"); await settle(C); await later(C.h, x)
    C.ck(not x.ledger.promises and "ledger" not in await C.store(), f"a broken start promised its stand-in settings: {list(x.ledger.promises)[:4]}")


async def s_saved_fields(C):
    """What the file says is read back: counts; a missing revision means 0. A file from the version that cut for space still loads."""
    data = {"rev": 2, "policy": C.pol(on=False), "last_space": {"at": AT, "cuts": []}, "anchor": 5, "hit": 3, "frees": []}
    real = fixed_size(C)
    try:
        x = await start(C, data=data, usage=usage_of(C.a), rev=2)
        C.ck(x.overview()["usage_at"] == AT, f"the saved counts weren't used at start (counting is slow): {x.overview()['usage_at']}")
        C.ck(not x.broken, f"a file with the old space fields counts as broken: {x.broken}")
        await x._save(); st = await C.store()
        C.ck(not {"last_space", "anchor", "hit", "frees"} & set(st), f"old space fields are written again: {sorted(set(st) & {'last_space', 'anchor', 'hit', 'frees'})}")
    finally:
        C.mod.engine.read_size = real
    x = await start(C, data={"armed": True, "ledger": {"!stats": [1]}, "policy": C.pol(on=False)}, rev=1)
    C.ck(x.broken and "older" in x.broken["error"], f"a file without a revision (0) older than the database (1) isn't suspect: {x.broken}")
    # Slim-down: settings in the form of the version that cut for space count as damaged; nothing is trimmed until a person saves
    old = {"enabled": True, "time": "03:30", "default_days": 90, "default_floor": 30, "events_days": 90, "stats_days": 90, "moved": {}, "order": [""], "groups": [],
           "space": {"mode": "gb", "reserve": 10, "percent": 50, "gb": 7, "disk": "other", "alert_to": ""}}
    x = await start(C, data={"armed": True, "rev": 3, "policy": old, "ledger": {"!stats": [1]}}, rev=3)
    C.ck(x.broken and not x.trimming, f"an old-form settings file is trusted: broken {x.broken}")
    x = await start(C, data={"armed": True, "rev": 3, "policy": C.pol(on=False), "ledger": {"!stats": [1, 1]}}, rev=3)
    C.ck(x.broken and not x.trimming, f"old two-number promises are trusted: broken {x.broken}")

async def s_damaged_files(C):
    """The notice says what is really wrong with the file, and whatever is wrong, it is broken (not trusted)."""
    bad = {"enabled": False, "default_days": "abc"}
    try:
        C.validate(bad); msg = None
    except C.PE as err:
        msg = str(err)
    x = await start(C, data={"armed": True, "ledger": {"!stats": [1]}, "rev": 1, "policy": bad}, rev=5)
    C.ck(x.broken and x.broken["error"] == msg, f"damaged settings: notice {x.broken and x.broken['error']!r}, want {msg!r}")
    x = await start(C, data={"armed": True, "rev": 1}, rev=1)
    C.ck(x.broken and "no saved settings" in x.broken["error"], f"a file without settings and promises: {x.broken}")
    kept = {P + "kept": [400]}
    x = await start(C, data={"armed": True, "rev": 1, "policy": C.pol(on=False), "ledger": kept}, rev=5)
    C.ck(x.broken and (await C.store()).get("ledger") == kept, f"a suspect file lost its promises when written again: {(await C.store()).get('ledger')}")
    real = C.mod.Ledger.__dict__["load"]
    def boom(cls, data):
        raise ValueError()  # something wrong without a message
    C.mod.Ledger.load = classmethod(boom)
    try:
        x = await start(C, data={"armed": True, "ledger": {"!stats": [1]}, "rev": 1, "policy": C.pol(on=False)}, rev=1)
    finally:
        C.mod.Ledger.load = real
    C.ck(x.broken and x.broken["error"], f"promises that can't be read without a message are trusted: {x.broken}")


async def s_restart_quiet(C):
    """A restart without changes keeps the revision."""
    x = await C.fresh(); await C.save(C.pol(rest=45)); r = x.rev
    x = await C.reload(); C.ck(x.rev == r and (await C.store()).get("rev") == r, f"a plain restart moved the revision {r} -> {x.rev}")
    x = await C.reload(); C.ck(x.rev == r and not x.broken, f"a second plain restart: revision {r} -> {x.rev}, broken {x.broken}")


async def s_held_at_start(C):
    """Promises longer than the settings show as held right after a restart, without waiting for a count."""
    he = await C.ent("startup_he")
    x = await start(C, data={"armed": True, "rev": 3, "policy": C.pol(on=False, rest=45), "ledger": {he: [400]}}, usage=usage_of(he), rev=3)
    C.ck(C.issue("held") and he in {v["id"] for v in x.held_view()}, "a held promise isn't shown after a restart")


async def s_start_note(C):
    """After the start, what applies is written down within seconds (also the category of state-only entities); the clock check runs every 5 minutes."""
    so = P + "so"
    C.h.states.async_set(so, "unavailable", {"device_class": "temperature", "unit_of_measurement": "°C"})
    with HeldSize(C):
        x = await start(C, data={"armed": True, "rev": 3, "policy": C.pol(on=False, rest=45), "ledger": {"!stats": [1]}}, usage=usage_of(C.a), rev=3)
        t1 = C.h.loop.time()
        ticks, notes = handles(C, x, "_tick"), handles(C, x, "_note")
        C.ck(ticks and min(t.when() for t in ticks) <= t1 + 300.5, f"the clock check runs later than every 5 minutes: {[round(t.when() - t1) for t in ticks]}")
        C.ck(not notes or min(t.when() for t in notes) <= t1 + 5.05, f"the write-down after the start comes later than 5 seconds: {[round(t.when() - t1, 2) for t in notes]}")
        C.h.states.async_set(so, "20", {"device_class": "temperature", "unit_of_measurement": "°C"}); await settle(C)
        await later(C.h, x)
        got = (await C.store()).get("kinds", {}).get(so)
        C.ck(got == "climate", f"the category of a state-only entity that came online isn't written down after the start: {got}")
    await drain(C.h); await asyncio.sleep(.1)
    C.h.states.async_remove(so)


async def s_late_start(C):
    """Home Assistant still starting: the recorder is paused at once, nothing is forgotten, the nightly waits quietly, nothing new is promised.
    Then Home Assistant starts and the rest happens."""
    ls = await C.ent("startup_ls"); ghost = P + "ghost"
    try:
        x = await start(C, data={"armed": True, "rev": 4, "policy": C.pol(rest=300), "ledger": {ghost: [5000], ls: [45]}},
                        usage=usage_of(ls), limit=400, rev=4, starting=True)
        C.ck(not x.started, "setup: started although Home Assistant is still starting")
        C.ck(not C.i.auto_purge and C.i.keep_days >= 5000 and C.issue("limit_too_short"), f"the recorder isn't paused while Home Assistant starts: {C.i.auto_purge} {C.i.keep_days}")
        await x.async_refresh()
        C.ck(ghost in x.ledger.promises, "a count before Home Assistant started forgot a promise (state-only entities only exist later)")
        try:
            await x._nightly(dt_util.now())
        except Exception as err:  # noqa: BLE001
            C.ck(False, f"the nightly before Home Assistant started failed: {err}")
        await x._note()  # as a stop or unload would
        got = (await C.store()).get("ledger", {}).get(ls)
        C.ck(got == [45], f"before Home Assistant started, a write-down promised the settings early: {got}")
        others = C.h.bus.async_listeners().get(EVENT_HOMEASSISTANT_STARTED, 0)
        C.ck(others == 1, f"setup: {others} listeners for homeassistant_started")
        running(C); C.h.bus.async_fire_internal(EVENT_HOMEASSISTANT_STARTED)
        C.devs.async_update_device(C.made[ls], name_by_user="startup ls")  # a change while the late start is still writing
        await settle(C); await drain(C.h)
        C.ck(x.started and (x.ledger.promises.get(ls) or C.mod.Keep(0)).days >= 300, f"the late start didn't finish: {x.started} {x.ledger.promises.get(ls)}")
        await C.unload()
        C.ck("_note" not in C.timers(x), f"a write-down timer outlives the unload: {C.timers(x)}")
        # an armed file with an empty promise list stays readable over two starts before Home Assistant has started
        x = await start(C, data={"armed": True, "rev": 6, "policy": C.pol(on=False), "ledger": {"!stats": [1]}}, rev=6, starting=True)
        await C.unload(); x = await C.setup()
        C.ck(not x.broken, f"a restart while starting made the file unreadable: {x.broken}")
    finally:
        running(C)
    await C.fresh()


async def s_revision_unregistered(C):
    """Without the revision sensor in the registry only the revision events can answer. No record at all: not trusted, also when trimming
    was never on, since such a file can come back from a backup too. A new install has no file, and is fine."""
    from homeassistant.components.recorder.db_schema import Events, EventTypes
    from sqlalchemy import select
    def no_events(s):
        if tid := s.execute(select(EventTypes.event_type_id).where(EventTypes.event_type == "history_tiers_revision")).scalar():
            s.execute(Events.__table__.delete().where(Events.event_type_id == tid))
    await C.unload(); C.reg.async_remove(C.rev_entity); await job(C.h, no_events)
    x = await start(C, data={"armed": True, "rev": 0, "ledger": {"!stats": [1]}, "policy": C.pol(on=False)}, rev=0)
    C.ck(x.broken and "no record" in x.broken["error"], f"trimming was on, the database can't confirm the settings, yet they are trusted: {x.broken}")
    await C.unload(); C.reg.async_remove(C.rev_entity); await job(C.h, no_events)
    x = await start(C, data={"armed": False, "rev": 0, "ledger": {"!stats": [1]}, "policy": C.pol(on=False)}, rev=0)
    C.ck(x.broken and x.armed, f"a file that the database knows nothing of is trusted because trimming was never on: {x.broken}")
    await C.unload(); C.reg.async_remove(C.rev_entity); await job(C.h, no_events)
    x = await start(C, rev=0)
    C.ck(not x.broken and not x.armed, f"a new install is refused: {x.broken}")
    back = C.reg.async_get_entity_id("sensor", C.D, f"{C.D}_revision")
    C.ck(back == C.rev_entity, f"setup: the revision sensor came back as {back}")


# --- renames ----------------------------------------------------------------------------------------

async def s_catch_up(C):
    """Renamed while Home Assistant was off: rules, moves and promises follow at the next start, as one change; history stays."""
    cu = await C.ent("startup_cu"); uid = C.reg.async_get(cu).id; old = P + "cu_old"
    data = {"armed": True, "rev": 7, "policy": C.pol(rest=45, groups=[C.grp("own", 400, ("entity", old))], moved={old: "climate"}),
            "ledger": {old: [400]}, "ids": {old: uid}}
    x = await start(C, data=data, rev=7)
    C.ck(x.rev == 8, f"a rename while off: revision 7 -> {x.rev}, want one change")
    pol = (await C.store())["policy"]
    C.ck(members(pol)["own"] == [ent_rule(cu)] and pol["moved"] == {cu: "climate"}, f"rule/move didn't follow a rename while off: {members(pol)['own']} {pol['moved']}")
    C.ck((x.ledger.promises.get(cu) or C.mod.Keep(0)).days >= 400, f"promise didn't follow: {x.ledger.promises.get(cu)}")
    await C.refused(x.async_set_policy(C.pol(on=False, rest=45), 7), "changed somewhere else")
    await x.async_run(); await drain(C.h)
    C.ck(await C.rows_older(cu, 100) > 0, "history of an entity renamed while off was trimmed to the old 45 days")
    x = await C.reload(); C.ck(x.rev == 8, f"a restart after catching up moved the revision again: {x.rev}")


async def s_live_rename(C):
    """A rename: the rule, the move, the promise, the counts and the id follow at once; unrelated rules and device rules stay as typed."""
    rf1 = await C.ent("startup_rf1"); rf2 = await C.ent("startup_rf2"); rfu = await C.ent("startup_rfu", rows=0); nr = bare(C, "startup_nr")
    rf1b, rf2b, nr2 = P + "rf1b", P + "rf2b", P + "nr2"
    groups = [C.grp("short", 30, ("entity", rf1b)), C.grp("pat", 100, ("device", C.made[rf1])), C.grp("keep", 400, ("entity", rf1)),
              C.grp("other", 200, ("entity", rfu), ("area", "startup_zz")), C.grp("tie_a", 300, ("entity", rf2)), C.grp("tie_b", 300, ("entity", rf2b)),
              C.grp("bare", 150, ("entity", nr))]
    x = await C.fresh(); await C.save(C.pol(rest=45, groups=groups, moved={rf1: "climate"})); await later(C.h, x)
    C.ck(rf1 in x.usage and nr not in x.usage, "setup: counts")
    uid, r0 = C.reg.async_get(rf1).id, x.rev
    C.ren(rf1, rf1b); await settle(C)
    C.ck(x.rev == r0 + 1, f"a rename: revision {r0} -> {x.rev}")
    C.ck(C.h.states.get(C.rev_entity).state == str(getattr(x, "marker", x.rev)), f"the revision sensor says {C.h.states.get(C.rev_entity).state}, settings {x.rev}: the database won't know")
    st = await C.store(); mm = members(st["policy"])
    C.ck(mm["keep"] == [ent_rule(rf1b)] and mm["short"] == [], f"the rule didn't follow to its own (longest) group: keep {mm['keep']}, short {mm['short']}")
    C.ck(mm["pat"] == [{"type": "device", "value": C.made[rf1]}], f"a device rule changed with a rename: {mm['pat']}")
    C.ck(mm["other"] == [ent_rule(rfu), {"type": "area", "value": "startup_zz"}], f"an unrelated rule changed: {mm['other']}")
    C.ck(not any(m == ent_rule(rf1) for ms in mm.values() for m in ms), "a rule still names the old name")
    C.ck(st["policy"]["moved"] == {rf1b: "climate"}, f"the move didn't follow: {st['policy']['moved']}")
    p = x.ledger.promises
    C.ck((p.get(rf1b) or C.mod.Keep(0)).days >= 400 and (p.get(rf1) or C.mod.Keep(0)).days >= 400, f"promises after the rename: new {p.get(rf1b)}, old {p.get(rf1)}")
    C.ck(st["ids"].get(rf1b) == uid and rf1 not in st["ids"], f"ids after the rename: {st['ids'].get(rf1b)} {st['ids'].get(rf1)}")
    await drain(C.h); seen = rows(x)
    C.ck(seen.get(rf1b, {}).get("rows", 0) >= 500 and seen.get(rf1, {}).get("rows", 0) == 0, f"the page shows rows new {seen.get(rf1b, {}).get('rows')}, old {seen.get(rf1, {}).get('rows')}")
    C.ren(rf2, rf2b); await settle(C); mm = members((await C.store())["policy"])
    C.ck(mm["tie_a"] == [ent_rule(rf2b)] and mm["tie_b"] == [], f"on equal days the rule didn't stay in its own group: {mm['tie_a']} {mm['tie_b']}")
    r1 = x.rev; C.ren(nr, nr2); await settle(C); mm = members((await C.store())["policy"])
    C.ck(x.rev == r1 + 1 and mm["bare"] == [ent_rule(nr2)], f"renaming an entity without history: revision {r1} -> {x.rev}, rule {mm['bare']}")
    await x.async_run(); await drain(C.h)
    C.ck(await C.rows_older(rf1b, 100) > 0 and await C.rows_older(rf2b, 100) > 0, "history of renamed entities was trimmed to the rest's 45 days")
    r2 = x.rev; x = await C.reload()
    C.ck(not x.broken and x.rev == r2, f"after renames a restart: broken {x.broken and x.broken['error']}, revision {r2} -> {x.rev}")


async def s_rename_onto_history(C):
    """Renamed onto a name that has history of its own: the recorder can't merge them, so the rows stay under both names and so do the counts."""
    n1 = await C.ent("startup_n1"); n2 = P + "n2"; await history(C, n2, 300)
    x = await C.fresh(); await C.save(C.pol(rest=45, groups=[C.grp("own", 400, ("entity", n1))])); await x.async_refresh()
    C.ren(n1, n2); await settle(C); await drain(C.h)
    C.ck(await C.rows_older(n1, 0) >= 500, "setup: the recorder merged the two histories")
    seen = rows(x)
    C.ck(seen.get(n1, {}).get("rows", 0) >= 500 and 300 <= seen.get(n2, {}).get("rows", 0) < 500, f"the page shows rows old {seen.get(n1, {}).get('rows')}, new {seen.get(n2, {}).get('rows')}")
    await x.async_run(); await drain(C.h)
    C.ck(await C.rows_older(n1, 100) > 0 and await C.rows_older(n2, 100) > 0, "history left under one of the two names was trimmed")


async def swap_setup(C, tag):
    """Two entities swap names and two are renamed in a chain while the integration is unloaded; then it starts again."""
    s1, s2, c1, c2 = (await C.ent(f"startup_{tag}s1"), await C.ent(f"startup_{tag}s2", rows=200), await C.ent(f"startup_{tag}c1"), await C.ent(f"startup_{tag}c2", rows=200))
    c3, tmp = f"{P}{tag}c3", f"{P}{tag}tmp"
    groups = [C.grp("g1", 400, ("entity", s1)), C.grp("g2", 100, ("entity", s2)), C.grp("c1g", 400, ("entity", c1)), C.grp("c2g", 100, ("entity", c2))]
    x = await C.fresh(); await C.save(C.pol(rest=45, groups=groups, moved={s1: "climate"})); await x.async_refresh(); r0 = x.rev
    await C.unload()
    C.ren(s1, tmp); C.ren(s2, s1); C.ren(tmp, s2); C.ren(c2, c3); C.ren(c1, c2); await drain(C.h)
    return await C.setup(), r0, (s1, s2, c1, c2, c3)


async def s_swap_chain_offline(C):
    """Swapped and passed-on names while off: rules and moves follow the entities all at once, and history under every name keeps its promise."""
    x, r0, (s1, s2, c1, c2, c3) = await swap_setup(C, "w")
    C.ck(x.rev == r0 + 1, f"renames while off: revision {r0} -> {x.rev}")
    pol = (await C.store())["policy"]; mm = members(pol)
    C.ck(mm["g1"] == [ent_rule(s2)] and mm["g2"] == [ent_rule(s1)], f"a swap: rules {mm['g1']} {mm['g2']}")
    C.ck(mm["c1g"] == [ent_rule(c2)] and mm["c2g"] == [ent_rule(c3)], f"a chain: rules {mm['c1g']} {mm['c2g']}")
    C.ck(pol["moved"] == {s2: "climate"}, f"a swap: moves {pol['moved']}")
    await x.async_run(); await drain(C.h)
    C.ck(await C.rows_older(s2, 100) > 0 and await C.rows_older(s1, 100) > 0 and await C.rows_older(c2, 100) > 0, "history of swapped or passed-on names was trimmed")


# --- listeners: registry changes, the write-down, the entity list -----------------------------------------

async def s_registry_updates(C):
    """Other registry changes aren't renames; changes reach queued deletions; each change is written down within 5 seconds; no timer stays."""
    room = C.areas.async_get_or_create("Startup room").id
    ea, eb, ec, ed = [await C.ent(f"startup_r{k}") for k in "abcd"]
    x = await C.fresh(); await C.save(C.pol(rest=45, groups=[C.grp("room", 400, ("area", room))])); await later(C.h, x)
    r = x.rev
    C.reg.async_update_entity(ea, name="Startup friendly"); bare(C, "startup_newone"); await settle(C)
    C.ck(x.rev == r, f"a name change or a new entity counted as a change: revision {r} -> {x.rev} (an open page can't save)")
    go = await C.blocked()
    try:
        await x.async_run(); p = x._permit
        C.devs.async_update_device(C.made[eb], area_id=room); await asyncio.sleep(0); await asyncio.sleep(0)
        C.reg.async_update_entity(ea, area_id=room); await asyncio.sleep(0); await asyncio.sleep(0)
        C.ck(p.valid and (p.days.get(eb) or 0) >= 400 and (p.days.get(ea) or 0) >= 400, f"moves into a longer room didn't reach what was queued: device {p.days.get(eb)}, entity {p.days.get(ea)}")
    finally:
        go.set()
    await drain(C.h)
    C.ck(await C.rows_older(ea, 100) > 0 and await C.rows_older(eb, 100) > 0, "rows of entities moved into a longer room were deleted by work queued before")
    await later(C.h, x)
    for e in (ec, ed):  # one after the other: each is written down by itself
        t0 = C.h.loop.time(); C.devs.async_update_device(C.made[e], area_id=room); t1 = C.h.loop.time()
        notes = handles(C, x, "_note")
        C.ck(notes and min(t.when() for t in notes) <= t1 + 5.05, f"a move isn't written down within 5 seconds: {[round(t.when() - t0, 2) for t in notes]}")
        await later(C.h, x)
        got = (await C.store())["ledger"].get(e)
        C.ck(got and got[0] >= 400, f"a move into a longer room isn't written down: {e} {got}")
    C.devs.async_update_device(C.made[ec], name_by_user="startup x"); C.devs.async_update_device(C.made[ec], name_by_user="startup y"); await settle(C)
    await C.unload()
    C.ck("_note" not in C.timers(x), f"a write-down timer outlives the unload after two quick changes: {C.timers(x)}")
    await C.fresh()


async def s_note_reaches_queue(C):
    """Writing down lengthens what queued deletions may take: a state-only entity that turns out to be 'climate' keeps its 400 days."""
    qa = P + "qa"; await history(C, qa, 500); qd = await C.ent("startup_qd", rows=0)
    attrs = {"device_class": "temperature", "unit_of_measurement": "°C"}
    C.h.states.async_set(qa, "unavailable", attrs)
    x = await C.fresh(); await C.save(C.pol(rest=45, groups=[C.grp("warm", 400, ("kind", "climate"))])); await later(C.h, x)
    go = await C.blocked()
    try:
        await x.async_run(); p = x._permit
        C.ck((p.days.get(qa) or 0) < 400, f"setup: the offline entity was already 'climate': {p.days.get(qa)}")
        C.devs.async_update_device(C.made[qd], name_by_user="startup qd"); await asyncio.sleep(0); await asyncio.sleep(0)  # something else changed: a write-down is due
        C.h.states.async_set(qa, "20", attrs); await asyncio.sleep(0)
        await later(C.h, x)
        C.ck(p.valid and (p.days.get(qa) or 0) >= 400, f"the write-down didn't reach what was queued: {p.days.get(qa)}")
    finally:
        go.set()
    await drain(C.h)
    C.ck(await C.rows_older(qa, 100) > 0, "rows of an entity that is now 'climate' (400 days) were deleted by work queued before")
    C.h.states.async_remove(qa)


async def s_measures(C):
    """Docstring of _measures_changed: only the state of entities without a registry entry matters, and only its category hints."""
    x = await C.fresh(); f = x._measures_changed; so = P + "ms"
    t = {"device_class": "temperature"}; h2 = {"device_class": "humidity"}; tu = {"device_class": "temperature", "unit_of_measurement": "°C"}
    cases = [(None, State(so, "1", t), True, "appears"), (State(so, "1", t), State(so, "2", t), False, "only the value changes"),
             (State(so, "2", t), None, False, "is removed"), (State(so, "2", t), State(so, "2", h2), True, "device class changes"),
             (State(so, "2", t), State(so, "2", tu), True, "unit changes"), (State(C.a, "1", t), State(C.a, "1", h2), False, "has a registry entry")]
    for old, new, want, what in cases:
        eid = (new or old).entity_id
        try:
            got = f({"entity_id": eid, "old_state": old, "new_state": new})
        except Exception as err:  # noqa: BLE001
            got = f"crash {type(err).__name__}"
        C.ck(got is want, f"a state-only entity that {what}: {got}, want {want}")


async def s_entities(C):
    """Categories and rooms (README: categories, rooms): names decide only when nothing else does, an entity's own room and device class count,
    and only what fits nowhere takes its device's category."""
    off = P + "off_rssi"; C.h.states.async_set(off, "unavailable")
    room = C.areas.async_get_or_create("Startup own room").id
    oa = await C.ent("startup_oa", C.one, rows=0); C.reg.async_update_entity(oa, name="Startup oa", area_id=room)
    udc = await C.ent("startup_udc", rows=0); C.reg.async_update_entity(udc, device_class="temperature")
    lk = await C.ent("startup_lk", domain="lock", rows=0); lkt = await C.ent("startup_lkt", rows=0, device=C.made[lk], dc="temperature"); lkx = await C.ent("startup_lkx", rows=0, device=C.made[lk])
    x = await C.fresh(); found = x.entities()
    C.ck(found[off].kind == "noise", f"an offline state-only entity named *_rssi: {found[off].kind}")
    C.ck(x.resolve_all(C.pol(groups=[C.grp("r", 400, ("area", room))]))[oa][0] == "r", "an entity's own room doesn't count over its device's")
    C.ck(found[udc].kind == "climate", f"a device class set by the person: {found[udc].kind}")
    C.ck(found[lkt].kind == "climate" and found[lkx].kind == "doors", f"on a lock: temperature {found[lkt].kind}, unlabelled {found[lkx].kind}")
    C.h.states.async_remove(off)


# --- the nightly timer, counting ------------------------------------------------------------------------

async def s_nightly(C):
    """Every night: a run while trimming is on, a count while it is off (docstring of async_refresh)."""
    ni = await C.ent("startup_ni")
    x = await C.fresh(); await C.save(C.pol(rest=100))
    try:
        await x._nightly(dt_util.now())
    except Exception as err:  # noqa: BLE001
        C.ck(False, f"the nightly run failed: {err}")
    await drain(C.h)
    C.ck(x.last_run and await C.rows_older(ni, 105) == 0 and await C.rows_older(ni, 90) > 0, f"the nightly didn't trim: {x.last_run}")
    await x.async_set_policy(C.pol(on=False, rest=100), x.rev); before = dt_util.utcnow()
    try:
        await x._nightly(dt_util.now())
    except Exception as err:  # noqa: BLE001
        C.ck(False, f"the nightly count failed: {err}")
    u = await Store(C.h, 1, f"{C.D}.usage").async_load() or {}
    C.ck(x.usage_at and dt_util.parse_datetime(x.usage_at) >= before and u.get("at") == x.usage_at, f"no count at night while trimming is off: {x.usage_at}")


async def s_schedule(C):
    """The nightly runs at the set time only: changing the time drops the old one."""
    x = await C.fresh(); await C.save(C.pol(rest=45, time="03:30"))
    await x.async_set_policy(C.pol(on=False, rest=45, time="05:20"), x.rev)
    found = handles(C, x, "_nightly")
    C.ck(len(found) == 1 and "5:20:0" in repr(found[0]), f"nightly timers after changing the time: {len(found)}")


async def s_refresh(C):
    """A count: rows of the last 7 days (one a day here, so 1.0 a day) and when it was counted."""
    hw = P + "hw"; await history(C, hw, 500)
    x = await C.fresh(); before = dt_util.utcnow(); await x.async_refresh()
    row = rows(x).get(hw, {})
    C.ck(row.get("rows") == 500 and row.get("day") == 1.0, f"one row a day shows {row.get('day')} a day ({row.get('rows')} rows)")
    C.ck(x.usage_at and dt_util.parse_datetime(x.usage_at) >= before, f"the count time didn't move: {x.usage_at}")


SCENARIOS = [s_first_start, s_saved_fields, s_damaged_files, s_restart_quiet, s_held_at_start, s_start_note, s_late_start,
             s_revision_unregistered, s_catch_up, s_live_rename, s_rename_onto_history, s_swap_chain_offline, s_registry_updates,
             s_note_reaches_queue, s_measures, s_entities, s_nightly, s_schedule, s_refresh]


# --- real bugs: kept out of SCENARIOS so the unbroken code passes. CONTRACT_ONLY=startup.bug_<name> runs one -------------------

async def s_bug_swap_counts(C):
    """BUG: after a swap or chain of names while off, the page shows the other entity's counts under each name until the next count."""
    x, _r0, (s1, s2, c1, c2, c3) = await swap_setup(C, "b")
    seen = rows(x)
    C.ck(seen[s2]["rows"] >= 500 and seen[s1]["rows"] < 500, f"swap: the page shows {s1}: {seen[s1]['rows']} rows, {s2}: {seen[s2]['rows']} (the database: ~200 and ~500)")
    C.ck(seen[c2]["rows"] >= 500, f"chain: the page shows {c2}: {seen[c2]['rows']} rows (the database: ~500, the entity that had {c1})")


async def s_bug_unavailable_queued(C):
    """BUG: a state-only entity that comes online (same attributes) as 'climate' while deletions are queued: nothing tells the queue."""
    qb = P + "qb"; await history(C, qb, 500); attrs = {"device_class": "temperature", "unit_of_measurement": "°C"}
    C.h.states.async_set(qb, "unavailable", attrs)
    x = await C.fresh(); await C.save(C.pol(rest=45, groups=[C.grp("warm", 400, ("kind", "climate"))])); await later(C.h, x)
    go = await C.blocked()
    try:
        await x.async_run(); C.h.states.async_set(qb, "20", attrs); await asyncio.sleep(.05)
    finally:
        go.set()
    await drain(C.h)
    C.ck(await C.rows_older(qb, 100) > 0, "rows of an entity that is now 'climate' (400 days) were deleted by work queued before")


async def s_bug_tie_leftover_first(C):
    """BUG (small): on equal days, a leftover rule for the new name beats the entity's own rule when its group is listed first."""
    t1 = await C.ent("startup_t1"); t1b = P + "t1b"
    x = await C.fresh(); await C.save(C.pol(rest=45, groups=[C.grp("left", 300, ("entity", t1b), floor=10), C.grp("own", 300, ("entity", t1))]))
    C.ren(t1, t1b); await settle(C); mm = members((await C.store())["policy"])
    C.ck(mm["own"] == [ent_rule(t1b)], f"the entity's own rule didn't follow it: own {mm['own']}, left {mm['left']}")


async def s_write_order(C):
    """A write that was still under way when the integration unloads lands before the last one, not after it: otherwise the file
    goes back to older settings and the next start calls it a restored backup (fixed 2026-12-17)."""
    x = await C.fresh(); await C.save(C.pol(on=False, rest=77))
    go, real, first = asyncio.Event(), x.store.async_save, []
    async def slow(data):
        if not first:
            first.append(data["rev"]); await go.wait()
        await real(data)
    x.store.async_save = slow
    x.rev += 1; t = C.h.async_create_task(x._save()); await asyncio.sleep(0)  # a write of this revision is under way
    x.rev += 1; v = C.h.async_create_task(x._save()); await asyncio.sleep(.3)  # a newer write comes in, e.g. a save on the page
    u = C.h.async_create_task(C.unload()); await asyncio.sleep(.3)
    go.set(); await t; await v; await u; await C.h.async_block_till_done()
    got = (await C.store()).get("rev")
    C.ck(got == first[0] + 1, f"the file ended at revision {got}: the older write {first[0]} landed after the newer one")
    await C.setup()


async def s_own_rename(C):
    """The person renames one of our own entities (Settings > Entities): it keeps its state under the new id, the old id is gone,
    and the revision sensor still follows a save. Home Assistant 2026.12 removes and re-adds entities of custom integrations
    that have not opted in to async_entity_id_changed, and that re-add was refused ("does not generate unique IDs")."""
    from homeassistant.helpers import entity as he
    for name, cls in [(n, c) for m in ("sensor", "binary_sensor") for n, c in vars(sys.modules[f"custom_components.{C.D}.{m}"]).items()
                      if isinstance(c, type) and issubclass(c, he.Entity) and c.__module__.startswith("custom_components.")]:
        C.ck(not he._entity_class_requires_readd(cls), f"{name}: Home Assistant would remove and re-add it on a rename (live, the re-add is refused)")
    x = await C.fresh(); h = C.h
    ours = sorted(e.entity_id for e in C.reg.entities.values() if e.platform == C.D)
    C.ck(len(ours) == 3, f"our entities (the problem, the revision, the days until the disk warning): {ours}")
    for e in ours:
        to = e.replace(".", ".renamed_", 1)
        C.reg.async_update_entity(e, new_entity_id=to); await drain(h)
        C.ck(h.states.get(to) is not None and h.states.get(e) is None, f"after renaming {e}: new {h.states.get(to)}, old {h.states.get(e)}")
        if e == C.rev_entity:
            await C.save(C.pol(on=False, rest=61)); await drain(h)
            got = h.states.get(to); C.ck(got is not None and got.state == str(getattr(x, "marker", x.rev)), f"the renamed revision sensor shows {got and got.state}, settings {x.rev}")
        C.reg.async_update_entity(to, new_entity_id=e); await drain(h)
        C.ck(h.states.get(e) is not None and h.states.get(to) is None, f"after renaming {e} back: {h.states.get(e)}, {h.states.get(to)}")


async def s_limit_message(C):
    """Turning it on while the recorder limit is short says what happens until then: the cleanup stays paused while it is guarded,
    otherwise the recorder deletes past its own limit by itself."""
    seen = set()
    for armed, saved in ((False, C.pol(on=False, rest=30)), (True, C.pol(rest=400))):
        x = await start(C, data={"armed": armed, "rev": 1, "ledger": {"!stats": [1]}, "policy": saved}, limit=100, armed=armed, rev=1)
        await x.async_preview(C.pol(rest=200)); msg = ""
        try:
            await x.async_set_policy(C.pol(rest=200), x.rev)
        except Exception as err:  # noqa: BLE001
            msg = str(err)
        guarded = C.mod.GUARD in C.h.data; seen.add(guarded)
        C.ck("purge_keep_days: 36500" in msg and ("stays paused" in msg) == guarded and ("older than 100 days" in msg) != guarded, f"guarded {guarded}: {msg!r}")
    C.ck(seen == {False, True}, f"only saw guarded = {seen}")
    await C.fresh()


SCENARIOS += [s_write_order]
SCENARIOS += [s_bug_swap_counts, s_bug_unavailable_queued, s_bug_tie_leftover_first]  # bugs these found, fixed 2026-12-17
SCENARIOS += [s_own_rename]  # found by the MariaDB torture run, fixed 2026-12-18
SCENARIOS += [s_limit_message]
