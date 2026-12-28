"""Problems found and fixed before the first release, part 3. Each check fails on the code from before its fix."""
from harness import *  # noqa: F403
import asyncio
from datetime import datetime, timedelta
import json
from sqlalchemy import select
from homeassistant.components.recorder.db_schema import EventData, Events, EventTypes, States, StatesMeta
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

EVENT = "history_tiers_revision"


def patched(obj, **new):
    """Sets attributes, gives back a function that puts the old ones back."""
    was = {k: getattr(obj, k) for k in new}
    for k, v in new.items(): setattr(obj, k, v)
    return lambda: [setattr(obj, k, v) for k, v in was.items()]


async def s_lost_file(C):
    """1: trimming was never on here, the settings file is gone or damaged, the database is newer: not a new install."""
    path = Store(C.h, 1, C.D).path
    for what in ("gone", "damaged"):
        x = await C.fresh(limit=60); await x.async_set_policy(C.pol(on=False, rest=200), x.rev); await C.unload(); C.h.data.pop(C.mod.GUARD, None)
        C.i.keep_days, C.i.auto_purge = 60, True
        if what == "gone": await Store(C.h, 1, C.D).async_remove()
        else: await C.h.async_add_executor_job(lambda: open(path, "w").write("{not json"))
        x = await C.setup()
        C.ck(x.broken and x.armed and C.mod.GUARD in C.h.data and not C.i.auto_purge, f"{what}: taken for a new install, the recorder deletes after {C.i.keep_days} days: {x.broken}")
    x = await C.fresh(limit=60); C.ck(not x.broken and not x.armed and C.i.auto_purge, f"a new install is refused: {x.broken}")
    await C.fresh()


async def s_running_rename(C):
    """2: the recorder's queue is empty, but it is still carrying out the last task: a count that may forget names waits for that too."""
    x = await C.fresh(); await C.save(C.pol(rest=200)); await drain(C.h); read, real = [], C.mod.engine.read_usage
    back = patched(C.mod.engine, read_usage=lambda *a: (read.append(1), real(*a))[1]); go = await C.blocked(waits=True)
    try:
        C.ck(not C.i.backlog, f"setup: {C.i.backlog} tasks wait behind the running one"); task = C.h.async_create_task(x.async_refresh()); await asyncio.sleep(.5)
        C.ck(not read, "counted while the recorder was still carrying out a task")
        go.set(); await asyncio.wait_for(task, 20); C.ck(read, "never counted")
    finally:
        go.set(); back()
    await C.fresh()


async def s_edited_promises(C):
    """4: one promise taken out of the settings file, the rest and the revision as they were."""
    e = await C.ent("rv3_p", C.one); x = await C.fresh(); await C.save(C.pol(rest=30, groups=[C.grp("room", 400, ("area", C.one))])); await later(C.h, x)
    C.devs.async_update_device(C.made[e], area_id=None); await asyncio.sleep(0); await later(C.h, x); C.ck(e in x.held(), "setup: not held")
    await C.unload(); data = await C.store(); x = await C.setup(); C.ck(not x.broken, f"an untouched file is refused: {x.broken}"); await C.unload()
    data = await C.store(); C.ck(data["ledger"].pop(e, None), "setup: no promise in the file"); await Store(C.h, 1, C.D).async_save(data)
    x = await C.setup(); C.ck(x.broken and not x.trimming, "a file that lost a promise is trusted")
    await C.fresh()


async def s_higher_number(C):
    """5: the clock went back an hour, then only the event brought the next number: the higher one counts, not the one with the later time."""
    await C.fresh(); await C.unload(); now = dt_util.utcnow().timestamp()
    def f(s):
        mid = s.execute(select(StatesMeta.metadata_id).where(StatesMeta.entity_id == C.rev_entity)).scalar()
        kind = s.execute(select(EventTypes.event_type_id).where(EventTypes.event_type == EVENT)).scalar(); data = EventData(shared_data=json.dumps({"marker": 99000009}), hash=1); s.add(data); s.flush()
        s.add(States(metadata_id=mid, state="99000008", last_updated_ts=now)); s.add(Events(event_type_id=kind, data_id=data.data_id, time_fired_ts=now - 3600, origin_idx=0))
    await job(C.h, f); got = await C.i.async_add_executor_job(C.mod.engine.read_last_number, C.i, C.rev_entity, EVENT)
    C.ck(got == 99000009, f"the database has 99000009, but {got} is read")
    await C.fresh()



async def s_rename_under_way(C):
    """6: a rename the recorder hasn't carried out yet: the question says so instead of 'nothing goes'."""
    e = await C.ent("rv3_r"); x = await C.fresh(); await C.save(C.pol(rest=400)); await later(C.h, x); await x.async_refresh(); new, raw = "sensor.rv3_r2", C.pol(rest=100)
    back = patched(C.mod, SYNC_WAIT=.5); go = await C.blocked(waits=True)
    try:
        C.ren(e, new); await asyncio.sleep(0)
        try: r = await x.async_preview(raw); C.ck(any(y[0] == new for y in r["each"]), "the question leaves out a renamed entity that will lose history")
        except C.PE as err: C.ck("busy" in str(err), f"refused, but: {err}")
    finally:
        go.set(); back()
    await C.h.async_block_till_done(); await drain(C.h); r = await x.async_preview(raw); C.ck(any(y[0] == new for y in r["each"]), "the renamed entity isn't counted after the recorder was done")
    await C.fresh()


SCENARIOS = [s_lost_file, s_running_rename, s_edited_promises, s_higher_number, s_rename_under_way]
