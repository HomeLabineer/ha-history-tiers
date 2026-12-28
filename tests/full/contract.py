"""What the integration promises besides "no promised row is lost": refusals, the pause of the recorder's own cleanup, start and
stop, listeners and timers, renames, the held list, space trims and runs. One real Home Assistant, offline, fixed steps, about a
minute. The fuzz finds losses by chance; this checks every rule once, on purpose, so that breaking any of them is noticed.

Prints "contract ok" or one "BROKEN <scenario>: <what>" line per problem. Run through tests/contract.sh.
"""
from harness import *
import functools, glob, importlib, logging, os, types
from homeassistant.config_entries import ConfigEntryState
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.storage import Store

D = "history_tiers"; BAD = []; NOW = time.time(); FAR = 10 ** 15


def ck(ok, what):
    if not ok:
        BAD.append(f"{SCEN[0]}: {what}"); print("BROKEN", BAD[-1], flush=True)  # at once, so a later hang can't hide it
    return ok


SCEN = [""]


def pol(on=True, rest=90, events=90, stats=90, groups=(), time="03:30", percent=99, moved=None, **more):
    """Page settings. The disk warning at 99 % by default, so the disk of the machine the checks run on doesn't warn by itself."""
    return {"enabled": on, "time": time, "default_days": rest, "events_days": events, "stats_days": stats,
            "groups": list(groups), "moved": moved or {}, "space": {"percent": percent, "alert_to": ""}, **more}


def grp(gid, days, *members, floor=None):
    return {"id": gid, "name": gid, "days": days, "members": [{"type": t, "value": v} for t, v in members]}


async def main():
    h = await boot(); mod = sys.modules[f"custom_components.{D}.manager"]; comp = sys.modules[f"custom_components.{D}"]; PE, validate = mod.PolicyError, mod.validate
    reg, devs, areas = er.async_get(h), dr.async_get(h), ar.async_get(h); one, two = areas.async_get_or_create("One").id, areas.async_get_or_create("Two").id
    i = get_instance(h); m = lambda: h.data[D]; rev_entity = reg.async_get_entity_id("sensor", D, f"{D}_revision"); made = {}

    async def ent(name, area=None, domain="sensor", rows=500, dc=None, device=None):
        """An entity with a device in a room and a day of history for each of the last <rows> days."""
        d = device or devs.async_get_or_create(config_entry_id="e1", identifiers={("x", name)}, name=name).id
        if area is not None:
            devs.async_update_device(d, area_id=area)
        reg.async_get_or_create(domain, "mqtt", name, suggested_object_id=name, device_id=d, original_device_class=dc)
        eid = f"{domain}.{name}"; made[eid] = d
        if rows:
            def f(s, now=time.time()):
                mm = StatesMeta(entity_id=eid); s.add(mm); s.flush(); s.add_all([States(metadata_id=mm.metadata_id, state=str(x), last_updated_ts=now - x * 86400 - 43200) for x in range(rows)])
            await job(h, f)
        h.states.async_set(eid, "1")
        return eid

    async def rows_older(eid, days):
        def f(s):
            mid = s.execute(select(StatesMeta.metadata_id).where(StatesMeta.entity_id == eid)).scalar()
            return s.execute(select(func.count()).where(States.metadata_id == mid, States.last_updated_ts < time.time() - days * 86400)).scalar() if mid else 0
        return await job(h, f)

    def issue(key):
        return ir.async_get(h).async_get_issue(D, key) is not None

    async def store():
        return await Store(h, 1, D).async_load() or {}

    def timers(x):
        """Names of the manager's methods that a timer will call."""
        found = set()
        def walk(o, depth):
            if depth > 5 or o is None:
                return
            if getattr(o, "__self__", None) is x and hasattr(o, "__name__"):
                found.add(o.__name__); return
            for a in ("job", "_job", "target", "func", "_callback", "action", "__self__", "args", "_args"):
                v = getattr(o, a, None)
                if isinstance(v, tuple):
                    for z in v: walk(z, depth + 1)
                elif v is not None and v is not o:
                    walk(v, depth + 1)
        tag = f"object at {hex(id(x))}>"
        for t in h.loop._scheduled:
            if not t.cancelled():
                walk(t, 0); found.update(n for n in ("_nightly", "_tick", "_hourly", "_note") if f"Manager.{n} of <custom_components.{D}.manager.Manager {tag}" in repr(t))
        return found

    async def unload():
        if h.config_entries.async_get_entry("e1").state is ConfigEntryState.LOADED:
            await h.config_entries.async_unload("e1")
        async with h.data.setdefault(getattr(mod, "WRITING", f"{D}_writing"), asyncio.Lock()):  # a save still under way lands before a check changes the file
            pass

    async def setup():
        await h.config_entries.async_setup("e1"); await h.async_block_till_done(); await drain(h); await asyncio.sleep(.05); await h.async_block_till_done(); await drain(h)
        return m()

    async def fresh(limit=36500, data=None, armed=False, rev=None):
        """Started from scratch: the recorder as configured, the given settings file, nothing in memory."""
        await unload(); h.data.pop(mod.GUARD, None); i.keep_days, i.auto_purge, i.auto_repack = limit, True, True
        async with h.data.setdefault(getattr(mod, "WRITING", f"{D}_writing"), asyncio.Lock()):  # a write the old manager still had under way
            for key in (D, f"{D}.usage"):
                await Store(h, 1, key).async_remove()
        if data is not None:
            await Store(h, 1, D).async_save(data)
        await no_numbers(h)
        h.states.async_set(rev_entity, str(rev if rev is not None else (data or {}).get("rev", 0))); await drain(h)  # what the database last saw
        h.states.async_remove(rev_entity)  # otherwise the sensor can't take its entity id back
        h.config_entries.async_update_entry(h.config_entries.async_get_entry("e1"), data={"armed": True} if armed else {} if data is None else {"saved": True})
        for (dom, key) in list(ir.async_get(h).issues):
            if dom == D:
                ir.async_delete_issue(h, D, key)
        return await setup()

    async def reload(limit=None):
        await unload()
        if limit is not None:
            i.keep_days = limit
        return await setup()

    def ren(old, new):
        reg.async_update_entity(old, new_entity_id=new); h.states.async_remove(old); h.states.async_set(new, "1")

    async def save(raw):
        x = m(); await x.async_preview(raw); await x.async_set_policy(raw, x.rev)

    async def refused(coro, word):
        try:
            await coro
        except PE as e:
            return ck(word.lower() in str(e).lower(), f"refused, but with {str(e)[:80]!r} instead of {word!r}")
        return ck(False, f"not refused ({word})")

    import threading
    hold = {}  # while set: counting rows waits here until released, so a change can come in between, without guessing at timing
    real_usage = mod.engine.read_usage
    def held_usage(*a):
        if hold:
            hold["in"].set()
            if not hold["out"].wait(8):
                raise RuntimeError("never released")
        return real_usage(*a)
    mod.engine.read_usage = held_usage

    async def counting(coro):
        """Starts coro and returns once it is counting rows; release with hold['out'].set()."""
        hold.update({"in": threading.Event(), "out": threading.Event()}); t = h.async_create_task(coro)
        if not await h.async_add_executor_job(hold["in"].wait, 8):
            raise RuntimeError("never started counting")
        return t

    busy, real_waits = set(), {k: getattr(mod.Manager, k) for k in ("_synced",) if hasattr(mod.Manager, k)}
    async def at_once(_self, *_a): return True

    async def blocked(waits=False):
        """The recorder is busy until go.set(). Counts and runs wait for it, so nothing could be queued behind it any
        more; what happens to deletions that are queued is what most checks are about, so for those the wait is skipped."""
        go = stuck(h)
        if not waits:
            busy.add(go); real_set = go.set
            for k in real_waits: setattr(mod.Manager, k, at_once)
            def done():
                busy.discard(go); real_set()
                if not busy:  # one may hold the recorder behind another
                    for k, f in real_waits.items(): setattr(mod.Manager, k, f)
            go.set = done
        if not await h.async_add_executor_job(go.busy.wait, 8):
            raise RuntimeError("the recorder never got busy")
        return go

    a = await ent("a", one); b = await ent("b"); await drain(h)
    # everything above, for the scenarios in contract_*.py (one file per area, so they can be written side by side)
    C = types.SimpleNamespace(**{k: v for k, v in locals().items()}, ck=ck, SCEN=SCEN, pol=pol, grp=grp, NOW=NOW, FAR=FAR, D=D)

    async def s_refusals():
        x = await fresh()
        x.started = False
        await refused(x.async_set_policy(pol(), x.rev), "still starting"); await refused(x.async_accept_held([]), "still starting")
        x.started = True; r0 = x.rev
        await refused(x.async_set_policy(pol(rest=200), x.rev), "preview")
        ck(not x.policy["enabled"] and x.rev == r0 and not x.armed, "a refused save changed something")
        await x.async_preview(pol(rest=200)); await refused(x.async_set_policy(pol(rest=200), x.rev + 5), "changed somewhere else")
        ck(not x.policy["enabled"] and x.rev == r0, "a stale save changed something")
        await x.async_set_policy(pol(on=False, rest=45, time="04:10", percent=50), x.rev)  # off needs no preview
        ck(x.rev == r0 + 1 and x.policy["default_days"] == 45 and not x.armed, f"an off save didn't take: rev {x.rev}, {x.policy['default_days']}")
        st = await store(); ck(st.get("policy", {}).get("default_days") == 45 and st.get("rev") == x.rev and st.get("policy", {}).get("space", {}).get("percent") == 50, f"not saved: {str(st)[:120]}")
        ck(h.states.get(rev_entity).state == str(getattr(x, "marker", x.rev)), f"revision sensor {h.states.get(rev_entity).state}, settings {x.rev}")
        ck(any("4:10:0" in repr(t) for t in h.loop._scheduled if not t.cancelled() and "_nightly" in repr(t)), "the nightly time didn't move")
        ck(x.space_status.get("level") in ("ok", "soon", "full", "disk"), f"the disk wasn't checked again with the new settings: {x.space_status}")
        x = await fresh(limit=60); await x.async_preview(pol(rest=200)); await refused(x.async_set_policy(pol(rest=200), x.rev), "purge_keep_days: 36500")
        ck(not x.policy["enabled"] and not x.armed, "saved although the recorder limit is too short")

    async def s_arming_and_need():
        x = await fresh(); await save(pol(rest=200))
        ck(x.armed and h.config_entries.async_get_entry("e1").data.get("armed") and (await store()).get("armed"), "turning on doesn't arm")
        ck(x.ledger.promises.get(a) and x.ledger.promises[a].days >= 200, f"no promise after turning on: {x.ledger.promises.get(a)}")
        await x.async_set_policy(pol(on=False, rest=45), x.rev)
        ck(x.ledger.promises[a].days >= 200, "turning off shortened a promise")
        x = await reload(limit=100)
        ck(not i.auto_purge and i.keep_days >= 200, f"turned off, limit 100, recorder not paused: {i.auto_purge} {i.keep_days}")

    async def s_guard():
        g = await ent("g1"); x = await fresh(); await save(pol(rest=365))
        x = await reload(limit=60)
        ck(h.data.get(mod.GUARD) == {"auto_purge": True, "keep_days": 60}, f"guard memory {h.data.get(mod.GUARD)}")
        ck(not i.auto_purge and i.keep_days >= 365, f"recorder not paused: {i.auto_purge} {i.keep_days}"); ck(x.own_limit == 60, f"own limit {x.own_limit}")
        ck(issue("limit_too_short"), "no notice that the limit is too short")
        await nightly(h); ck(await rows_older(g, 200) > 0, "the recorder's own cleanup deleted promised history")
        x = await reload()
        ck(h.data.get(mod.GUARD, {}).get("keep_days") == 60 and x.own_limit == 60 and not i.auto_purge, f"a reload lost the guard memory: {h.data.get(mod.GUARD)}")
        await x.async_set_policy(pol(on=False, rest=45), x.rev); ck(not i.auto_purge and issue("limit_too_short"), "turning off ended the pause, or its notice")
        x = await reload(); ck(not i.auto_purge and x.armed, "turned off and restarted: the pause ended")  # only removing the integration ends it (remove)
        x = await fresh(); await save(pol(rest=365)); x = await reload(limit=60)  # then the person raises the limit and restarts
        await unload(); h.data.pop(mod.GUARD, None); i.keep_days, i.auto_purge = 36500, True; x = await setup()
        ck(i.auto_purge and i.keep_days == 36500 and mod.GUARD not in h.data and not issue("limit_too_short"), "a long enough limit is still paused")

    async def s_broken():
        x = await fresh(armed=True)
        ck(x.broken and "missing or damaged" in x.broken["error"], f"armed without a file: {x.broken}")
        ck(x.held_view() == [] and x.promised_days == 36500 and not x.trimming, "broken but not careful")
        await refused(x.async_accept_held([]), "can't be read"); await refused(x.async_run(), "turned off")
        await x._save(); ck("ledger" not in await store(), "broken with no promises wrote an empty promise list")
        x = await reload(); ck(x.broken, "broken didn't survive a restart")
        x = await fresh(data={"armed": True, "ledger": {"!stats": [1]}, "rev": 1}, rev=1); ck(x.broken and "no saved settings" in x.broken["error"], f"no policy: {x.broken}")
        x = await fresh(data={"armed": True, "ledger": {"!stats": [1]}, "rev": 1, "policy": {"enabled": False, "default_days": "abc"}}, rev=1); ck(x.broken and x.broken["error"], f"damaged policy: {x.broken}")
        good = {"armed": True, "ledger": {"!stats": [1]}, "rev": 3, "policy": pol(on=False)}
        x = await fresh(data=good, rev=9); ck(x.broken and "older" in x.broken["error"] and x.rev == 9, f"restored older settings not noticed: {x.broken} rev {x.rev}")
        # From before trimming was first turned on: it may have been on since, so it is suspect too, and everything stays
        x = await fresh(limit=60, data={**good, "armed": False}, rev=9); ck(x.broken and "older" in x.broken["error"] and x.armed and x.rev == 9 and mod.GUARD in h.data and not i.auto_purge, f"not armed: rev {x.rev}, {x.broken}, armed {x.armed}, guarded {mod.GUARD in h.data}")
        x = await fresh(data={"armed": True, "rev": 1, "policy": pol(on=False)}, rev=1)
        ck(x.broken and "missing or damaged" in x.broken["error"], f"armed settings without promises are trusted: {x.broken}")
        x = await fresh(data={"armed": True, "rev": 1, "policy": pol(on=False), "ledger": {"sensor.ghost": [400]}}, rev=1)
        ck(not x.broken, f"should be fine: {x.broken}")
        x.ledger.promises["sensor.ghost"] = mod.Keep.of(400); x.broken = {"error": "x"}; await x.async_refresh(); ck("sensor.ghost" in x.ledger.promises, "promises forgotten while broken")
        x.broken = None; await x.async_refresh(); ck("sensor.ghost" not in x.ledger.promises, "a name without rows, state or entity is never forgotten")

    async def s_start_fields():
        day = dt_util.now().date().isoformat(); soon = (dt_util.utcnow() + timedelta(hours=10)).isoformat(); at = "2026-12-01T00:00:00+00:00"
        data = {"armed": True, "rev": 5, "policy": pol(on=False), "ledger": {"!stats": [1]}, "last_run": {"at": at, "states": 7, "events": 0, "stats": 0},
                "sizes": [["2026-11-30", 11, 12]], "alerted": "space_soon", "last_repack": at, "clock_wait": soon, "clock": dt_util.utcnow().isoformat(), "agreed": "a field of an older version",
                "ids": {"sensor.zz_old": "abc"}, "kinds": {"sensor.st": "climate"}}  # sizes, last_repack: fields of an older version
        h.states.async_set("sensor.st", "unavailable")
        x = await fresh(data=data, rev=5)
        ck(x.last_run == data["last_run"], "last run lost")
        ck(x.clock_wait == soon and not i.auto_purge and i.keep_days == 36500 and issue("clock_jumped"), f"clock wait lost: {x.clock_wait} {i.auto_purge}")
        ck(x.ids.get("sensor.zz_old") == "abc" and not x.broken, f"ids lost, or an old field broke the file: {x.broken}")
        ck(x.entities()["sensor.st"].kind == "climate", f"category of an offline entity lost: {x.entities()['sensor.st'].kind}")
        x = await fresh(data={**data, "clock_wait": None, "clock": (dt_util.utcnow() - timedelta(days=5)).isoformat()}, rev=5)
        ck(x.clock_wait and not i.auto_purge, f"a clock jump while off isn't noticed at start: {x.clock_wait}")
        for limit, days, events in ((10, 36500, 36500), (730, 36500, 36500), (36500, 36500, 36500)):
            x = await fresh(limit=limit)
            ck(x.policy["default_days"] == days and x.policy["events_days"] == events == x.policy["stats_days"], f"first settings with limit {limit}: {x.policy['default_days']} {x.policy['events_days']}")

    async def s_listeners_timers():
        await unload(); keys = ("entity_registry_updated", "device_registry_updated", "area_registry_updated", "call_service", "homeassistant_stop")
        before = {k: h.bus.async_listeners().get(k, 0) for k in keys}
        x = await setup(); now = {k: h.bus.async_listeners().get(k, 0) for k in keys}
        ck(all(now[k] == before[k] + 1 for k in keys), f"listeners {before} -> {now}")
        t = timers(x); ck({"_tick", "_hourly", "_nightly"} <= t, f"timers {t}")
        for _ in range(200):  # the start runs in the background: wait for it, not a fixed moment (it failed now and then at 0.05 s)
            if x.started and x.size is not None:
                break
            await asyncio.sleep(.05); await h.async_block_till_done()
        ck(x.started and x.ids.get(a) == reg.async_get(a).id and x.size is not None, "the start after Home Assistant started didn't finish")
        x._note_soon = x._note_soon or __import__("homeassistant.helpers.event", fromlist=["x"]).async_call_later(h, 5, x._note)
        await unload()
        ck({k: h.bus.async_listeners().get(k, 0) for k in keys} == before, "listeners stay after unload"); ck(not timers(x), f"timers stay after unload: {timers(x)}")
        ck(x.stopped and not x._permit.valid, "stop didn't stop")
        x2 = await setup(); x.rev = 99999; await x._save(); ck((await store()).get("rev") != 99999, "a stopped manager still writes the file")
        mark = {"usage": {"m": 1}, "at": "mark"}; await x2.usage_store.async_save(mark); await x.async_refresh(); ck((await Store(h, 1, f"{D}.usage").async_load()) == mark, "a stopped manager still writes the counts")
        x.started = True; x.armed = True; i.auto_purge, i.keep_days = True, 60; await x.async_check_limit(); ck(i.auto_purge, "a stopped manager still pauses the recorder")

    async def s_renames_and_rooms():
        c = await ent("c"); d = await ent("d")
        x = await fresh(); await save(pol(rest=45, groups=[grp("own", 400, ("entity", c)), grp("room", 400, ("area", two))])); x = m()
        go = await blocked(); await x.async_run(); p = x._permit; r0 = x.rev
        ren(c, "sensor.c2"); await asyncio.sleep(0); await h.async_block_till_done()
        ck(not p.valid and x._permit is not p and x.rev == r0 + 1, "a rename didn't stop what was queued")
        ck(any(mm == {"type": "entity", "value": "sensor.c2"} for g in (await store())["policy"]["groups"] for mm in g["members"]), "the rule didn't follow the rename in the file")
        go.set(); await drain(h)
        go = await blocked(); await x.async_run(); p = x._permit
        devs.async_update_device(made[d], area_id=two); await asyncio.sleep(0); await asyncio.sleep(0)
        ck(p.valid and (p.days.get(d) or 0) >= 400, f"moving a device to a longer room didn't reach what was queued: {p.days.get(d)}")
        ck("_note" in timers(x), "nothing written down after a move")
        go.set(); await drain(h); ck(await rows_older(d, 100) > 0, "rows of a device moved into a longer room were deleted")
        ren("sensor.c2", c); await drain(h)

    async def s_held():
        e1 = await ent("h1", two); e2 = await ent("h2", two)
        x = await fresh(); await save(pol(rest=45, groups=[grp("room", 400, ("area", two))]))
        for e in (e1, e2):
            devs.async_update_device(made[e], area_id=one)
        await asyncio.sleep(0); await x.async_check_limit()
        view = {v["id"]: v for v in x.held_view()}; ck({e1, e2} <= view.keys() and issue("held"), f"held list {list(view)}")
        await refused(x.async_accept_held([{**view[e1], "promised": [1, 1]}]), "changed"); await refused(x.async_accept_held([{"id": "sensor.zz", "promised": None, "now": None}]), "changed")
        ck({e1, e2} <= {v["id"] for v in x.held_view()}, "a refused accept took something")
        r0 = x.rev; await x.async_accept_held([{k: view[e1][k] for k in ("id", "promised", "now")}])
        left = {v["id"] for v in x.held_view()}; ck(e1 not in left and e2 in left and x.rev == r0 + 1, f"accept took the wrong ones: {left}")
        ck(x.ledger.promises[e1].days < 400 and (await store())["ledger"], "accept not written down")
        x.broken = {"error": "x"}; ck(x.held_view() == [], "held list shown while broken"); x.broken = None
        for e in (e1, e2):
            devs.async_update_device(made[e], area_id=two)

    async def s_refresh_guard():
        x = await fresh(); await save(pol(rest=45))
        x.ledger.promises["sensor.ghost"] = x.ledger.promises[a].__class__(5000); ck(x.promised_days == 5000, f"a promise isn't counted: {x.promised_days}")
        await x.async_refresh(); ck("sensor.ghost" not in x.ledger.promises and x.promised_days < 5000, f"after counting, a forgotten name still counts: {x.promised_days}")
        u = await Store(h, 1, f"{D}.usage").async_load(); ck(u and a in u["usage"] and u["at"] == x.usage_at, "counts not saved")

    async def s_clock_and_run():
        r1 = await ent("r1"); o1 = await ent("o1"); x = await fresh(); await save(pol(rest=300)); e = await ent("late", rows=0); x._clock = (dt_util.utcnow() - timedelta(days=4)).isoformat()
        await refused(x.async_run(), "clock"); ck(not i.auto_purge and i.keep_days == 36500 and issue("clock_jumped"), "a clock jump before a run doesn't pause the recorder")
        x.clock_wait = (dt_util.utcnow() - timedelta(minutes=1)).isoformat(); await x._tick()
        ck(i.auto_purge and not issue("clock_jumped"), "the clock pause never ends")
        before = await rows_older(r1, 300); out = await x.async_run(); await drain(h)
        gone = before - await rows_older(r1, 300); ck(out == x.last_run and gone > 0 and out["states"] >= gone, f"run said {out}, {gone} went")
        ck((await store()).get("last_run") == out and e in x.ids and e in (await store())["ids"], "run not written down, or new entities not noted")
        t = await counting(x.async_run())
        ren(o1, "sensor.o1b"); hold["out"].set()
        try:
            await t; ck(False, "a change while counting didn't stop the run")
        except PE as err:
            ck("changed while counting" in str(err), f"refused with {err}")
        hold.clear(); await drain(h)

    async def s_space():
        """Alerts only: a disk past the share that was set is warned about, and nothing is deleted for it."""
        sp = await ent("sp1", one); x = await fresh(); await save(pol(rest=3650, groups=[grp("sp", 400, ("area", one))], percent=80)); real = mod.engine.read_size, mod.engine.read_disk
        mod.engine.read_size, mod.engine.read_disk = (lambda *_a: mod.space.Size(int(1e9), 0, 10 ** 11, 15 * 10 ** 9)), (lambda *_a: (10 ** 11, 15 * 10 ** 9))  # 85 % full
        try:
            before = await rows_older(sp, 0); await x.async_check_space(); await drain(h)
            ck(x.space_status["level"] == "full" and issue("space_full"), f"past the share that was set, and no warning: {x.space_status}")
            ck(await rows_older(sp, 0) == before, "history was deleted for space")
        finally:
            mod.engine.read_size, mod.engine.read_disk = real; await drain(h)

    async def s_purges():
        x = await fresh(); await h.services.async_call("recorder", "purge", {"keep_days": 5}, blocking=True); await h.async_block_till_done()
        ck(not issue("purged_by_other"), "notice although nothing was promised")
        await save(pol(rest=45))
        await h.services.async_call("recorder", "purge", {"keep_days": 400}, blocking=True); await h.async_block_till_done(); ck(not issue("purged_by_other"), "notice for a harmless purge")
        await h.services.async_call("recorder", "purge", {"keep_days": 5}, blocking=True); await h.async_block_till_done(); ck(issue("purged_by_other"), "no notice for a purge past the promises")
        open(f"{CFG}/configuration.yaml", "a").write("automation:\n  - alias: cleaner\n    triggers: [{trigger: event, event_type: never}]\n    actions: [{action: recorder.purge, data: {keep_days: 1}}]\n")
        await h.services.async_call("automation", "reload", {}, blocking=True); await h.async_block_till_done()
        await x.async_check_limit(); ck(issue("purge_callers") and x.purge_callers() == ["cleaner"], f"purging automation not shown: {x.purge_callers()}")

    async def s_entities():
        lk = await ent("lk", domain="lock", rows=0); dev = made[lk]; xx = await ent("lk_x", rows=0, device=dev); tc = await ent("tc", rows=0, dc="temperature")
        x = await fresh(); found = x.entities()
        ck(found[xx].kind == "doors", f"device rule: {found[xx].kind}"); ck(found[tc].kind == "climate", f"original device class: {found[tc].kind}")
        f2 = x.entities(validate(pol(on=False, moved={xx: "noise", "sensor.nowhere": "noise"})))
        ck(f2[xx].kind == "noise" and "sensor.nowhere" not in f2, "moves")

    async def s_restore_twice():
        """A restored older settings file must stay suspect after the next restart too."""
        rs = await ent("rs"); x = await fresh(); await save(pol(rest=45, groups=[grp("keep", 400, ("entity", rs))])); await drain(h)
        ck(x.ledger.promises[rs].days >= 400, "setup")
        await unload(); await Store(h, 1, D).async_save({"armed": True, "rev": 0, "policy": pol(rest=45), "ledger": {rs: [45]}})
        x = await setup(); ck(x.broken and "older" in x.broken["error"], f"first start after the restore: {x.broken}")
        x = await reload(); ck(x.broken, "second start after the restore: the old settings are trusted again")
        try:
            await x.async_run()
        except PE:
            pass
        await drain(h); await nightly(h); ck(await rows_older(rs, 100) > 0, "restored older settings deleted history promised for 400 days")

    async def s_preview_reuse():
        """A preview from before other changes must not allow a save."""
        x = await fresh(); await x.async_preview(pol(rest=45)); await save(pol(rest=400))
        await refused(x.async_set_policy(pol(rest=45), x.rev), "preview")

    async def s_state_only_queued():
        """A state-only entity that becomes a longer category while deletions are queued."""
        so = "sensor.so1"
        def f(s, now=time.time()):
            mm = StatesMeta(entity_id=so); s.add(mm); s.flush(); s.add_all([States(metadata_id=mm.metadata_id, state=str(x), last_updated_ts=now - x * 86400 - 43200) for x in range(500)])
        await job(h, f); h.states.async_set(so, "1")
        x = await fresh(); await save(pol(rest=45, groups=[grp("warm", 400, ("kind", "climate"))]))
        go = await blocked()
        try:
            await x.async_run(); h.states.async_set(so, "20", {"device_class": "temperature", "unit_of_measurement": "°C"}); await asyncio.sleep(.05)
        finally:
            go.set()
        await drain(h); ck(await rows_older(so, 100) > 0, "rows of a state-only entity that became 'climate' (400 days) were deleted by work queued before")

    async def s_more():
        """Rules that no other scenario covers."""
        mv = await ent("mv1"); x = await fresh(); await save(pol(rest=45, groups=[grp("room", 400, ("area", two))]))
        devs.async_update_device(made[mv], area_id=two); await asyncio.sleep(6); await drain(h)
        ck((await store())["ledger"].get(mv, [0])[0] >= 400, "a move isn't written down by itself within a few seconds")
        devs.async_update_device(made[mv], area_id=None)
        ho = "sensor.hist1"
        def f(s, now=time.time()):
            mm = StatesMeta(entity_id=ho); s.add(mm); s.flush(); s.add_all([States(metadata_id=mm.metadata_id, state=str(d), last_updated_ts=now - d * 86400 - 43200) for d in range(500)])
        await job(h, f)
        x = await fresh(); raw = pol(rest=200); await x.async_preview(raw); x.usage = {}; await x.async_set_policy(raw, x.rev)
        ck(x.ledger.promises.get(ho) and x.ledger.promises[ho].days >= 200, f"a name that only has history isn't promised when nothing was counted yet: {x.ledger.promises.get(ho)}")
        await x.async_set_policy(pol(on=False, rest=400), x.rev); ck(x.ledger.promises[ho].days >= 400, "switching off with a longer time didn't lengthen")
        await refused(x.async_set_policy(pol(rest=45), x.rev), "preview")
        x = await fresh(armed=True); ck(x.broken, "setup"); await save(pol(rest=200)); ck(not x.broken and not (await store()).get("suspect"), "a valid save didn't end broken")
        x = await reload(); ck(not x.broken, "broken came back after a valid save")
        # what was accepted stays accepted
        three = areas.async_get_or_create("Three").id; hp = await ent("hp1", three); x = await fresh(); await save(pol(rest=45, groups=[grp("room", 4000, ("area", three))]))
        devs.async_update_device(made[hp], area_id=None); await asyncio.sleep(0); await save(pol(rest=45)); x = await reload()
        shown = x.held_view(); ck([v["id"] for v in shown] == [hp], f"setup: held {shown}")
        await x.async_accept_held([{k: v[k] for k in ("id", "promised", "now")} for v in shown]); ck(not x.held_view() and x.promised_days < 4000, f"accepting didn't take: {x.promised_days}")
        x = await reload(); ck(not x.held_view(), "the accepted list came back after a restart")
        # waiting for the trim lock while trimming is turned off
        x = await fresh(); await save(pol(rest=300)); await x._trim_lock.acquire(); t = h.async_create_task(x.async_run()); await asyncio.sleep(0)
        await x.async_set_policy(pol(on=False, rest=300), x.rev); x._trim_lock.release()
        try:
            await t; ck(False, "a run went ahead after trimming was turned off while it waited")
        except PE as err:
            ck("turned off" in str(err), f"refused with {err}")
        # history that turned up after the last count is trimmed too
        x = await fresh(); await save(pol(rest=100)); await x.async_refresh(); nw = await ent("new1")
        await x.async_run(); await drain(h); ck(await rows_older(nw, 110) == 0, "a run used old counts and missed new history")

    async def s_pending_renames():
        """Seed 7148, 2026-12-17: while the recorder still has work queued, counts may miss renamed history."""
        x = await fresh(); await save(pol(rest=45)); x.ledger.promises["sensor.ghost2"] = mod.Keep.of(400)
        ck("sensor.ghost2" in x.entities(), "a promised name without counted rows has no settings")
        pr = await ent("pr1"); go = await blocked(waits=True)
        try:
            ren(pr, "sensor.pr2"); await asyncio.sleep(0); await h.async_block_till_done(); ck(i.backlog > 0, "setup: the rename isn't queued")
            await x.async_refresh(); ck("sensor.pr2" in x.usage and pr not in x.usage, "counted before the recorder had done the queued rename")
        finally:
            go.set()
        await drain(h); await x.async_refresh(); ck("sensor.ghost2" not in x.ledger.promises, "a name without history is never forgotten")

    async def s_websocket():
        from homeassistant.components.websocket_api.connection import ActiveConnection
        admin = await h.auth.async_create_user("adm", group_ids=["system-admin"]); user = await h.auth.async_create_user("usr", group_ids=["system-users"]); out = []
        def conn(u): return ActiveConnection(logging.getLogger("ws"), h, out.append, u, None, "127.0.0.1")
        async def ask(u, n, **kw):
            out.clear(); conn(u).async_handle({"id": 1, "type": f"{D}/{n}", **kw}); await h.async_block_till_done(); await drain(h)
            for _ in range(200):
                if out:
                    break
                await asyncio.sleep(.01)
            m_ = out[-1] if out else {}
            return __import__("json").loads(m_) if isinstance(m_, (bytes, str)) else m_
        x = await fresh(); raw = pol(on=False, rest=77)
        r = await ask(user, "save", policy=raw, rev=x.rev); ck(not r.get("success") and r.get("error", {}).get("code") == "unauthorized", f"a non-admin could save: {r}")
        r = await ask(user, "run", rev=m().rev); ck(not r.get("success"), "a non-admin could run")
        r = await ask(admin, "save", policy=raw, rev=x.rev); ck(r.get("success") and x.policy["default_days"] == 77, f"an admin couldn't save: {str(r)[:200]}")
        r = await ask(admin, "preview", policy=pol(rest=150)); ck(r.get("success") and r.get("result", {}).get("digest"), f"preview: {str(r)[:200]}")
        q = await ask(admin, "save", policy=pol(rest=150), rev=x.rev); ck(not q.get("success") and not x.policy["enabled"], f"turned on without saying which question: {str(q)[:200]}")
        r = await ask(admin, "save", policy=pol(rest=150), rev=x.rev, preview=r.get("result", {}).get("digest", "")); ck(r.get("success") and x.policy["enabled"], f"save after preview: {str(r)[:200]}")
        for gone in ("confirm", "stand_down", "check", "repack"):  # no YAML and no hand-back any more, no typed rules and no Repack now
            r = await ask(admin, gone); ck(not r.get("success") and r.get("error", {}).get("code") == "unknown_command", f"the command {gone} is still there: {str(r)[:160]}")

    async def s_remove():
        x = await fresh(); await save(pol(rest=365)); x = await reload(limit=60); ck(not i.auto_purge, "not paused")
        await h.config_entries.async_remove("e1"); await h.async_block_till_done()
        ck(i.auto_purge and i.keep_days == 60 and mod.GUARD not in h.data and not await Store(h, 1, D).async_load(), f"removal didn't clean up: {i.auto_purge} {i.keep_days}")

    core = [(s.__name__[2:], s) for s in (s_refusals, s_arming_and_need, s_guard, s_broken, s_start_fields, s_listeners_timers, s_renames_and_rooms, s_held, s_refresh_guard, s_clock_and_run, s_space, s_purges, s_entities, s_restore_twice, s_preview_reuse, s_state_only_queued, s_more, s_pending_renames, s_websocket)]
    only = [w for w in os.environ.get("CONTRACT_ONLY", "").split(",") if w]  # e.g. "space_flow", "rules.status", or "core" for the ones in this file: just those
    extra = []
    for path in sorted(glob.glob(os.path.join(os.path.dirname(os.path.abspath(__file__)), "contract_*.py"))):
        area = os.path.basename(path)[9:-3]
        if only and not any(w.split(".")[0] == area for w in only):
            continue  # another area's file isn't even loaded, so a half-written one can't get in the way
        extra += [(f"{area}.{s.__name__[2:]}", functools.partial(s, C)) for s in importlib.import_module(os.path.basename(path)[:-3]).SCENARIOS]
    todo = [*core, *extra, ("remove", s_remove)]  # removing the entry ends everything, so last
    for name, s in [t for t in todo if not only or any(t[0] == w or t[0].startswith(w + ".") or (w == "core" and "." not in t[0]) for w in only)]:
        SCEN[0] = name
        try:
            await s()
        except Exception as err:  # noqa: BLE001
            BAD.append(f"{SCEN[0]}: crashed: {type(err).__name__}: {str(err)[:200]}"); print("BROKEN", BAD[-1], flush=True); traceback.print_exc()
    print("contract ok" if not BAD else f"contract: {len(BAD)} broken"); return 1 if BAD else 0


from datetime import timedelta
go(main)
