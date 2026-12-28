"""Problems found and fixed before the first release, part 5. Each check fails on the code from before its fix."""
from harness import *  # noqa: F403
import asyncio, json, sys, threading
from datetime import timedelta
from sqlalchemy import func, select
from homeassistant.components.recorder.db_schema import States, StatesMeta
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util


async def settle(C):
    """What was started in the background is finished."""
    for _ in range(3):
        if not (ts := [t for t in C.h._background_tasks if not t.done() and "history_tiers" in getattr(t, "get_name", str)()]): break
        await asyncio.wait(ts, timeout=10)
    await C.h.async_block_till_done()


async def s_saved_is_saved(C):
    """O1-2: the settings are saved, then measuring the disk fails: no error, or the page says nothing was saved."""
    x = await C.fresh(); raw = C.pol(rest=200); q = (await x.async_preview(raw))["digest"]; real, looks = C.mod.engine.read_size, []
    def broken(*a):
        looks.append(1)
        if len(looks) > 1: raise RuntimeError("the database went away")  # the first look is the one before saving
        return real(*a)
    C.mod.engine.read_size = broken
    try:
        try: await x.async_set_policy(raw, x.rev, q)
        except RuntimeError as err: C.ck(False, f"saved ({x.policy['default_days']} days), but the page hears: {err}")
    finally:
        C.mod.engine.read_size = real
    C.ck(x.policy["default_days"] == 200 and ((await C.store()).get("policy") or {}).get("default_days") == 200, "not saved"); await C.fresh()


async def s_coming_and_going(C):
    """O1-3: entities without any history that appear between the question and the answer don't make the answer come too late."""
    x = await C.fresh(); raw = C.pol(rest=200); q = (await x.async_preview(raw))["digest"]
    C.h.states.async_set("geo_location.lightning_1", "12"); await asyncio.sleep(0)
    try: await x.async_set_policy(raw, x.rev, q)
    except C.PE as err: C.ck(False, f"refused because of an entity without history: {err}")
    C.h.states.async_remove("geo_location.lightning_1"); await C.fresh()


async def s_rename_lengthens(C):
    """C4-1: an entity renamed into a longer rule is promised that at once, like every other move."""
    e = await C.ent("loop_ren"); x = await C.fresh(); await C.save(C.pol(rest=30, groups=[C.grp("keep", 400, ("entity", "sensor.loopkeep_1"))])); await later(C.h, x)
    C.ren(e, "sensor.loopkeep_1"); await asyncio.sleep(0); await C.h.async_block_till_done()
    C.ck(((await C.store())["ledger"].get("sensor.loopkeep_1") or [0])[0] == 400, f"renamed onto a 400-day rule, promised {(await C.store())['ledger'].get('sensor.loopkeep_1')}")
    await drain(C.h); await C.fresh()


async def s_renamed_while_away(C):
    """C4-2: renamed and then removed while this wasn't loaded: the history is still in the database, under a name nobody promised anything."""
    e, new = await C.ent("loop_away"), "sensor.loop_away2"; x = await C.fresh(); await C.save(C.pol(rest=30, groups=[C.grp("keep", None, ("entity", e))])); await later(C.h, x)
    await x.async_refresh(); await C.unload(); C.ren(e, new); await C.h.async_block_till_done(); await drain(C.h); C.reg.async_remove(new); C.h.states.async_remove(new); await C.h.async_block_till_done(); await drain(C.h)
    n = await C.rows_older(new, 30); C.ck(n > 400, f"setup: {n} old rows under the new name")
    x = await C.setup(); await x.async_run(); await drain(C.h); left = await C.rows_older(new, 30); C.ck(left == n, f"kept for ever, then renamed and removed while this was off: {left} of {n} rows are left")
    await C.fresh()


async def s_one_snapshot(C):
    """C4-3: a save that waited for an earlier one writes promises and settings of the same moment."""
    x = await C.fresh(); await C.save(C.pol(rest=30)); await later(C.h, x); wrote, real = [], x.store.async_save
    async def record(data): wrote.append(json.loads(json.dumps(data))); await real(data)
    x.store.async_save = record
    async with x._writing:
        first = C.h.async_create_task(x._save()); await asyncio.sleep(0); x.rev += 1; x.ledger.promises["sensor.loop_snap"] = C.mod.Keep.of(400); second = C.h.async_create_task(x._save()); await asyncio.sleep(0)
    await first; await second; del x.store.async_save
    for i, d in enumerate(wrote): C.ck(d["rev"] < x.rev or "sensor.loop_snap" in d["ledger"], f"write {i + 1} of {len(wrote)} has the new revision with the old promises")
    await C.fresh()


async def s_held_cost_waits(C):
    """C4-4: the price of accepting a shorter time, while the recorder hasn't carried out a rename: not 'nothing goes'."""
    room = C.areas.async_get_or_create("Loop held room").id
    e, new = await C.ent("loop_held", room), "sensor.loop_held2"; x = await C.fresh(); await C.save(C.pol(rest=30, groups=[C.grp("keep", 400, ("area", room))])); await later(C.h, x); await x.async_refresh()
    was, C.mod.SYNC_WAIT = C.mod.SYNC_WAIT, .5; go = await C.blocked(waits=True)
    try:  # renamed and moved out of the room at once: the new name is held, and its history is still under the old one
        C.ren(e, new); C.devs.async_update_device(C.made[e], area_id=None); await asyncio.sleep(0); await C.h.async_block_till_done(); C.ck(new in x.held(), "setup: not held")
        for what in (x.async_held_cost([new]), x.async_accept_held([{"id": h["id"], "promised": h["promised"], "now": h["now"]} for h in x.held_view()])):
            try: got = await what; C.ck(False, f"answered while the rename was still waiting: {got}")
            except C.PE as err: C.ck("busy" in str(err), f"refused, but: {err}")
    finally:
        go.set(); C.mod.SYNC_WAIT = was
    await drain(C.h); C.ck(await x.async_held_cost([new]) > 400, "the history isn't in the price after the recorder was done"); await C.fresh()


async def s_held_grows(C):
    """C4-6: what is kept longer than the settings say goes on growing, so it counts in the forecast."""
    e = await C.ent("loop_grow", C.one); x = await C.fresh(); await C.save(C.pol(rest=30, groups=[C.grp("keep", None, ("area", C.one))])); await later(C.h, x)
    C.devs.async_update_device(C.made[e], area_id=None); await asyncio.sleep(0); await later(C.h, x); await x.async_refresh()
    x.usage, x.shared = {e: x.usage[e]}, {}; C.ck(x.growth(x.policy) > 0, "held for ever, but the forecast says it doesn't grow")
    C.ck(x.growth(x.policy, C.mod.Ledger()) == 0, "kept 30 days and already there, but the forecast says it grows"); await C.fresh()


async def s_categories(C):
    """Marked as diagnostic, then device class, then unit, then type; names only decide when nothing else does."""
    kind = sys.modules["custom_components.history_tiers.kinds"].classify
    for args, want in ((("sensor.inverter_battery_power", "power", None, "W"), "energy"), (("sensor.x_battery_power", None, None, "W"), "energy"), (("sensor.phone_battery_power", "power", "diagnostic", "W"), "noise"),
                       (("sensor.nas_cpu", "temperature", None, "°C"), "climate"), (("sensor.nas_cpu", None, None, "%"), "noise"), (("binary_sensor.door_signal", "door", None), "doors"), (("switch.repeater_signal", None, None), "lights"),
                       (("sensor.x_last_seen", None, None), "noise"), (("sensor.x_thing", None, None), "other")):
        C.ck(kind(*args) == want, f"{args}: {kind(*args)}, should be {want}")


async def s_promise_and_id(C):
    """C5-1: counted as A with 30 days, renamed into a longer rule, then, while this is off, renamed again and removed: the promise goes along."""
    a, b, c = await C.ent("loop_pid"), "sensor.loopfor_pid", "sensor.loop_pid3"; x = await C.fresh(); await C.save(C.pol(rest=30, groups=[C.grp("keep", None, ("entity", b))])); await later(C.h, x)
    C.ren(a, b); await asyncio.sleep(0); await C.h.async_block_till_done(); await drain(C.h); await C.unload()
    C.ren(b, c); await C.h.async_block_till_done(); await drain(C.h); C.reg.async_remove(c); C.h.states.async_remove(c); await C.h.async_block_till_done(); await drain(C.h)
    n = await C.rows_older(c, 30); x = await C.setup(); await x.async_run(); await drain(C.h); left = await C.rows_older(c, 30)
    C.ck(n > 300 and left == n, f"promised for ever before it was renamed away: {left} of {n} rows left"); await C.fresh()


async def s_held_question(C):
    """C5-2: the price was asked for a name, then another entity took that name over with the same times: the answer doesn't count."""
    a, b = await C.ent("loop_hq", C.one), await C.ent("loop_hq2", C.one); x = await C.fresh(); await C.save(C.pol(rest=30, groups=[C.grp("room", None, ("area", C.one))])); await later(C.h, x); await x.async_refresh()
    for e in (a, b): C.devs.async_update_device(C.made[e], area_id=None)
    await asyncio.sleep(0); await later(C.h, x); shown = [{k: h[k] for k in ("id", "promised", "now")} for h in x.held_view() if h["id"] == a]; q = await x.async_held_question([a]); C.ck(q["rows"] > 400, f"setup: {q}")
    C.ren(a, "sensor.loop_hq_old"); C.ren(b, a); await asyncio.sleep(0); await C.h.async_block_till_done(); await drain(C.h)
    await C.refused(x.async_accept_held(shown, q["answer"], page=True), "changed"); await C.refused(x.async_accept_held(shown, page=True), "changed")
    q = await x.async_held_question([a]); await x.async_accept_held(shown, q["answer"], page=True); C.ck(a not in x.held(), "the answer to the last question doesn't count"); await C.fresh()


async def s_really_kept(C):
    """C5-7: the page gets how long something is really kept, promises included."""
    e = await C.ent("loop_rk", C.one); x = await C.fresh(); await C.save(C.pol(rest=30, groups=[C.grp("keep", None, ("area", C.one))])); await later(C.h, x)
    C.devs.async_update_device(C.made[e], area_id=None); await asyncio.sleep(0); await later(C.h, x); r = x.resolve_all(x.policy)[e]
    C.ck(r[1] == 30 and r[3:] == [None], f"30 days by the rules, held for ever: {r}"); await C.fresh()


async def s_handoff(C):
    """C6-1: while this is off, a protected entity gives its name away and its new name is occupied: its history stays behind under a name in between."""
    a, b, c, tmp = await C.ent("loop_ho_a"), await C.ent("loop_ho_b"), await C.ent("loop_ho_c"), "sensor.loop_ho_tmp"
    C.reg.async_remove(c); C.h.states.async_remove(c); await drain(C.h)
    x = await C.fresh(); await C.save(C.pol(rest=30, groups=[C.grp("keep", None, ("entity", b))])); await later(C.h, x); await x.async_refresh(); await C.unload()
    for old, new in ((b, tmp), (tmp, c), (a, b)): C.ren(old, new); await C.h.async_block_till_done(); await drain(C.h)
    n = await C.rows_older(tmp, 30); C.ck(n > 400, f"setup: {n} old rows under the name in between")
    x = await C.setup(); await x.async_run(); await drain(C.h); left = await C.rows_older(tmp, 30); C.ck(left == n, f"kept for ever, left behind under another name: {left} of {n} rows left"); await C.fresh()


async def s_held_gone(C):
    """C6-2: the entity was renamed and removed while this was off; its old name is still held, without history. Accepting that decides nothing about the history."""
    a, b = await C.ent("loop_hg", C.one), "sensor.loop_hg2"; x = await C.fresh(); await C.save(C.pol(rest=30, groups=[C.grp("room", None, ("area", C.one))])); await later(C.h, x); await x.async_refresh(); await C.unload()
    C.ren(a, b); await C.h.async_block_till_done(); await drain(C.h); C.reg.async_remove(b); C.h.states.async_remove(b); await C.h.async_block_till_done(); await drain(C.h); n = await C.rows_older(b, 30)
    x = await C.setup(); held = [h for h in x.held_view() if h["id"] == a]
    if held:
        q = await x.async_held_question([a])
        try: await x.async_accept_held([{k: held[0][k] for k in ("id", "promised", "now")}], q["answer"], page=True)
        except C.PE: pass
    await x.async_run(); await drain(C.h); left = await C.rows_older(b, 30); C.ck(n > 400 and left == n, f"0 rows was the price, {n - left} of {n} went"); await C.fresh()


async def s_waiting_grows(C):
    """C6-8: trimming is on but waits, so nothing is lost: everything grows, and the forecast says so."""
    e = await C.ent("loop_wg"); x = await C.fresh(); await C.save(C.pol(rest=30)); await later(C.h, x); await x.async_refresh(); x.usage, x.shared = {e: x.usage[e]}, {}; C.ck(x.growth(x.policy) == 0, "setup: 30 days of 500 should stay the same size")
    x.unrecorded = True; C.ck(x.waits() and x.growth(x.policy) > 0, "trimming waits, but the forecast counts on it"); x.unrecorded = False; await C.fresh()


async def s_urgent(C):
    """C6-7: the warning that was set, then the disk almost full: a notice and a message for each step up, also after an earlier one."""
    S = C.mod.space.Size; sent = []; C.h.services.async_register("notify", "loop", lambda call: sent.append(call.data["message"])); pol = C.pol(rest=90); pol["space"] = {**pol["space"], "alert_to": "notify.loop"}
    x = await C.fresh(); await C.save(pol); x.size = S(10**9, 0, 10**11, 10**9)
    for level, want in (("full", "space_full"), ("disk", "space_disk")):
        sent.clear(); x.space_status = {"level": level, "days": 0}; await x._alert(); await C.h.async_block_till_done(); C.ck(C.issue(want) and sent, f"{level}: no {want}, or no message: {sent}")
    C.h.services.async_remove("notify", "loop"); await C.fresh()


async def s_number_on_its_way(C):
    """Found by the fuzz (seed 10112): right after a start the number can still be in the recorder's queue. A run waits for it, and isn't refused."""
    x = await C.fresh(); await C.save(C.pol(rest=200)); await later(C.h, x); await drain(C.h); real, x.unrecorded = x._revision_in_database, True; looks = []
    async def once_late(): looks.append(1); return (await real() or 0) - (len(looks) == 1)
    x._revision_in_database = once_late; was = type(x)._synced; synced = []
    async def counted(me, *k): synced.append(1); return await was(me, *k)
    type(x)._synced = counted
    try: await x._check_recorded(); C.ck(not x.unrecorded and synced, f"called unrecorded although it was only on its way (waited for the recorder: {bool(synced)})")
    finally: type(x)._synced = was; del x._revision_in_database
    await C.fresh()


async def s_old_name(C):
    """O4-3: after an ordinary rename the old name isn't listed as something to decide about: its history went along."""
    a, b = await C.ent("loop_on", C.one), "sensor.loop_on2"; x = await C.fresh(); await C.save(C.pol(rest=30, groups=[C.grp("room", None, ("area", C.one))])); await later(C.h, x); await x.async_refresh()
    C.ren(a, b); await asyncio.sleep(0); await C.h.async_block_till_done(); C.ck(a not in x.held() and a in x.ledger.promises, f"listed: {list(x.held())[:5]}, still promised: {a in x.ledger.promises}"); await drain(C.h); await C.fresh()


async def s_deletes_that_history(C):
    """C7-1: after the count, the recorder carries out renames nobody here knew of, and then comes to the deletion: the name is the same, the
    history is another. Deleting goes by the history that was counted."""
    from homeassistant.components.recorder.tasks import UpdateStatesMetadataTask
    a, b = await C.ent("loop_th_a"), await C.ent("loop_th_b"); x = await C.fresh(); await C.save(C.pol(rest=30, groups=[C.grp("keep", None, ("entity", a))])); await later(C.h, x); n = await C.rows_older(a, 30); go = await C.blocked()
    try:
        for old, new in ((b, "sensor.loop_th_c"), (a, b)): C.i.queue_task(UpdateStatesMetadataTask(old, new))
        await x.async_run()
    finally: go.set()
    await drain(C.h); left = await C.rows_older(b, 30); C.ck(n > 400 and left == n, f"kept for ever, and now under the name that was trimmed: {left} of {n} rows left")
    await x.async_run(); await drain(C.h); C.ck(await C.rows_older(b, 30) == n and await C.rows_older("sensor.loop_th_c", 31) == 0, "the next run doesn't put it right"); await C.fresh()


async def s_new_since_count(C):
    """C7-2: an entity that came after the last count, was promised something, and then was renamed and removed while this was off."""
    x = await C.fresh(); await C.save(C.pol(rest=30, groups=[C.grp("room", None, ("area", C.one))])); await later(C.h, x); await x.async_refresh()
    a, b = await C.ent("loop_ns", C.one), "sensor.loop_ns2"; await asyncio.sleep(0); await later(C.h, x); await C.unload()
    C.ren(a, b); await C.h.async_block_till_done(); await drain(C.h); C.reg.async_remove(b); C.h.states.async_remove(b); await C.h.async_block_till_done(); await drain(C.h); n = await C.rows_older(b, 30)
    x = await C.setup(); await x.async_run(); await drain(C.h); left = await C.rows_older(b, 30); C.ck(n > 400 and left == n, f"promised for ever, never counted: {left} of {n} rows left"); await C.fresh()


async def s_growth_picture(C):
    """C7-5, 6: growth uses the picture it is given, and a clock that jumped means that nothing is trimmed, so everything grows."""
    e = await C.ent("loop_gp", C.one); x = await C.fresh(); await C.save(C.pol(rest=30, groups=[C.grp("keep", None, ("area", C.two))])); await later(C.h, x); await x.async_refresh(); x.usage, x.shared = {e: x.usage[e]}, {}; pol = {**x.policy}; ents = x.entities(pol)
    C.devs.async_update_device(C.made[e], area_id=C.two); await asyncio.sleep(0); C.ck(x.growth(pol, C.mod.Ledger(), ents) == 0, "growth looks at where things are now, not at the picture of the count")
    C.devs.async_update_device(C.made[e], area_id=C.one); await asyncio.sleep(0); x.ledger.promises.pop(e, None); C.ck(x.growth(x.policy) == 0, "setup: grows already"); x.clock_wait = (dt_util.utcnow()).isoformat(); C.ck(x.growth(x.policy) > 0, "trimming waits for the clock, but the forecast counts on it"); x.clock_wait = None; await C.fresh()


async def s_message_later(C):
    """C7-7: the service for messages isn't there yet, or fails, when the disk gets almost full: it gets the message later."""
    S = C.mod.space.Size; sent = []; pol = C.pol(rest=90); pol["space"] = {**pol["space"], "alert_to": "notify.loop_later"}; x = await C.fresh(); await C.save(pol); x.size, x.space_status = S(10**9, 0, 10**11, 10**9), {"level": "disk", "days": 0}
    await x._alert(); fail = [True]
    async def got(call):
        if fail[0]: raise RuntimeError("phone is off")
        sent.append(call.data["message"])
    C.h.services.async_register("notify", "loop_later", got)
    try: await x._alert()
    except RuntimeError: C.ck(False, "a message that can't be sent ends the whole check")
    fail[0] = False; await x._alert(); await C.h.async_block_till_done(); C.ck(len(sent) == 1, f"never told: {sent}"); await x._alert(); await C.h.async_block_till_done(); C.ck(len(sent) == 1, f"told {len(sent)} times"); C.h.services.async_remove("notify", "loop_later"); await C.fresh()


async def s_log_is_no_history(C):
    """O5-1: a repack leaves a log as big as the database; that isn't history."""
    eng, x = C.mod.engine, await C.fresh(); usage = eng.database_usage; real = usage._sqlite_wal_bytes; size = lambda: C.i.async_add_executor_job(eng.read_size, C.i, C.h.config.config_dir)
    before = await size(); usage._sqlite_wal_bytes = lambda _s: 5 * 10**9
    try: big = await size(); C.ck(big.file > 5 * 10**9 and abs(big.live - before.live) < 10**7, f"a log of 5 GB counts as history: {before.live} -> {big.live}")
    finally: usage._sqlite_wal_bytes = real
    await C.fresh()


async def s_missed_night(C):
    """O5-3: the nightly run didn't happen: made up for within the hour, but never for a night before the last save. And it is said after three days."""
    e = await C.ent("loop_mn"); x = await C.fresh(); now = dt_util.now(); raw = C.pol(rest=200, time=(now - timedelta(hours=2)).strftime("%H:%M")); await C.save(raw); await later(C.h, x)
    await x._hourly(None); await drain(C.h); C.ck(await C.rows_older(e, 201) > 0 and not x.last_run, "ran for a night before the save")
    x.changed, x.waited = (dt_util.utcnow() - timedelta(days=4)).isoformat(), None; C.ck(any("Nothing was trimmed for 4 days" in n for n in x.notes()), f"nobody is told: {x.notes()}")
    await x._hourly(None); await drain(C.h); C.ck(await C.rows_older(e, 201) == 0 and x.last_run, "a missed night is never made up for"); at = x.last_run and x.last_run["at"]
    await x._hourly(None); C.ck(x.last_run and x.last_run["at"] == at and not any("Nothing was trimmed" in n for n in x.notes()), "made up for twice, or still said"); await C.fresh()


async def s_quiet_file(C):
    """O5-6: an entity that drops out and comes back all the time doesn't rewrite the settings file every time."""
    x = await C.fresh(); await C.save(C.pol(rest=200)); C.h.states.async_set("sensor.loop_ping", "1"); await drain(C.h); await later(C.h, x); await later(C.h, x); wrote, real = [], x.store.async_save
    async def count(data): wrote.append(1); await real(data)
    x.store.async_save = count
    for _ in range(3):
        C.h.states.async_set("sensor.loop_ping", "unavailable"); await asyncio.sleep(0); C.h.states.async_set("sensor.loop_ping", "1"); await asyncio.sleep(0); await later(C.h, x)
    C.ck(not wrote, f"written {len(wrote)} times, nothing changed"); e = await C.ent("loop_new_one"); await asyncio.sleep(0); await later(C.h, x); C.ck(wrote and e in (await C.store())["ledger"], "a new promise isn't written"); del x.store.async_save; C.h.states.async_remove("sensor.loop_ping"); await C.fresh()


async def s_no_such_service(C):
    """O5-5: messages go to a service that isn't there any more: said on the page."""
    pol = C.pol(rest=90); pol["space"] = {**pol["space"], "alert_to": "notify.old_phone"}; x = await C.fresh(); await C.save(pol); C.ck(any("notify.old_phone" in n for n in x.notes()), f"not said: {x.notes()}"); await C.fresh()


async def s_stopped_too_soon(C):
    """C8-1: the recorder was busy when this stopped, so which history a new promise is about was never known. Then renamed and removed."""
    x = await C.fresh(); await C.save(C.pol(rest=30, groups=[C.grp("room", None, ("area", C.one))])); await later(C.h, x); await x.async_refresh(); await drain(C.h)
    a, b = await C.ent("loop_ts", C.one, rows=0), "sensor.loop_ts2"; await asyncio.sleep(0); await later(C.h, x); C.h.states.async_remove(a); await drain(C.h)
    was = type(x)._synced
    async def never(_me, *_a): return False
    def gone(s): s.execute(States.__table__.delete().where(States.metadata_id.in_(select(StatesMeta.metadata_id).where(StatesMeta.entity_id == a)))); s.execute(StatesMeta.__table__.delete().where(StatesMeta.entity_id == a))
    await job(C.h, gone); x.ledger.names.pop(a, None); type(x)._synced = never
    try: await C.unload()
    finally: type(x)._synced = was
    data = await C.store(); C.reg.async_remove(a); await drain(C.h)
    def late(s, now=dt_util.utcnow().timestamp()): m = StatesMeta(entity_id=b); s.add(m); s.flush(); s.add_all([States(metadata_id=m.metadata_id, state=str(d), last_updated_ts=now - d * 86400 - 43200) for d in range(300)])
    await job(C.h, late); x = await C.setup(); await x.async_run(); await drain(C.h); left = await C.rows_older(b, 30); C.ck(left == 270, f"promised for ever, and it wasn't known when this stopped ({data.get('unsettled')}): {left} of 270 rows left")
    e = await C.ent("loop_ts3"); await x.async_refresh(); C.ck(x.ledger.promises[e].days == 30 if e in x.ledger.promises else True, "what comes later is kept for ever too"); await C.fresh()


async def s_shared_grows(C):
    """C8-5: every entity loses as much as it gains, but the averages are kept for years: that grows."""
    e = await C.ent("loop_sg"); x = await C.fresh(); await C.save(C.pol(rest=30, events=30, stats=3650)); await later(C.h, x); await x.async_refresh(); x.usage = {e: x.usage[e]}; old = dt_util.utcnow().timestamp() - 100 * 86400
    x.shared = {"events": [10**4, old, 700], "stats": [10**6, old, 70000], "hourly": [0, None, 0]}; row = x._per_row(e) / 2; C.ck(abs(x.growth(x.policy) - 10000 * row) < row, f"10000 averages a day at {row} bytes: {x.growth(x.policy)}")
    C.ck(x.overview()["shared"]["stats"]["day_bytes"] == round(10000 * row), "the page doesn't get it"); await x.async_refresh(); C.ck({"events", "stats", "hourly"} == set(x.shared) and x.shared["events"][0] > 0, f"not counted: {x.shared}"); await C.fresh()


async def s_held_number(C):
    """C8-9: the question counts the same held things as the list shows."""
    a = await C.ent("loop_hn", C.one); x = await C.fresh(); await C.save(C.pol(rest=30, groups=[C.grp("room", None, ("area", C.one))])); await later(C.h, x); await x.async_refresh(); C.ren(a, "sensor.loop_hn2"); await asyncio.sleep(0); await C.h.async_block_till_done(); await drain(C.h)
    r = await x.async_preview(x.policy); C.ck(r["held"] == len(x.held_view()), f"the question says {r['held']}, the list has {len(x.held_view())}"); await C.fresh()


async def s_other_database(C):
    """O6-1: the file says it stopped too soon, and the database is another one: a removed entity that was kept for ever doesn't make everything kept for ever."""
    from homeassistant.components.recorder.db_schema import Events, EventTypes
    e = await C.ent("loop_od"); x = await C.fresh(); pol = C.pol(rest=30)
    def forget(s):
        mids = select(StatesMeta.metadata_id).where(StatesMeta.entity_id == C.rev_entity); s.execute(States.__table__.delete().where(States.metadata_id.in_(mids)))
        s.execute(Events.__table__.delete().where(Events.event_type_id.in_(select(EventTypes.event_type_id).where(EventTypes.event_type == "history_tiers_revision"))))
    await C.unload(); data = {"armed": True, "rev": 5, "policy": C.validate(pol), "ledger": {"device_tracker.loop_old_phone": [None], "!stats": [30], "!events": [30]}, "unsettled": True}
    await Store(C.h, 1, C.D).async_save(data); await drain(C.h); await job(C.h, forget); x = await C.setup(); C.ck(x.broken and "no record" in x.broken["error"], f"setup: {x.broken}")
    await x.async_refresh(); await C.save(pol); long = [n for n, k in x.ledger.promises.items() if k.days > 10**6 and n != "device_tracker.loop_old_phone"]; C.ck(not long, f"{len(long)} others are kept for ever now: {long[:3]}"); await C.unload()
    C.ck((await C.store()).get("unsettled") is False, "a normal stop is called too soon"); await C.fresh()


async def s_waited_weeks(C):
    """O6-2: trimming waited for weeks for a newer version of this: those nights aren't called missed."""
    x = await C.fresh(); await C.save(C.pol(rest=200)); await later(C.h, x); x.changed = (dt_util.utcnow() - timedelta(days=21)).isoformat(); real, C.mod.HA_VERSION = C.mod.HA_VERSION, "2099.1.0"
    try: C.ck(x.untested, "setup: checked"); await x.async_check_space()
    finally: C.mod.HA_VERSION = real
    C.ck(not any("Nothing was trimmed" in n for n in x.notes()) and not x._missed(), f"called missed: {x.notes()}, made up for at once: {x._missed()}"); st = await C.store(); C.ck(st.get("waited"), "forgotten at a restart"); await C.fresh()


async def s_busy_database(C):
    """The other half of O8-1: only busy (a lock, a deadlock) is tried again, as before."""
    from sqlalchemy.exc import OperationalError
    eng = C.mod.engine; e = await C.ent("loop_bd"); x = await C.fresh(); await C.save(C.pol(rest=200)); await later(C.h, x); real, retry, wait, tries = eng.purge._purge_filtered_states, eng._is_retryable_error, C.i.db_retry_wait, []
    def busy(*a, **k):
        tries.append(1)
        if len(tries) < 3: raise OperationalError("DELETE", {}, Exception(1213, "Deadlock found"))
        return real(*a, **k)
    eng.purge._purge_filtered_states, eng._is_retryable_error, C.i.db_retry_wait = busy, (lambda *_a: True), 0
    try: await x.async_run(); await drain(C.h)
    finally: eng.purge._purge_filtered_states, eng._is_retryable_error, C.i.db_retry_wait = real, retry, wait
    C.ck(len(tries) >= 3 and await C.rows_older(e, 201) == 0, f"given up after {len(tries)} tries"); await C.fresh()


async def s_slow_run(C):
    """O9-2: a first trim that takes days is under way, not 'nothing was trimmed'. And work that was lost doesn't count for ever."""
    e = await C.ent("loop_sr"); x = await C.fresh(); await C.save(C.pol(rest=200)); await later(C.h, x); old = (dt_util.utcnow() - timedelta(days=4)).isoformat(); go = await C.blocked()
    try:
        await x.async_run(); x.changed, x.waited, x.last_good = old, None, None; x._permit.worked = x._permit.step; x._permit.tasks = dict.fromkeys(x._permit.tasks, x._permit.step); await x.async_check_space(); C.ck(not any("Nothing was trimmed" in n for n in x.notes()), f"under way, and the page says {x.notes()}")
        x.last_good = None; x._permit.step -= 30 * 3600; x._permit.worked = x._permit.step; x._permit.tasks = dict.fromkeys(x._permit.tasks, x._permit.step); await x.async_check_space(); C.ck(any("Nothing was trimmed" in n for n in x.notes()), "lost for a day, and nothing is said"); lost = x._permit; await x.async_run(); C.ck(x._permit is not lost and not lost.valid, "the lost work keeps its permit, so it never gets finished")
    finally: go.set()
    await drain(C.h); await C.h.async_block_till_done(); C.ck(await C.rows_older(e, 201) == 0 and x.last_good and not x._permit.open, f"the new run didn't finish: {x._permit.open} open, {x.last_good}"); await C.fresh()


async def s_flow(C):
    """O10-1: the growth is what comes in and stays; what comes in while as much goes doesn't grow (only that part is left)."""
    a, b = await C.ent("loop_fl"), await C.ent("loop_fl2", C.one); x = await C.fresh(); await C.save(C.pol(rest=30, groups=[C.grp("keep", None, ("area", C.one))])); await later(C.h, x); await x.async_refresh(); x.usage, x.shared = {k: x.usage[k] for k in (a, b)}, {}
    day = lambda e: x._per_row(e) * x.usage[e]["week"] / 7; got = x.growth(x.policy); C.ck(day(a) > 0 and abs(got - day(b)) < 1e-6, f"grows {got}, should be {day(b)} (what stays), not with {day(a)} (comes and goes)"); await C.fresh()


async def s_lost_task(C):
    """O10-3: the recorder lost a task once. The next run has that work too, and finishes, every night again."""
    e = await C.ent("loop_lt"); x = await C.fresh(); await C.save(C.pol(rest=200)); await later(C.h, x); old = x._permit; old.open, old.failed = 1, True; x.last_good = None
    await x.async_run(); await C.h.async_block_till_done(); await drain(C.h); await C.h.async_block_till_done(); C.ck(x._permit.open == 0 and x.last_good and not old.valid, f"{x._permit.open} tasks open for ever, last finished {x.last_good}"); C.ck(await C.rows_older(e, 201) == 0, "not trimmed"); await C.fresh()


async def s_queued_is_not_work(C):
    """O11-2: every night something is queued and nothing is ever carried out: that is said, however fresh the queue is."""
    x = await C.fresh(); await C.save(C.pol(rest=200)); await later(C.h, x); x.last_good = x.changed = (dt_util.utcnow() - timedelta(days=5)).isoformat(); x.waited = None; go = await C.blocked()
    try: await x.async_run(); await x.async_check_space(); C.ck(any("don't finish" in n for n in x.notes()), f"five nights without one batch, and the page says {x.notes()}")
    finally: go.set()
    await drain(C.h); await C.h.async_block_till_done(); C.ck(not any("Nothing was trimmed" in n for n in x.notes()), "still said after it worked"); await C.fresh()


async def s_recorder_cleans(C):
    """Before trimming is on, the recorder's own nightly cleanup keeps the database steady: no false 'soon'."""
    x = await C.fresh(limit=10); await settle(C); now = dt_util.utcnow().timestamp()
    x.usage, x.shared = {"sensor.loop_rc": {"id": 1, "rows": 700, "bytes": 70000, "week": 490, "oldest": now - 30 * 86400}}, {}
    C.ck(not x.armed and x._recorder_cleans and x.growth(x.policy) == 0, f"the recorder deletes after 10 days, but history is said to grow {x.growth(x.policy)} bytes a day")
    await C.fresh()


async def s_own_never_decided(C):
    """The revision sensor gets no keep time from the settings, so a save can't shorten what its name holds."""
    x = await C.fresh(); await C.save(C.pol(rest=365)); await later(C.h, x); own = x._own
    C.ck(own and own not in x._keeps(x.policy), f"the revision sensor gets a keep time: {own}")
    x.ledger.promises[own] = C.mod.Keep(365); await x._save()
    await C.save(C.pol(rest=30)); C.ck(x.ledger.promises.get(own) == C.mod.Keep(365), f"a save shortened the revision sensor's promise: {x.ledger.promises.get(own)}")
    await C.fresh()


async def s_late_look(C):
    """A name look that began before something newer was learnt only adds; it never settles names as exact."""
    x = await C.fresh(); await C.save(C.pol(rest=100)); await later(C.h, x); await drain(C.h)
    go, real, got = threading.Event(), C.mod.engine.read_names, []
    def slow(*a): go.wait(10); return real(*a)
    real_saw = x._saw
    def saw(found, stale=False): got.append(stale); return real_saw(found, stale)
    C.mod.engine.read_names, x._saw = slow, saw
    try:
        task = C.h.async_create_task(x._look()); await asyncio.sleep(0.3)
        x.ledger.lengthen({"sensor.loop_late_new": C.mod.Keep(365)}); go.set(); await asyncio.wait_for(task, 15)
        C.ck(got == [], f"a late look was used: {got}")
    finally:
        go.set(); C.mod.engine.read_names = real; x._saw = real_saw
    await C.fresh()


SCENARIOS = [s_own_never_decided, s_late_look, s_recorder_cleans, s_queued_is_not_work, s_flow, s_lost_task, s_slow_run, s_busy_database, s_other_database, s_waited_weeks, s_stopped_too_soon, s_shared_grows, s_held_number, s_log_is_no_history, s_missed_night, s_quiet_file, s_no_such_service, s_deletes_that_history, s_new_since_count, s_growth_picture, s_message_later, s_old_name, s_number_on_its_way, s_handoff, s_held_gone, s_waiting_grows, s_urgent, s_promise_and_id, s_held_question, s_really_kept, s_saved_is_saved, s_coming_and_going, s_rename_lengthens, s_renamed_while_away, s_one_snapshot, s_held_cost_waits,
             s_held_grows, s_categories]
