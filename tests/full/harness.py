"""Boots a real Home Assistant with a real recorder, offline and in seconds, inside a throwaway container."""
import asyncio, json, os, re, shutil, sys, time, traceback
from sqlalchemy import func, select
from homeassistant import bootstrap, runner
from homeassistant.components.recorder.tasks import SynchronizeTask
from homeassistant.components.recorder.db_schema import Events, EventTypes, States, StatesMeta, StatisticsMeta, StatisticsShortTerm
from homeassistant.const import __version__ as HA_VERSION
from homeassistant.helpers import area_registry as ar, device_registry as dr, entity_registry as er
from homeassistant.helpers.recorder import get_instance, session_scope
from homeassistant.util import dt as dt_util
CFG = "/tmp/cfg"
async def boot():
    os.makedirs(f"{CFG}/.storage", exist_ok=True); shutil.copytree(os.environ.get("CODE", "/proj/custom_components") + "/history_tiers", f"{CFG}/custom_components/history_tiers", dirs_exist_ok=True)
    # The list that comes with a release runs out on a set day. These checks have to work after it too; tests/check_list.py looks at the day
    p = f"{CFG}/custom_components/history_tiers/const.py"; t = open(p).read(); new = re.sub(r"^TESTED_UNTIL = .*$", 'TESTED_UNTIL = "2099-12-31"', t, count=1, flags=re.M); assert new != t; open(p, "w").write(new)
    if os.environ.get("NEW_VERSION"):  # a version being checked now: act as if it already were, everything else is the shipped code
        t = new; month = ".".join(HA_VERSION.split(".")[:2])
        new = re.sub(r"^TESTED = .*$", f"TESTED = ({month!r},)", t, count=1, flags=re.M); assert month in new; open(p, "w").write(new)
    open(f"{CFG}/configuration.yaml", "w").write("homeassistant:\nhttp:\nrecorder:\n  purge_keep_days: 36500\n  commit_interval: 0\nlogger:\n  default: critical\n")
    e = dict(created_at="2026-12-01T00:00:00+00:00", modified_at="2026-12-01T00:00:00+00:00", data={}, disabled_by=None, discovery_keys={}, domain="history_tiers", entry_id="e1", minor_version=1, options={}, pref_disable_new_entities=False, pref_disable_polling=False, source="user", subentries=[], title="History Tiers", unique_id=None, version=1)
    json.dump({"version": 1, "minor_version": 5, "key": "core.config_entries", "data": {"entries": [e]}}, open(f"{CFG}/.storage/core.config_entries", "w"))
    hass = await bootstrap.async_setup_hass(runner.RuntimeConfig(config_dir=CFG, skip_pip=True)); await hass.async_start(); await hass.async_block_till_done(); await asyncio.sleep(.5); await drain(hass); return hass
async def drain(hass):
    i = get_instance(hass)
    idle = 0
    for _ in range(400):  # a deletion puts itself back in the queue until it's done, so one pass isn't enough
        # not async_block_till_done: that returns at once when the queue is empty, also while the last task is still running
        mark = hass.loop.create_future(); i.queue_task(SynchronizeTask(mark)); await mark; idle = idle + 1 if i.backlog == 0 else 0
        # a deletion that puts itself back isn't in the backlog while it runs: also wait until the permit has nothing open
        ps = [p for k in ("_permit", "_cut_permit") if (p := getattr(hass.data.get("history_tiers"), k, None))]
        if idle >= 3 and all(p.open <= 0 for p in ps): return
    raise RuntimeError("the recorder never gets idle")
async def job(hass, f):
    i = get_instance(hass)
    def w():
        with session_scope(session=i.get_session()) as s: return f(s)
    return await i.async_add_executor_job(w)
async def no_numbers(hass):
    """Forget the revision events of earlier scenarios: they share one database, and the highest number in it counts."""
    def f(s):
        if tid := s.execute(select(EventTypes.event_type_id).where(EventTypes.event_type == "history_tiers_revision")).scalar():
            s.execute(Events.__table__.delete().where(Events.event_type_id == tid))
    await drain(hass); await job(hass, f)
SEED = [time.time()]  # when the made-up history was written: a row of age d sits at SEED - d days - 12 hours
async def seed(hass, names, days):
    now = SEED[0] = time.time()
    def f(s):
        for e in names:
            m = StatesMeta(entity_id=e); s.add(m); s.flush(); s.add_all([States(metadata_id=m.metadata_id, state=str(d), last_updated_ts=now - d * 86400 - 43200) for d in range(days)])
        t = EventTypes(event_type="made_up"); s.add(t); s.flush(); s.add_all([Events(event_type_id=t.event_type_id, time_fired_ts=now - d * 86400 - 43200, origin_idx=0) for d in range(days)])
        st = StatisticsMeta(statistic_id="sensor.made_up_stat", source="recorder", unit_of_measurement="W", has_mean=True, has_sum=False, name=None); s.add(st); s.flush()
        s.add_all([StatisticsShortTerm(metadata_id=st.id, start_ts=now - d * 86400 - 43200, created_ts=now, mean=1.0) for d in range(days)])
    await job(hass, f)
async def picture(hass):
    """Rows per age in whole days since seeding (row d is d.5 days old then): {metadata id, 'events' or 'stats': {d: rows}}, and the names."""
    def f(s):
        I = __import__("sqlalchemy").Integer; day = func.cast((SEED[0] - States.last_updated_ts) / 86400, I); ev = func.cast((SEED[0] - Events.time_fired_ts) / 86400, I); out = {}
        for m, d, n in s.execute(select(States.metadata_id, day, func.count()).group_by(States.metadata_id, day)): out.setdefault(m, {})[d] = n
        t = s.execute(select(EventTypes.event_type_id).where(EventTypes.event_type == "made_up")).scalar()
        out["events"] = {d: n for d, n in s.execute(select(ev, func.count()).where(Events.event_type_id == t).group_by(ev))}
        sd = func.cast((SEED[0] - StatisticsShortTerm.start_ts) / 86400, I); sm = s.execute(select(StatisticsMeta.id).where(StatisticsMeta.statistic_id == "sensor.made_up_stat")).scalar()
        out["stats"] = {d: n for d, n in s.execute(select(sd, func.count()).where(StatisticsShortTerm.metadata_id == sm).group_by(sd))}
        return out, dict(s.execute(select(StatesMeta.metadata_id, StatesMeta.entity_id)).all())
    return await job(hass, f)
def stuck(hass):
    """The recorder is busy, as with a large database: what is queued stays queued until the returned event is set."""
    from homeassistant.components.recorder.tasks import RecorderTask
    import threading
    go_on = threading.Event(); go_on.busy = threading.Event()  # busy: the recorder really is blocked now
    class Busy(RecorderTask):
        commit_before = False
        def run(self, instance): go_on.busy.set(); go_on.wait(20)
    get_instance(hass).queue_task(Busy()); return go_on
async def later(hass, obj, name="_note"):
    """Time passes: timers that would call obj.<name> fire now. Nothing fires if nothing set a timer, so a missing listener still shows."""
    tag = f".{name} of <{type(obj).__module__}.{type(obj).__name__} object at {hex(id(obj))}>"; fired = 0
    for t in list(hass.loop._scheduled):
        job = (getattr(t, "_args", None) or (None,))[-1]; target = getattr(job, "target", None)
        if not t.cancelled() and (tag in repr(t) or (getattr(target, "__self__", None) is obj and getattr(target, "__name__", "") == name)):
            cb, args = t._callback, t._args; t.cancel(); cb(*args); fired += 1
    for _ in range(3):
        await asyncio.sleep(0)
    await hass.async_block_till_done(); return fired
async def nightly(hass): get_instance(hass).async_nightly_tasks(dt_util.now()); await drain(hass); await asyncio.sleep(.1); await drain(hass); await drain(hass)
def go(main):
    async def w():
        code = 0
        try: code = await main() or 0
        except BaseException: traceback.print_exc(); code = 3
        sys.stdout.flush(); sys.stderr.flush(); os._exit(code)
    asyncio.run(w())
