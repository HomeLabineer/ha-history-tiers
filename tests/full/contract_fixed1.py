"""Problems found and fixed before the first release, part 1. Each check fails on the code from before its fix."""
from harness import *  # noqa: F403
import asyncio, threading
from homeassistant.config_entries import ConfigEntryState
from datetime import timedelta
from homeassistant.helpers.storage import Store

P = "sensor.review_"


async def crashed(C, coro, what):
    try:
        return await coro
    except Exception as err:  # noqa: BLE001
        C.ck(False, f"{what}: crashed: {type(err).__name__}: {str(err)[:100]}")
        return None


async def armed_with(C, days=400):
    """Trimming on, room One kept <days>, everything else 90 days."""
    await C.fresh()
    await C.save(C.pol(groups=[C.grp("rv", days, ("area", C.one))]))
    await later(C.h, C.m()); return C.m()


async def s_damaged_values(C):
    """1: values that are valid JSON but wrong don't stop the start before the recorder's own cleanup is paused."""
    good = {"armed": True, "rev": 1, "policy": C.pol(on=False), "ledger": {P + "kept": [400]}}
    for what, change in (("clock", {"clock": "not a time"}), ("promise", {"ledger": {P + "kept": ["400"]}}),
                         ("revision", {"rev": "7"}), ("ids", {"ids": ["x"]})):
        try:
            await C.fresh(limit=60, data={**good, **change})
        except Exception:  # noqa: BLE001
            pass
        loaded = C.h.config_entries.async_get_entry("e1").state is ConfigEntryState.LOADED; x = C.h.data.get(C.D) if loaded else None
        guarded, cleanup = C.mod.GUARD in C.h.data, (C.i.auto_purge, C.i.keep_days)
        if not loaded:
            await C.h.config_entries.async_unload("e1")  # out of the failed state, so the next case can start
        C.ck(loaded and x.broken and guarded and not cleanup[0] and cleanup[1] >= 400,
             f"{what}: loaded {loaded}, broken {x and x.broken}, guarded {guarded}, recorder cleanup {cleanup}")
    await C.fresh()


async def s_promises_move_marker(C):
    """3: a promise that grows by itself moves what the database records, so a backup from before it is noticed; the revision
    sensor is never trimmed here, and writes a new row every night."""
    e = P + "marker"
    x = await armed_with(C); before = dict(await C.store()); seen = C.h.states.get(C.rev_entity).state
    await C.ent("review_marker", C.one); await later(C.h, x)
    C.ck(e in x.ledger.promises and C.h.states.get(C.rev_entity).state != seen, f"a promise grew ({x.ledger.promises.get(e)}), the database still records {seen}")
    await drain(C.h); await C.unload()
    async with C.h.data.setdefault(getattr(C.mod, "WRITING", f"{C.D}_writing"), asyncio.Lock()):
        await Store(C.h, 1, C.D).async_save(before)  # the backup from before the promise
    x = await C.setup()
    C.ck(x.broken and "older" in x.broken["error"], f"a backup from before a promise grew is trusted: {x.broken}")
    x = await C.fresh(); await C.save(C.pol(on=False)); x = await C.fresh(data={"armed": True, "rev": 1, "ledger": {"!stats": [1]}, "policy": C.pol(on=False, groups=[C.grp("n", 30, ("kind", "noise"))])}, rev=1)
    C.ck(C.rev_entity not in x._gates(x.policy, x.ledger), "the revision sensor can be trimmed, and with it how a restored backup is noticed")
    was = C.h.states.get(C.rev_entity).last_updated; await asyncio.sleep(.01); await x._nightly(None); await C.h.async_block_till_done()
    C.ck(C.h.states.get(C.rev_entity).last_updated > was, "the revision sensor wrote no new row at the nightly hour")
    await C.fresh()


async def s_preview_after_move(C):
    """5: a move between preview and save that changes what saving would promise needs a new preview."""
    e = await C.ent("review_moves", C.one); x = await armed_with(C)
    C.devs.async_update_device(C.made[e], area_id=C.two); await later(C.h, x)  # out of the room: held at 400
    short = C.pol(groups=[C.grp("rv", 45, ("area", C.one))])
    await x.async_preview(short)  # e is outside, so it keeps its 400 days in this preview
    C.devs.async_update_device(C.made[e], area_id=C.one); await later(C.h, x)
    err = None
    try:
        await x.async_set_policy(short, x.rev)
    except C.PE as ex:
        err = str(ex)
    C.ck(err and "preview" in err and x.ledger.promises[e].days == 400, f"saved after a move without a new preview: {err}, promise {x.ledger.promises.get(e)}")
    await C.fresh()


async def s_note_keeps_ids(C):
    """7: a new entity's promise follows a rename made while the integration is off."""
    x = await armed_with(C)
    e = await C.ent("review_new", C.one); await later(C.h, x)
    C.ck(x.ledger.promises.get(e) and x.ledger.promises[e].days == 400, f"setup: {x.ledger.promises.get(e)}")
    await C.unload()
    C.reg.async_update_entity(e, new_entity_id=P + "renamed"); C.devs.async_update_device(C.made[e], area_id=None); await drain(C.h)
    x = await C.setup()
    got = x.ledger.promises.get(P + "renamed")
    C.ck(got and got.days == 400, f"renamed while off, the promise stayed behind: {got}")
    await C.fresh()


async def s_count_during_rename(C):
    """8: a count that started before a rename doesn't forget the new name's promise."""
    a = await C.ent("review_cnt", C.one); x = await armed_with(C); b = P + "cnt2"
    eng, there, go = C.mod.engine, threading.Event(), threading.Event(); real = eng.read_usage
    def read_then_wait(*args):  # the count has read the database (under the old name) and is still on its way back
        found = real(*args); there.set(); go.wait(10); return found
    eng.read_usage = read_then_wait
    try:
        t = C.h.async_create_task(x.async_refresh()); await C.h.async_add_executor_job(there.wait, 10)
        C.ren(a, b); await drain(C.h)
        C.reg.async_remove(b); C.h.states.async_remove(b); await drain(C.h)
        go.set(); await t
    finally:
        eng.read_usage = real
    C.ck(b in x.ledger.promises, f"forgot {b} from a count made before its rename: {sorted(x.ledger.promises)[:6]}")
    await C.fresh()


async def s_clock_withdraws(C):
    """9: a clock that jumped withdraws deletions already queued."""
    e = await C.ent("review_clk", C.one, rows=200); x = await armed_with(C, days=30)
    go = await C.blocked()
    try:
        await x.async_run(); permit = x._permit
        C.ck(permit.open > 0, "setup: nothing queued")
        x._clock = (dt_util.utcnow() - timedelta(days=3)).isoformat()  # the clock moves 3 days on
        await x._tick()
        C.ck(not permit.valid, "a clock jump left queued deletions valid")
    finally:
        go.set()
    await drain(C.h); await C.fresh()


async def s_held_cost_shared(C):
    """14: accepting held logbook events says how many really go."""
    def old_events(s, now=time.time()):
        s.add_all([Events(time_fired_ts=now - d * 86400) for d in range(40, 52)])
    await job(C.h, old_events)
    x = await C.fresh(data={"armed": True, "rev": 1, "policy": C.pol(on=False, events=30), "ledger": {"!events": [400]}})
    await later(C.h, x)
    C.ck("!events" in x.held(), f"setup: events not held {x.held()}")
    want = (await C.h.async_add_executor_job(C.mod.engine.count_shared, C.i, (dt_util.utcnow() - timedelta(days=30)).timestamp(), 0))[0]
    got = await x.async_held_cost(["!events"])
    C.ck(want >= 12 and got == want, f"held events cost {got}, {want} would go")
    await C.fresh()


async def s_failed_trim_ends(C):
    """15: a trim step that fails doesn't keep its permit open for ever."""
    eng = C.mod.engine; done = []
    permit = eng.Permit(lambda p: done.append(1)); permit.open = 1
    task = eng.TrimTask(frozenset([C.a]), 30, dt_util.utcnow(), permit, {})
    real = eng.purge.purge_entity_data
    def boom(*a, **k):
        raise RuntimeError("database error")
    eng.purge.purge_entity_data = boom
    try:
        try:
            await C.h.async_add_executor_job(task.run, C.i)
        except RuntimeError:
            pass
    finally:
        eng.purge.purge_entity_data = real
    C.ck(permit.open == 0 and done, f"a failed step left the permit open: {permit.open}")


SCENARIOS = [s_damaged_values, s_promises_move_marker, s_preview_after_move, s_note_keeps_ids,
             s_count_during_rename, s_clock_withdraws, s_held_cost_shared, s_failed_trim_ends]
