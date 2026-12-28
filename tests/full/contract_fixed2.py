"""Problems found and fixed before the first release, part 2. Each check fails on the code from before its fix."""
from harness import *  # noqa: F403
import asyncio
from datetime import datetime, timedelta
from sqlalchemy import delete, select
from homeassistant.components.recorder.db_schema import Events, EventTypes, States, StatesMeta
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

EVENT = "history_tiers_revision"


async def put(C, data):
    async with C.h.data[f"{C.D}_writing"]:
        await Store(C.h, 1, C.D).async_save(data)


async def wipe(C, events):
    """The revision sensor's rows gone from the database, as after it was renamed since the backup; with events, the revision events too."""
    def f(s):
        if mid := s.execute(select(StatesMeta.metadata_id).where(StatesMeta.entity_id == C.rev_entity)).scalar():
            s.execute(delete(States).where(States.metadata_id == mid))
        if events and (tid := s.execute(select(EventTypes.event_type_id).where(EventTypes.event_type == EVENT)).scalar()):
            s.execute(delete(Events).where(Events.event_type_id == tid))
    await job(C.h, f)


def placeholders(C, key):
    issue = ir.async_get(C.h).async_get_issue(C.D, key)
    return issue and issue.translation_placeholders


async def s_backup_lost_sensor(C):
    """1: a backup from before trimming was ever on, while the revision sensor's rows are gone (renamed since). The revision event says
    the database is newer, or there is no record at all: either way the recorder may not delete by its own short limit."""
    for newer in (True, False):
        x = await C.fresh(limit=10); await later(C.h, x); await C.unload(); backup = await C.store()
        await wipe(C, events=not newer)
        if newer:
            C.h.bus.async_fire(EVENT, {"marker": backup["rev"] + backup.get("gen", 0) + 50}); await drain(C.h)
        x = await C.setup()
        C.ck(x.broken and x.armed and not C.i.auto_purge, f"newer {newer}: broken {x.broken}, armed {x.armed}, recorder cleanup on {C.i.auto_purge}")
    await C.fresh(limit=10); await C.unload(); await put(C, "not a dictionary")
    x = await C.setup()
    C.ck(x.broken and x.armed and not C.i.auto_purge, f"damaged file before trimming was on: armed {x.armed}, recorder cleanup on {C.i.auto_purge}")
    await C.fresh()


async def s_event_counts(C):
    """3: with the sensor left out of the recorder, the event still carries the revision, so nothing is called unrecorded."""
    x = await C.fresh(); await C.save(C.pol(rest=200)); await later(C.h, x)
    await wipe(C, events=False); await x._check_recorded()
    C.ck(not x.unrecorded and x.trimming, f"the revision event isn't read: unrecorded {x.unrecorded}")
    await C.fresh()


async def s_lost_promises(C):
    """4: trimming was on, but the file has no promises left: not trusted."""
    x = await C.fresh(); await C.save(C.pol(rest=200)); await later(C.h, x); await C.unload()
    data = await C.store(); data["ledger"] = {}; await put(C, data)
    x = await C.setup()
    C.ck(x.broken and not x.trimming, f"an empty list of promises is trusted: broken {x.broken}")
    await C.fresh()


async def s_backed_out(C):
    """2: a question the person backed out of doesn't count. Only the last one does, and only what it said."""
    e = await C.ent("rv2_x", C.one); x = await C.fresh(); await C.save(C.pol(groups=[C.grp("room", 400, ("area", C.one))])); await later(C.h, x)
    short = C.pol(groups=[C.grp("room", 45, ("area", C.one))])
    await x.async_preview(short)  # X would go to 45 days; Back
    C.devs.async_update_device(C.made[e], area_id=None); await asyncio.sleep(0); await drain(C.h)  # moved out: its 400 days are held
    second = await x.async_preview(short)  # this question keeps X
    C.devs.async_update_device(C.made[e], area_id=C.one); await asyncio.sleep(0); await drain(C.h)  # back in before the yes
    await C.refused(x.async_set_policy(short, x.rev), "something changed")
    C.ck(x.ledger.promises[e].days >= 400, f"the yes to a question that kept X let it go: {x.ledger.promises[e]}")
    third = await x.async_preview(short)
    await C.refused(x.async_set_policy(short, x.rev, second["digest"]), "something changed")
    await x.async_set_policy(short, x.rev, third["digest"]); C.ck(x.policy["groups"][0]["days"] == 45, "the yes to the question on screen didn't save")
    await C.fresh()


async def s_count_waits(C):
    """5: a count waits until the recorder has done what is queued (renames), before it may forget names."""
    x = await C.fresh(); future, read = C.h.loop.create_future(), []
    real_future, real_read = C.mod.engine.synchronize, C.mod.engine.read_usage
    C.mod.engine.synchronize = lambda _i, asked: future.add_done_callback(lambda _f: asked.done() or asked.set_result(None))
    C.mod.engine.read_usage = lambda *a: (read.append(1), real_read(*a))[1]
    try:
        task = C.h.async_create_task(x.async_refresh()); await asyncio.sleep(.3)
        C.ck(not read, "counted while the recorder still had work queued")
        future.set_result(None); await asyncio.wait_for(task, 20)
        C.ck(read, "never counted")
    finally:
        C.mod.engine.synchronize, C.mod.engine.read_usage = real_future, real_read
    await C.fresh()


async def s_clock_withdraws(C):
    """6: a clock jump noticed anywhere, not only by the five-minute look, stops what is queued."""
    x = await C.fresh(); await C.save(C.pol(rest=200)); permit = x._permit
    x._clock = (dt_util.utcnow() - timedelta(days=5)).isoformat(); x._clock_ok()
    C.ck(not permit.valid and x.clock_wait, f"queued deletions keep their permit after a clock jump: {permit.valid}")
    await C.fresh()


async def s_question_counts_all(C):
    """8: the question counts what is there now, also history that turned up since the last count."""
    x = await C.fresh(); await x.async_refresh()
    late = await C.ent("rv2_late", rows=300)
    r = await x.async_preview(C.pol(rest=100))
    C.ck(any(e[0] == late for e in r["each"]), "history that turned up since the last count is missing from the question")
    await C.fresh()


async def s_texts(C):
    """12: with the recorder's own cleanup off, nothing says it deletes by itself."""
    for cleans in (True, False):
        x = await C.fresh(); await C.save(C.pol(rest=200)); await C.unload(); C.h.data.pop(C.mod.GUARD, None)
        C.i.keep_days, C.i.auto_purge = 60, cleans; x = await C.setup()
        risk = (placeholders(C, "limit_too_short") or {}).get("risk")
        C.ck(("older than 60 days" in (risk or "")) == cleans and risk is not None, f"cleanup on {cleans}: {risk!r}")
        await C.unload(); C.h.data.pop(C.mod.GUARD, None); C.i.auto_purge = cleans
        x = await C.fresh(limit=60); C.i.auto_purge = cleans; raw = C.pol(rest=30); await x.async_preview(raw)
        try:
            await x.async_set_policy(raw, x.rev); msg = ""
        except C.PE as err:
            msg = str(err)
        C.ck(("deletes everything older" in msg) == cleans, f"cleanup on {cleans}: {msg!r}")
    C.i.auto_purge = True; await C.fresh()


async def s_page_messages(C):
    """Live run 3: the page's missing preview is checked after an old page and the limit, so the person hears the reason that stops them."""
    from contract_engine import ws_asker, admin
    ask = ws_asker(C); adm = await admin(C, "rv2_ws")
    err = lambda r: (r[0].get("error") or {}).get("message", "") if r else ""
    x = await C.fresh(); old = x.rev; await C.save(C.pol(rest=200)); C.ck(x.rev != old, "setup: the save didn't count")
    r = await ask(adm, "save", policy=C.pol(rest=150), rev=old); C.ck("somewhere else" in err(r), f"an old page without a preview: {err(r)!r}")
    x = await C.reload(limit=60)
    r = await ask(adm, "save", policy=C.pol(rest=50), rev=x.rev); C.ck("36500" in err(r), f"a short limit without a preview: {err(r)!r}")
    x = await C.fresh()
    r = await ask(adm, "save", policy=C.pol(rest=150), rev=x.rev); C.ck("preview" in err(r), f"a current page without a preview saved: {err(r)!r}")
    await C.fresh()


SCENARIOS = [s_backup_lost_sensor, s_event_counts, s_lost_promises, s_backed_out, s_count_waits, s_clock_withdraws,
             s_question_counts_all, s_texts, s_page_messages]
