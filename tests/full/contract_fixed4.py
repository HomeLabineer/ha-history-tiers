"""Problems found and fixed before the first release, part 4. Each check fails on the code from before its fix."""
from harness import *  # noqa: F403
import importlib.util
from sqlalchemy import func, select
import threading
from datetime import timedelta
from homeassistant.config_entries import ConfigEntryState
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er, issue_registry as ir
from homeassistant.helpers.storage import Store
from homeassistant.util.file import WriteError

P = "sensor.fixed4_"


def file(rev, kept=400, **more):
    return {"armed": True, "rev": rev, "ledger": {P + "kept": [kept]}, **more}


async def put(C, data):
    async with C.h.data[f"{C.D}_writing"]:
        await Store(C.h, 1, C.D).async_save(data)


async def s_not_recorded(C):
    """2: when the revision doesn't reach the database nothing is trimmed, and a notice says so."""
    reg = er.async_get(C.h); x = await C.fresh(); await C.save(C.pol(rest=90)); await later(C.h, x); await drain(C.h)
    await x.async_check_space(); C.ck(not C.issue("unrecorded") and x.waits() is None, "setup: fine, but a notice")
    reg.async_update_entity(C.rev_entity, disabled_by=er.RegistryEntryDisabler.USER); await C.h.async_block_till_done()
    x = C.m(); await C.save(C.pol(rest=92)); await drain(C.h); x._marked = (x._marked[0], C.h.loop.time() - 301); await x.async_check_space()
    C.ck(not C.issue("unrecorded") and x.waits() is None, "the sensor is off, but the revision event still reaches the database: yet a notice")
    reg.async_update_entity(C.rev_entity, disabled_by=None); await C.h.async_block_till_done(); x = await C.reload(); await later(C.h, x)
    await x.async_check_space(); C.ck(not C.issue("unrecorded") and x.waits() is None, f"sensor on again, still waiting: {x.waits()}")
    C.i.set_enable(False)  # nothing is recorded, as with the recorder.disable action or an exclude
    try:
        await C.save(C.pol(rest=91)); await drain(C.h); await x.async_check_space()
        C.ck(not C.issue("unrecorded"), "a notice within seconds: the recorder may not have written it yet")
        x._marked = (x._marked[0], C.h.loop.time() - 301); await x.async_check_space()
        C.ck(C.issue("unrecorded"), "no notice although the new revision never reached the database"); await C.refused(x.async_run(), "doesn't reach the database")
        x._queue(dt_util.utcnow()); C.ck(not x._permit.open, "deletions were queued while the revision doesn't reach the database")
        C.ck(x.overview()["waits"] and any("reach the database" in n for n in x.overview()["notes"]), "the page doesn't say that trimming waits")
    finally:
        C.i.set_enable(True)
    await x.async_check_space(); await drain(C.h); await x.async_check_space()
    C.ck(not C.issue("unrecorded") and x.waits() is None, "recorded again, but the notice stays")
    await C.fresh()


async def s_no_record(C):
    """2: armed settings of which the database knows nothing (a restored name, a new database) aren't trusted."""
    async def rename(old, new):
        def f(s):
            s.execute(StatesMeta.__table__.update().where(StatesMeta.entity_id == old).values(entity_id=new))
        await job(C.h, f)
    x = await C.fresh(limit=60, data=file(5, policy=C.pol(on=False)), rev=5); C.ck(not x.broken, f"setup: {x.broken}"); await later(C.h, x); await drain(C.h); await C.unload()
    await rename(C.rev_entity, "sensor.fixed4_other_name")
    from homeassistant.components.recorder.db_schema import Events, EventTypes
    def no_events(s):  # a new database: no revision events either
        if tid := s.execute(select(EventTypes.event_type_id).where(EventTypes.event_type == "history_tiers_revision")).scalar():
            s.execute(Events.__table__.delete().where(Events.event_type_id == tid))
    await job(C.h, no_events)
    try:
        x = await C.setup()
        C.ck(x.broken and "no record" in x.broken["error"] and C.mod.GUARD in C.h.data, f"the database has no revision at all, yet: {x.broken}")
    finally:
        await C.unload()
        await job(C.h, lambda s: s.execute(StatesMeta.__table__.update().where(StatesMeta.entity_id == C.rev_entity).values(entity_id="sensor.fixed4_third_name")))
        await rename("sensor.fixed4_other_name", C.rev_entity); C.i.states_meta_manager.reset()
    x = await C.fresh(data={"armed": False, "rev": 5, "policy": C.pol(on=False)}, rev=5); C.ck(not x.broken, "unarmed settings that are fine are refused")
    await C.fresh()


async def s_reinstall(C):
    """2: a settings file from before a removal is noticed after a new install."""
    reg = er.async_get(C.h); x = await C.fresh(data=file(50, policy=C.pol(on=False)), rev=50); await C.unload()
    reg.async_remove(C.rev_entity); C.h.data.pop(C.mod.GUARD, None)
    async with C.h.data[f"{C.D}_writing"]:  # as a real removal: a write still under way would bring the file back
        await Store(C.h, 1, C.D).async_remove()
    C.h.config_entries.async_update_entry(C.h.config_entries.async_get_entry("e1"), data={})
    x = await C.setup(); await later(C.h, x); await drain(C.h); new = x.marker
    C.ck(not x.broken and not x.armed, f"a new install isn't clean: {x.broken}"); await C.unload()
    await put(C, file(40, policy=C.pol(on=False))); x = await C.setup()
    C.ck(x.broken and "older" in x.broken["error"], f"a file at 40 from before the removal is trusted, the new install was at {new}")
    await C.fresh()


async def s_load_fails(C):
    """3: a settings file that can't be opened: the recorder stays paused, the file isn't written over, and a restart can read it."""
    await C.ent("fixed4_kept")  # with rows: a promise for a name without any is forgotten at the first count, which can come at any moment
    good = file(1, policy=C.pol(on=False)); await C.fresh(limit=60, data=good); await C.unload(); before = await C.store()
    C.h.data.pop(C.mod.GUARD, None); C.i.keep_days, C.i.auto_purge = 60, True
    real = Store.async_load
    async def bad(self):
        if self.key.startswith(C.D):
            raise HomeAssistantError("Input/output error")
        return await real(self)
    Store.async_load = bad
    try:
        try:
            await C.setup()
        except Exception:  # noqa: BLE001
            pass
        entry = C.h.config_entries.async_get_entry("e1"); loaded = entry.state is ConfigEntryState.LOADED
        C.ck(C.mod.GUARD in C.h.data and not C.i.auto_purge and C.i.keep_days >= 400, f"unreadable file: recorder cleanup on {C.i.auto_purge} at {C.i.keep_days} days")
        C.ck(loaded and C.m().broken and "can't be opened" in C.m().broken["error"], f"unreadable file: entry {entry.state}")
        if loaded:
            await later(C.h, C.m()); await C.m().async_check_space()
        else:
            await C.h.config_entries.async_unload("e1")
    finally:
        Store.async_load = real
    await C.unload(); C.ck((await C.store()).get("ledger") == before.get("ledger"), f"the file that couldn't be opened was written over: {await C.store()}")
    x = await C.setup(); C.ck(not x.broken and x.ledger.promises[P + "kept"].days == 400, f"a restart doesn't trust the good file: {x.broken}")
    Store.async_load = bad
    try:
        await C.unload(); x = await C.setup()
        if x.broken: await C.save(C.pol(rest=77, on=False))
    finally:
        Store.async_load = real
    C.ck(((await C.store()).get("policy") or {}).get("default_days") == 77, "a person saved over a file that can't be opened, but nothing was written")
    await C.fresh()


async def s_write_fails(C):
    """4: a write that fails is said, tried again, and noticed at the next start."""
    x = await C.fresh(); await C.save(C.pol(rest=90)); await later(C.h, x)
    real = Store._async_write_data
    async def bad(self, data):
        if self.key in (C.D, f"{C.D}.usage"):
            raise WriteError("No space left on device")
        return await real(self, data)
    Store._async_write_data = bad
    try:
        await C.save(C.pol(rest=400)); await drain(C.h)
        C.ck(C.issue("not_saved") and any("couldn't be written" in n for n in x.overview()["notes"]), "a save that never reached the disk isn't mentioned")
        C.ck(x.policy["default_days"] == 400, "the settings aren't in use")
        counted, x.usage_at = x.usage_at, None; await x.async_refresh(); C.ck(counted and x.usage_at, "counting stopped because the counts couldn't be written"); await C.unload()
    finally:
        Store._async_write_data = real
    x = await C.setup(); C.ck(x.broken and "older" in x.broken["error"], f"restarted on the settings from before the failed write: {x.broken}")
    x = await C.fresh(); Store._async_write_data = bad
    try:
        await C.save(C.pol(rest=90))
    finally:
        Store._async_write_data = real
    await x.async_check_space()
    C.ck(not C.issue("not_saved") and not x.unsaved and (await C.store())["policy"]["default_days"] == 90, "the hourly check didn't save it after all, or the notice stays")
    await C.fresh()


async def s_other_version(C):
    """5: on a Home Assistant version that wasn't checked nothing is deleted; with private code gone the recorder still stays paused."""
    x = await C.fresh(); await C.save(C.pol(rest=90)); await later(C.h, x)
    real = C.mod.HA_VERSION if hasattr(C.mod, "HA_VERSION") else None
    y, m = map(int, C.mod.TESTED[-1].split("."))  # 2026.12 isn't 2026.1 or 2026.120, and 2027.1 isn't 2027.12 or 2027.10
    near = f"{y}.{m // 10}.2" if m > 9 else f"{y}.{m}2.2"
    for version, fine in ((f"{y}.{m}.9", True), (f"{y}.{m}.0b3", True), (f"{y + m // 12}.{m % 12 + 1}.0", False), (near, False), (f"{y}.{m}0.1", False)):
        C.mod.HA_VERSION = version; x = await C.reload(); await later(C.h, x)
        C.ck(C.issue("untested_version") != fine and (x.waits() is None) == fine, f"{version}: notice {C.issue('untested_version')}, waits {x.waits()}")
        x._queue(dt_util.utcnow()); C.ck(bool(x._permit.open) == fine, f"{version}: {x._permit.open} deletions queued"); await drain(C.h)
        if not fine:
            await C.refused(x.async_run(), "hasn't been checked")
    C.mod.HA_VERSION = real
    x = await C.fresh(limit=60, data=file(1, policy=C.pol(on=False))); await C.unload()
    C.h.data.pop(C.mod.GUARD, None); C.i.keep_days, C.i.auto_purge = 60, True; manager = C.comp.Manager
    C.comp.Manager, C.comp.FAILED = None, ImportError("cannot import name 'purge_entity_data'")
    try:
        await C.h.config_entries.async_setup("e1"); await C.h.async_block_till_done()
        C.ck(C.mod.GUARD in C.h.data and not C.i.auto_purge and C.i.keep_days >= 400 and C.issue("untested_version"), f"private code gone: recorder cleanup on {C.i.auto_purge} at {C.i.keep_days} days")
    finally:
        C.comp.Manager, C.comp.FAILED = manager, None; await C.h.config_entries.async_unload("e1")
    # the same for real: a copy of the integration whose database side can't be imported
    def broken_copy():
        shutil.rmtree("/tmp/ht_broken", ignore_errors=True); shutil.copytree(f"{CFG}/custom_components/{C.D}", "/tmp/ht_broken")
        open("/tmp/ht_broken/engine.py", "w").write("from homeassistant.components.recorder.purge import no_such_function\n")
        spec = importlib.util.spec_from_file_location("ht_broken", "/tmp/ht_broken/__init__.py", submodule_search_locations=["/tmp/ht_broken"])
        mod = importlib.util.module_from_spec(spec); sys.modules["ht_broken"] = mod; spec.loader.exec_module(mod); return mod
    try:
        mod = await C.h.async_add_executor_job(broken_copy)
        C.ck(mod.Manager is None and isinstance(mod.FAILED, ImportError) and callable(mod.async_setup_entry), f"import failure: {mod.Manager} {mod.FAILED}")
    except ImportError as err:
        C.ck(False, f"the whole integration can't be imported, so nothing pauses the recorder: {err}")
    await C.fresh()


async def s_messages(C):
    """6: what people are told is true, and goes away when it's over."""
    x = await C.fresh(limit=60, data=file(1, policy=C.pol(rest=90)), rev=9); await later(C.h, x); o = x.overview()
    C.ck(x.broken and o.get("waits"), "broken settings: the page still says it trims every night"); await C.refused(x.async_run(), "can't be trusted")
    C.ck(C.issue("settings_broken") and not C.issue("limit_too_short"), "broken settings ask for a longer recorder limit")
    await C.unload(); C.ck(C.mod.GUARD in C.h.data and C.issue("settings_broken"), "disabled while broken and paused: no notice is left that a restart would let the recorder delete")
    x = await C.fresh(); await C.save(C.pol(rest=90)); await later(C.h, x); C.ck(x.overview().get("waits") is False, "everything is fine, but the page says it waits")
    x._clock = (dt_util.utcnow() - timedelta(days=5)).isoformat(); await x._tick(); o = x.overview()
    C.ck(o["guarding"] and o["needed"] <= o["recorder"]["keep_days"] and o.get("waits") is True, f"clock jump: needed {o['needed']}, limit {o['recorder']['keep_days']}, waits {o.get('waits')}")
    try:
        await x._nightly(None)  # used to end in a traceback every night
    except C.PE as err:
        C.ck(False, f"the nightly run during a clock wait raises: {err}")
    x = await C.fresh(); await C.save(C.pol(rest=90)); await later(C.h, x)
    await C.h.services.async_call("recorder", "purge", {"keep_days": 5}, blocking=True); await C.h.async_block_till_done()
    await x.async_check_space(); C.ck(C.issue("purged_by_other"), "the notice about another purge is gone at once")
    if getattr(x, "_purged_at", None): x._purged_at -= timedelta(days=8)
    await x.async_check_space(); C.ck(not C.issue("purged_by_other"), "the notice about another purge stays until a restart")
    x = await C.fresh(limit=60, data=file(1, policy=C.pol(on=False))); await C.h.services.async_call("recorder", "purge", {"keep_days": 5}, blocking=True); await C.h.async_block_till_done()
    C.ck(C.issue("limit_too_short") and C.issue("purged_by_other"), "setup: notices"); await C.unload()
    C.ck(C.issue("limit_too_short") and not C.issue("purged_by_other"), "after unloading: the notice about the paused recorder has to stay, others not")
    text = json.load(open(f"{CFG}/custom_components/{C.D}/strings.json"))["issues"]
    C.ck("everything is deleted" in text["purge_callers"]["description"], "the advice to leave out keep_days would delete everything")
    C.ck(text == json.load(open(f"{CFG}/custom_components/{C.D}/translations/en.json"))["issues"], "strings.json and en.json differ")
    await C.fresh()


async def s_behind(C):
    """While the database is behind the file nothing is trimmed, also right after a start; it clears itself."""
    data = {"armed": True, "rev": 12, "ledger": {C.a: [400]}, "policy": C.pol(rest=90)}
    x = await C.fresh(data=data, rev=10); C.i.set_enable(False)
    try:
        await drain(C.h); await C.unload(); await put(C, {**data, "rev": 40}); x = await C.setup(); await later(C.h, x)
        C.ck(not x.broken and x.unrecorded, f"the database is behind, yet: broken {x.broken}, waits {x.waits()}")
        await C.refused(x.async_run(), "doesn't reach the database"); await x._nightly(None); C.ck(not x._permit.open and not x.last_run, "the nightly run trimmed while the database is behind")
    finally:
        C.i.set_enable(True)
    await x.async_check_space(); await drain(C.h); await x._nightly(None); await drain(C.h)
    C.ck(x.waits() is None and x.last_run, f"the number arrived, but the nightly run still waits: {x.waits()}")
    # no false alarms: work waiting in the recorder, a slow commit interval
    await C.save(C.pol(rest=95)); await drain(C.h); x._marked = (x.marker, C.h.loop.time() - 400); seen = C.mod.engine.read_last_number
    C.mod.engine.read_last_number = lambda *_a: 1; slow = C.i.commit_interval
    try:
        C.i.commit_interval = 600; await x._check_recorded(); C.ck(not x.unrecorded, "not recorded, although the recorder commits only every 10 minutes")
        C.i.commit_interval = slow; go = await C.blocked(); C.i.queue_task(SynchronizeTask(C.h.loop.create_future()))
        await x._check_recorded(); C.ck(not x.unrecorded, "not recorded, although the recorder is still busy"); go.set(); await drain(C.h)
        await x._check_recorded(); C.ck(x.unrecorded, "setup: now it should say so")
    finally:
        C.mod.engine.read_last_number, C.i.commit_interval = seen, slow
    await C.fresh()


async def s_last_written(C):
    """The last number written counts, not the newest by time: a clock that was ahead for a while leaves rows from the future."""
    def f(s):
        mid = s.execute(select(StatesMeta.metadata_id).where(StatesMeta.entity_id == C.rev_entity)).scalar(); now = time.time()
        s.add(States(metadata_id=mid, state="5", last_updated_ts=now + 30 * 86400)); s.flush(); s.add(States(metadata_id=mid, state="8", last_updated_ts=now)); s.flush()
        s.add(States(metadata_id=mid, state="unavailable", last_updated_ts=now + 1))
    await C.fresh(); await drain(C.h); await job(C.h, f); got = await C.i.async_add_executor_job(C.mod.engine.read_last_number, C.i, C.rev_entity, "only_the_sensor")
    await job(C.h, lambda s: s.query(States).filter(States.last_updated_ts > time.time() + 86400).delete()); C.ck(got == 8, f"last number {got}, not 8"); await C.fresh()


async def s_start_without_database(C):
    """A start that can't read the revision keeps the recorder's cleanup paused and is tried again later."""
    x = await C.fresh(); await C.save(C.pol(on=False, rest=90)); await C.unload()
    real = C.mod.engine.read_last_number
    def broken(*_a): raise C.mod.engine.OperationalError("SELECT", {}, Exception("gone"))
    C.mod.engine.read_last_number = broken
    try:
        C.h.config_entries.async_update_entry(C.h.config_entries.async_get_entry("e1"), data={"saved": True})  # never trimmed: not armed
        await C.h.config_entries.async_setup("e1"); await C.h.async_block_till_done()
        st = C.h.config_entries.async_get_entry("e1").state
        C.ck(st is ConfigEntryState.SETUP_RETRY and not C.i.auto_purge and C.mod.GUARD in C.h.data,
             f"a start without the revision: entry {st}, recorder cleanup {C.i.auto_purge}")
    finally:
        C.mod.engine.read_last_number = real
        await C.h.config_entries.async_unload("e1"); await C.h.async_block_till_done()
    await C.fresh()


async def s_start_hangs(C):
    """A revision read that hangs at the start counts as failed; the cleanup stays paused and Home Assistant
    tries the start again."""
    x = await C.fresh(); await C.save(C.pol(on=False, rest=90)); await C.unload()
    real, wait, go = C.mod.engine.read_last_number, C.mod.DB_WAIT, threading.Event()
    def hang(*a): go.wait(20); return real(*a)
    C.mod.engine.read_last_number, C.mod.DB_WAIT = hang, 1
    try:
        await asyncio.wait_for(C.h.config_entries.async_setup("e1"), 60); await C.h.async_block_till_done()
        st = C.h.config_entries.async_get_entry("e1").state
        C.ck(st is ConfigEntryState.SETUP_RETRY and not C.i.auto_purge, f"a start that hangs: entry {st}, cleanup {C.i.auto_purge}")
    finally:
        go.set(); C.mod.engine.read_last_number, C.mod.DB_WAIT = real, wait
        await C.h.config_entries.async_unload("e1"); await C.h.async_block_till_done()
    await C.fresh()

SCENARIOS = [s_start_without_database, s_start_hangs, s_not_recorded, s_no_record, s_reinstall, s_load_fails, s_write_fails, s_other_version, s_messages, s_behind, s_last_written]
