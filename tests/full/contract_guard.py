"""guard: the recorder pause, limit/purge notices, the held list, the version check, what is queued and when it stops.

Expected values come from README.md, the notice texts in translations/en.json and docstrings, worked out by hand.
"""
from harness import *
from homeassistant.helpers.storage import Store  # noqa: F403
import logging, re, traceback as tb
from datetime import timedelta
from homeassistant.helpers import issue_registry as ir

DAY = 86400


# --- small helpers (copied here, not shared) ------------------------------------------------------

def area(C, name):
    return C.areas.async_get_or_create(name).id


def placeholders(C, key):
    found = ir.async_get(C.h).async_get_issue(C.D, key)
    return dict(found.translation_placeholders or {}) if found else None


def severity(C, key):
    found = ir.async_get(C.h).async_get_issue(C.D, key)
    return found.severity if found else None


def held_ids(x):
    return {v["id"] for v in x.held_view()}


async def settle(C):
    for _ in range(4):
        await asyncio.sleep(0)
    await C.h.async_block_till_done()


async def add_rows(C, eid, ages):
    """Old history for an entity that already has some: one row at each age (days, plus half a day)."""
    def f(s, now=time.time()):
        mid = s.execute(select(StatesMeta.metadata_id).where(StatesMeta.entity_id == eid)).scalar()
        s.add_all([States(metadata_id=mid, state=str(d), last_updated_ts=now - d * DAY - 43200) for d in ages])
    await job(C.h, f)
    await drain(C.h)


async def refusal(C, coro):
    """The refusal text, or None if it went ahead."""
    try:
        await coro
    except C.PE as err:
        return str(err)
    return None


def disabled_entity(C, name, area_id=None):
    """A registry entry that is turned off: no state, so the recorder has no rows for it."""
    d = C.devs.async_get_or_create(config_entry_id="e1", identifiers={("x", name)}, name=name).id
    if area_id is not None:
        C.devs.async_update_device(d, area_id=area_id)
    C.reg.async_get_or_create("sensor", "mqtt", name, suggested_object_id=name, device_id=d, disabled_by=er.RegistryEntryDisabler.USER)
    C.made[f"sensor.{name}"] = d
    return f"sensor.{name}"


class Logs:
    """Warnings and errors while inside, also errors of jobs on the event loop. Levels and handlers are put back after."""

    NAMES = ("", "homeassistant", "homeassistant.core", "asyncio", "custom_components", "custom_components.history_tiers", "custom_components.history_tiers.manager")

    def __init__(self, C):
        self.C, self.records, self.loop = C, [], []

    def __enter__(self):
        me = self

        class Catch(logging.Handler):
            def emit(self, record):
                me.records.append(record)

        self.handler = Catch(logging.WARNING)
        self.levels = {n: logging.getLogger(n).level for n in self.NAMES}
        for n in self.NAMES:
            logging.getLogger(n).level = logging.WARNING if n == "" else logging.NOTSET
        logging.root.addHandler(self.handler)
        logging.root.manager._clear_cache()
        self.old_handler = self.C.h.loop.get_exception_handler()
        self.C.h.loop.set_exception_handler(lambda _loop, ctx: me.loop.append(ctx))
        return self

    def __exit__(self, *_exc):
        logging.root.removeHandler(self.handler)
        for n, level in self.levels.items():
            logging.getLogger(n).level = level
        logging.root.manager._clear_cache()
        self.C.h.loop.set_exception_handler(self.old_handler)

    def errors(self):
        out = []
        for r in self.records:
            text = r.getMessage() + ("".join(tb.format_exception(*r.exc_info)) if r.exc_info else "")
            if r.levelno >= logging.ERROR and "history_tiers" in text:
                out.append(text[-300:])
        for ctx in self.loop:
            e = ctx.get("exception")
            text = str(ctx.get("message")) + ("".join(tb.format_exception(e)) if e else "") + repr(ctx.get("handle"))
            if "history_tiers" in text:
                out.append(text[-300:])
        return out

    def warnings(self, logger):
        return [r.getMessage() for r in self.records if r.name == logger and r.levelno == logging.WARNING]


# --- the recorder limit: pause, notices, numbers ------------------------------------------------

async def s_limit_off(C):
    """Trimming off and never on: the recorder is left alone, and the one notice says what to set first. Gone once that is done."""
    x = await C.fresh(limit=60)
    ck = C.ck
    ck(placeholders(C, "limit_first") == {"now": "60", "needed": "36500"} and severity(C, "limit_first") == ir.IssueSeverity.WARNING, f"nothing says what to set first: {placeholders(C, 'limit_first')}")
    ck(not C.issue("limit_too_short"), "other notices while trimming is off and was never on")
    ck(C.i.auto_purge and C.i.keep_days == 60, f"the recorder was changed while trimming was never on: {C.i.auto_purge} {C.i.keep_days}")
    x = await C.reload(limit=36500)
    ck(not C.issue("limit_first"), "the limit is right, but the notice stays")


async def s_locked(C):
    """No trimming before the recorder keeps 100 years, however short the keep times are. One day less is not enough."""
    ck = C.ck; e = await C.ent("guard_lk1")
    for limit in (60, 400, 36499):
        x = await C.fresh(limit=limit); raw = C.pol(rest=30, events=30, stats=30); await x.async_preview(raw)
        await C.refused(x.async_set_policy(raw, x.rev), "purge_keep_days: 36500")
        ck(not x.policy["enabled"] and not x.armed and not x.trimming and x.overview()["needed"] == 36500, f"limit {limit}: trimming could be turned on")
        await C.refused(x.async_run(), "turned off"); await drain(C.h)
        await x.async_set_policy({**raw, "enabled": False}, x.rev); ck(x.policy["default_days"] == 30, "choices can't be saved while trimming is locked")
        ck(C.i.auto_purge and C.i.keep_days == limit and await C.rows_older(e, 60) > 0, f"limit {limit}: the recorder was changed, or something was deleted")
    x = await C.reload(limit=36500); await C.save(raw); ck(x.trimming and not x.waits(), f"still locked at 100 years: {x.waits()}")


async def s_limit_lowered(C):
    """If the limit is lowered later, the cleanup is paused, trimming waits, a notice says what to set. Set back, it goes on."""
    ck = C.ck
    e = await C.ent("guard_l1")
    x = await C.fresh(); await C.save(C.pol(rest=365, events=365, stats=365)); had = await C.rows_older(e, 0)
    for limit in (60, 400):  # 400 would be enough for these times, but the rule is the same for everybody
        await C.unload(); C.h.data.pop(C.mod.GUARD, None); C.i.keep_days, C.i.auto_purge = limit, True; x = await C.setup()
        ck(not C.i.auto_purge and C.i.keep_days == 36500, f"limit {limit}: the recorder isn't paused: {C.i.auto_purge} {C.i.keep_days}")
        p = placeholders(C, "limit_too_short")
        ck(p == {"now": str(limit), "needed": "36500", "risk": f": without it, the recorder deletes everything older than {limit} days the next night"}, f"the notice should say {limit} now, 36500 needed: {p}")
        ck(severity(C, "limit_too_short") == ir.IssueSeverity.ERROR, f"limit too short is not an error: {severity(C, 'limit_too_short')}")
        ck(not C.issue("limit_first"), "'one step before' although trimming was already on")
        ck(x.armed and not x.trimming and x.overview()["waits"], "the page doesn't say it waits")
        await C.refused(x.async_run(), "purge_keep_days: 36500")
        await x.async_check_space(); await nightly(C.h); await drain(C.h)
        ck(await C.rows_older(e, 0) == had, f"limit {limit}: something was deleted")
    await C.unload(); C.h.data.pop(C.mod.GUARD, None); C.i.keep_days, C.i.auto_purge = 36500, True; x = await C.setup()
    ck(C.i.auto_purge and C.i.keep_days == 36500 and not C.issue("limit_too_short") and x.trimming, f"limit back at 100 years, still paused: {C.i.auto_purge} {C.i.keep_days}")
    await x.async_run(); await drain(C.h); ck(await C.rows_older(e, 365) == 0, "back at 100 years, but nothing is trimmed")


async def s_paused_after_off(C):
    """README: the pause stays when trimming is turned off; only removing History Tiers gives the cleanup back (no hand-back)."""
    ck = C.ck
    x = await C.fresh(); await C.save(C.pol(rest=45))
    await x.async_set_policy(C.pol(on=False, rest=45), x.rev)
    await C.unload(); C.h.data.pop(C.mod.GUARD, None); C.i.keep_days, C.i.auto_purge = 100, True; x = await C.setup()
    ck(not C.i.auto_purge and C.i.keep_days == 36500 and C.issue("limit_too_short"), f"turned off, limit 100: not paused: {C.i.auto_purge} {C.i.keep_days}")
    ck(not hasattr(x, "async_stand_down"), "the cleanup can still be handed back")


async def s_broken_notices(C):
    """Unreadable settings: an error notice with the reason; a valid save ends that, and then the limit is what it asks for."""
    ck = C.ck
    x = await C.fresh(limit=400, armed=True)
    ck(x.broken, "setup: not broken")
    p = placeholders(C, "settings_broken")
    ck(p is not None and "missing or damaged" in p.get("error", ""), f"settings notice missing or without its reason: {p}")
    ck(severity(C, "settings_broken") == ir.IssueSeverity.ERROR, "unreadable settings are not an error")
    ck(not C.i.auto_purge, "unreadable settings don't pause the recorder")
    await x.async_set_policy(C.pol(on=False, rest=45), x.rev)  # off needs no preview
    ck(not x.broken and not C.issue("settings_broken"), "a valid save didn't end the settings notice")
    ck(not C.i.auto_purge and C.issue("limit_too_short"), "settings readable again, limit 400: the recorder isn't paused, or nothing says what to set")


async def s_broken_limit(C):
    """While the settings can't be read, no notice asks for a longer recorder limit."""
    x = await C.fresh(limit=60, data={"policy": {"enabled": False, "default_days": "abc"}, "rev": 0})
    C.ck(x.broken, "setup: not broken")
    C.ck(not C.issue("limit_first"), f"'waiting for the recorder limit' while broken: {placeholders(C, 'limit_first')}")


async def s_broken_save(C):
    """README: settings that can't be trusted only lengthen when saved over ('what the old settings were is unknown')."""
    e = await C.ent("guard_bs1")
    x = await C.fresh(data={"armed": True, "rev": 0, "policy": C.pol(rest=400), "ledger": {e: [400]}, "suspect": "restored from a backup"})
    C.ck(x.broken, "setup: not broken")
    await C.save(C.pol(rest=45))
    C.ck(x.ledger.promises[e].days >= 400 and e in held_ids(x), f"saving over untrusted settings shortened a promise: {x.ledger.promises[e]}")


# --- before trimming was ever on ---------------------------------------------------------------

async def s_unarmed_first_on(C):
    """Nothing was promised before trimming was turned on: a long time saved while off doesn't hold the first turn-on."""
    ck = C.ck
    u = await C.ent("guard_y3")
    x = await C.fresh(); await x.async_set_policy(C.pol(on=False, rest=400), x.rev)
    ck(not x.armed, "setup: armed")
    await C.save(C.pol(rest=45))
    ck(x.armed and u not in held_ids(x) and x.ledger.promises.get(u) and x.ledger.promises[u].days == 45,
       f"turning on: a time from before it was ever on is held: {x.ledger.promises.get(u)}")


async def s_unarmed_file(C):
    """A settings file of a never-armed install with a promise list: those aren't promises (nothing was promised before on)."""
    ck = C.ck
    u = await C.ent("guard_u1")
    x = await C.fresh(data={"armed": False, "rev": 0, "policy": C.pol(on=False, rest=45), "ledger": {u: [400]}})
    ck(u not in held_ids(x) and not C.issue("held"), f"held list while trimming was never on: {x.held_view()}")
    await C.save(C.pol(rest=45))
    ck(x.ledger.promises[u].days == 45 and u not in held_ids(x), f"turning on kept a promise from before: {x.ledger.promises[u]}")


# --- clock ------------------------------------------------------------------------------------

async def s_clock(C):
    ck = C.ck
    five = (dt_util.utcnow() - timedelta(days=5)).isoformat()
    x = await C.fresh(data={"clock": five, "rev": 0})
    ck(x.clock_wait, "setup: no clock wait")
    ck(C.i.auto_purge and C.i.keep_days == 36500 and not C.issue("clock_jumped"), "a clock jump while never armed changed the recorder or shows a notice")
    # the edges, with the manager's clock faked; nothing awaits in between, so nothing else sees it
    real, mod = dt_util, C.mod

    class Fake:
        def __init__(self, t):
            self.t = t

        def __getattr__(self, name):
            return getattr(real, name)

        def utcnow(self):
            return self.t

    t0 = real.utcnow()
    try:
        x.clock_wait = None; x._clock = t0.isoformat(); mod.dt_util = Fake(t0 + timedelta(days=2))
        ck(x._clock_ok() and not x.clock_wait, "a move of exactly two days counts as more than two days")
        t1 = t0 + timedelta(days=2, seconds=1); x._clock = t0.isoformat(); mod.dt_util = Fake(t1)
        ok = x._clock_ok()
        ck(not ok and x.clock_wait and real.parse_datetime(x.clock_wait) == t1 + timedelta(days=1), f"two days and a second: should wait exactly a day: {x.clock_wait}")
        end = real.parse_datetime(x.clock_wait) if x.clock_wait else t1 + timedelta(days=1)
        x._clock = (end - timedelta(hours=1)).isoformat(); mod.dt_util = Fake(end)
        ck(x._clock_ok() and not x.clock_wait, "the wait doesn't end after one day")
    finally:
        mod.dt_util = real
    x.clock_wait = None; x._clock = real.utcnow().isoformat()
    x = await C.fresh(data={"armed": True, "rev": 0, "policy": C.pol(on=False), "ledger": {"!stats": [1]}, "clock": five})
    p = placeholders(C, "clock_jumped")
    ck(p is not None and re.fullmatch(r"\d{4}-\d\d-\d\d \d\d:\d\d", p.get("until", "")), f"clock notice without its end time: {p}")
    if p and re.fullmatch(r"\d{4}-\d\d-\d\d \d\d:\d\d", p.get("until", "")):
        until = real.parse_datetime(p["until"].replace(" ", "T") + ":00+00:00")
        ck(abs((until - (real.utcnow() + timedelta(days=1))).total_seconds()) < 180, f"clock notice says until {p['until']}, a day from now is {real.utcnow() + timedelta(days=1)}")


async def s_clock_during_run(C):
    """A clock jump noticed while a run counts: nothing is deleted (README: trimming waits a day)."""
    ck = C.ck
    e = await C.ent("guard_c9")
    x = await C.fresh(); await C.save(C.pol(rest=400))
    t = await C.counting(x.async_run())
    try:
        x._clock = (dt_util.utcnow() - timedelta(days=4)).isoformat(); await x._tick()
    finally:
        C.hold["out"].set()
    err = None
    try:
        await t
    except C.PE as e2:
        err = str(e2)
    finally:
        C.hold.clear()
    ck(err is not None and "clock" in err.lower(), f"a clock jump while counting didn't stop the run: {err}")
    await drain(C.h); ck(await C.rows_older(e, 401) > 0, "rows deleted although the clock jumped while counting")
    x.clock_wait = None; x._clock = dt_util.utcnow().isoformat(); await x._tick()


# --- runs ---------------------------------------------------------------------------------------

async def s_run_refusals(C):
    ck = C.ck
    x = await C.fresh(); await C.save(C.pol(rest=400))
    x.started = False
    try:
        await C.refused(x.async_run(), "still starting")
    finally:
        x.started = True
    old = x; await C.reload()
    await C.refused(old.async_run(), "turned off")
    x = await C.fresh()  # off
    await x._trim_lock.acquire()
    try:
        t = C.h.async_create_task(x.async_run())
        for _ in range(6):
            await asyncio.sleep(0)
        ck(t.done(), "a run that can't happen waits for the trim that is under way before saying so")
    finally:
        x._trim_lock.release()
    try:
        await t
    except C.PE:
        pass


async def s_print(C):
    """A preview counts for the settings it showed, not for others."""
    x = await C.fresh(); await x.async_preview(C.pol(rest=200))
    await C.refused(x.async_set_policy(C.pol(rest=150), x.rev), "preview")


async def at_once(_self, *_a):
    return True


async def s_shorter_save(C):
    """README: a person makes a promise shorter by saving after a preview; queued deletions stop when settings change."""
    ck = C.ck
    e = await C.ent("guard_s1")
    x = await C.fresh(); await C.save(C.pol(rest=300))
    go = await C.blocked()
    try:
        real = C.mod.Manager._synced; C.mod.Manager._synced = at_once  # the count doesn't wait for the held recorder
        try:
            await x.async_run(); await C.save(C.pol(rest=200))
        finally:
            C.mod.Manager._synced = real
    finally:
        go.set()
    await drain(C.h)
    ck(await C.rows_older(e, 300) > 0, "deletions queued before a save went ahead after it")
    st = (await C.store()).get("ledger", {}).get(e)
    ck(x.ledger.promises[e].days == 200 and st == [200] and e not in held_ids(x), f"saving 200 after a preview didn't make the promise 200: {x.ledger.promises[e]} file {st}")
    await x.async_run(); await drain(C.h)
    ck(await C.rows_older(e, 200) == 0 and await C.rows_older(e, 199) > 0, "a run after saving 200 didn't trim to 200")


async def s_own_rules(C):
    """README: only a rule of its own (an entity rule) is a decision about an entity; a rule for its device is not."""
    ck = C.ck
    gr = area(C, "Guard own")
    g = await C.ent("guard_g1", gr)
    x = await C.fresh(); room = C.grp("room", 400, ("area", gr)); await C.save(C.pol(rest=45, groups=[room]))
    C.devs.async_update_device(C.made[g], area_id=None); await asyncio.sleep(0); await x.async_check_limit()
    ck(g in held_ids(x), "setup: not held after leaving the room")
    pat = C.grp("pat", 100, ("device", C.made[g]))
    await C.save(C.pol(rest=45, groups=[room, pat]))
    ck(g in held_ids(x) and x.ledger.promises[g].days >= 400, f"a rule for its device counted as a decision about the entity: {x.ledger.promises[g]}")
    await C.save(C.pol(rest=45, groups=[room, pat, C.grp("own", 100, ("entity", g))]))
    ck(g not in held_ids(x) and x.ledger.promises[g].days == 100, f"a new rule of its own (100) didn't decide: {x.ledger.promises[g]}")
    g2 = await C.ent("guard_g2")
    own = C.grp("own2", 100, ("entity", g2))
    x = await C.fresh(data={"armed": True, "rev": 0, "policy": C.pol(rest=45, groups=[own]), "ledger": {g2: [400]}})
    ck(not x.broken and g2 in held_ids(x), f"setup: {x.broken} {x.held_view()}")
    await C.save(C.pol(rest=50, groups=[own]))
    ck(g2 in held_ids(x) and x.ledger.promises[g2].days >= 400, f"a save that didn't touch its rule shortened a held entity: {x.ledger.promises[g2]}")


async def s_ids(C):
    """Renames while this isn't running are caught at the next start, also for entities that came after the start."""
    ck = C.ck
    x = await C.fresh()
    n1 = await C.ent("guard_n1")
    await C.save(C.pol(rest=45, groups=[C.grp("keep", 400, ("entity", n1)), C.grp("later", 400, ("entity", "sensor.guard_c1"))]))
    await C.unload(); C.ren(n1, "sensor.guard_n2"); await drain(C.h); x = await C.setup()
    members = [mm["value"] for g in x.policy["groups"] for mm in g["members"]]
    ck("sensor.guard_n2" in members, f"the rule didn't follow a rename made while not running: {members}")
    ck((x.ledger.promises.get("sensor.guard_n2") or C.mod.Keep(0)).days >= 400, f"the promise didn't follow: {x.ledger.promises.get('sensor.guard_n2')}")
    c1 = await C.ent("guard_c1"); await later(C.h, x)  # came after the start, and has a rule of its own
    await C.unload(); C.ren(c1, "sensor.guard_c2"); await drain(C.h); x = await C.setup()
    ck((x.ledger.promises.get("sensor.guard_c2") or C.mod.Keep(0)).days >= 400, f"an entity that came after the start: the promise didn't follow a rename made while not running: {x.ledger.promises.get('sensor.guard_c2')}")


async def s_events_and_gone(C):
    """Logbook events and 5-minute averages are trimmed by their own time; an entity without rows doesn't stop a run."""
    ck = C.ck
    def f(s, now=time.time()):
        t = EventTypes(event_type="guard_made_up"); s.add(t); s.flush()
        s.add_all([Events(event_type_id=t.event_type_id, time_fired_ts=now - d * DAY - 43200, origin_idx=0) for d in range(300)])
        st = StatisticsMeta(statistic_id="sensor.guard_stat", source="recorder", unit_of_measurement="W", has_mean=True, has_sum=False, name=None); s.add(st); s.flush()
        s.add_all([StatisticsShortTerm(metadata_id=st.id, start_ts=now - d * DAY - 43200, created_ts=now, mean=1.0) for d in range(300)])
    await job(C.h, f)

    def count(days):
        def g(s):
            t = s.execute(select(EventTypes.event_type_id).where(EventTypes.event_type == "guard_made_up")).scalar()
            m = s.execute(select(StatisticsMeta.id).where(StatisticsMeta.statistic_id == "sensor.guard_stat")).scalar()
            cut = time.time() - days * DAY
            return (s.execute(select(func.count()).select_from(Events).where(Events.event_type_id == t, Events.time_fired_ts < cut)).scalar(),
                    s.execute(select(func.count()).select_from(StatisticsShortTerm).where(StatisticsShortTerm.metadata_id == m, StatisticsShortTerm.start_ts < cut)).scalar())
        return job(C.h, g)

    disabled_entity(C, "guard_off1")
    x = await C.fresh(); await C.save(C.pol(rest=400, events=100, stats=100))
    try:
        await x.async_run()
    except Exception as err:  # noqa: BLE001
        ck(False, f"a run failed with an entity that has no rows: {type(err).__name__}: {err}")
    await drain(C.h)
    ev, st = await count(100); ev2, st2 = await count(98)
    ck(ev == 0 and st == 0, f"events/5-minute averages older than 100 days left after a run: {ev} {st}")
    ck(ev2 > 0 and st2 > 0, f"events/5-minute averages younger than 100 days went: {ev2} {st2}")


async def s_run_promises(C):
    """What a run saw counts as promised (README: every deletion is worked out from today and what was promised)."""
    ck = C.ck
    gr = area(C, "Guard late room")
    q = await C.ent("guard_q1")
    x = await C.fresh(); await C.save(C.pol(rest=45, groups=[C.grp("late", 400, ("area", gr))]))
    C.devs.async_update_device(C.made[q], area_id=gr); await asyncio.sleep(0)
    await x.async_run()
    C.devs.async_update_device(C.made[q], area_id=None); await asyncio.sleep(0)
    await later(C.h, x); await x.async_check_limit()
    ck(x.ledger.promises[q].days >= 400 and q in held_ids(x), f"what a run trimmed with (400 days) wasn't promised: {x.ledger.promises[q]}")


# --- the held list ------------------------------------------------------------------------------

async def s_held_more(C):
    ck = C.ck
    gr = area(C, "Guard held")
    h1 = await C.ent("guard_h1", gr)
    others = [await C.ent(f"guard_h{n}", gr, rows=0) for n in range(2, 7)]
    hd = disabled_entity(C, "guard_hd", gr)
    x = await C.fresh(); await C.save(C.pol(rest=45, groups=[C.grp("room", 400, ("area", gr))]))
    for e in (h1, hd, *others):
        C.devs.async_update_device(C.made[e], area_id=None)
    await asyncio.sleep(0); await x.async_check_limit()
    view = {v["id"]: v for v in x.held_view()}
    ck({h1, hd, *others} <= view.keys(), f"setup: held {sorted(view)}")
    ck(view.get(hd, {}).get("rows") == 0, f"an entity without any history shows rows {view.get(hd, {}).get('rows')}")
    p = placeholders(C, "held") or {}
    ck(p.get("count") == str(len(view)) and len(p.get("names", "").split(", ")) == min(5, len(view)), f"held notice: {p}")
    ck(severity(C, "held") == ir.IssueSeverity.WARNING, f"the held notice isn't a warning: {severity(C, 'held')}")
    go = await C.blocked()
    try:
        await x.async_run()  # h1 is kept 400 days: rows older than that are queued
        await x.async_accept_held([{k: view[h1][k] for k in ("id", "promised", "now")}])
    finally:
        go.set()
    await drain(C.h)
    ck(await C.rows_older(h1, 400) > 0, "deletions queued before an accept went ahead after it")


# --- space trims: what is queued, finished and withdrawn ----------------------------------------

async def s_purge_service(C):
    ck = C.ck
    x = await C.fresh(); await C.save(C.pol(rest=36500, events=36500, stats=36500))  # needs 36500, so no purge here deletes anything

    async def call(domain, service, data):
        ir.async_delete_issue(C.h, C.D, "purged_by_other")
        await C.h.services.async_call(domain, service, data, blocking=True); await C.h.async_block_till_done()
        return placeholders(C, "purged_by_other")

    ck(await call("recorder", "purge", {"keep_days": 36500}) is None, "a purge that keeps everything promised gave a notice")
    ck(await call("recorder", "purge", {"keep_days": 36499}) is not None, "setup: a purge past the promises gave no notice")

    async def nothing(_call):
        return None
    C.h.services.async_register("guard_other", "purge", nothing)
    try:
        ck(await call("guard_other", "purge", {"keep_days": 1}) is None, "another integration's purge service counted as the recorder's")
    finally:
        C.h.services.async_remove("guard_other", "purge")
    p = await call("recorder", "purge_entities", {"entity_id": "sensor.guard_nothing"})
    ck(p is not None and p.get("service") == "purge_entities" and p.get("days") == "0", f"purge_entities without keep_days (the recorder's default is 0): {p}")
    with Logs(C) as logs:
        ck(await call("recorder", "purge", {}) is None, "a purge by the recorder's own limit gave a notice")
    ck(not logs.errors(), f"errors from a purge without keep_days: {logs.errors()[:1]}")
    ir.async_delete_issue(C.h, C.D, "purged_by_other")


async def s_purge_callers(C):
    """The notice names automations and scripts that purge, only once something is promised."""
    ck, path = C.ck, f"{CFG}/configuration.yaml"
    before = open(path).read()
    if re.search(r"^script:", before, re.M):
        print("NOTE guard.purge_callers: configuration.yaml already has scripts, skipped", flush=True)
        return
    block = "script:\n" + "".join(f"  guard_clean_{n}:\n    alias: Guard cleaner {n}\n    sequence: [{{action: recorder.purge, data: {{keep_days: 1}}}}]\n" for n in range(1, 10))
    block += '  guard_noname:\n    alias: ""\n    sequence: [{action: recorder.purge, data: {keep_days: 1}}]\n'
    open(path, "w").write(before + ("" if before.endswith("\n") else "\n") + block)
    try:
        if "script" in C.h.config.components:
            await C.h.services.async_call("script", "reload", {}, blocking=True)
        else:
            from homeassistant import config as conf_util
            from homeassistant.setup import async_setup_component
            await async_setup_component(C.h, "script", await conf_util.async_hass_config_yaml(C.h))
        await C.h.async_block_till_done()
        x = await C.fresh()
        ck(not C.issue("purge_callers"), "purging scripts shown while nothing is promised")
        await C.save(C.pol(rest=400))
        found = x.purge_callers(); p = placeholders(C, "purge_callers") or {}
        ck("script.guard_noname" in found and "" not in found, f"a script without a name isn't shown by its entity id: {found}")
        ck(len(found) >= 10 and len(p.get("names", "").split(", ")) == 8, f"the notice should name 8 of {len(found)}: {p}")
    finally:
        open(path, "w").write(before)
        if "script" in C.h.config.components:
            await C.h.services.async_call("script", "reload", {}, blocking=True); await C.h.async_block_till_done()
        x = C.m(); ck(not any("guard" in n.lower() for n in x.purge_callers()), f"cleanup: the test scripts stayed: {x.purge_callers()}")
        await x.async_check_limit()


# --- the version check: a dead man's switch ---------------------------------------------------------

async def s_version_check(C):
    """Trimming only on a Home Assistant month that is on a list of checked versions that is still good: the one shipped (TESTED, good
    until TESTED_UNTIL) or the project's, fetched daily. Otherwise "untested" or "expired": nothing is queued, a notice says why, and
    Advanced's trim_untested lets it trim anyway. The disk warnings go on regardless."""
    ck, mod = C.ck, C.mod; e = await C.ent("guard_ver")
    real_version, real_until, real_session = mod.HA_VERSION, mod.TESTED_UNTIL, mod.async_get_clientsession
    today = dt_util.now().date(); past, future = (today - timedelta(days=1)).isoformat(), (today + timedelta(days=30)).isoformat()

    async def queued(x):
        """Does the gate hand anything over now? (Logbook events and averages are always handed over when it does.)"""
        await drain(C.h); x._queue(dt_util.utcnow()); n = x._permit.open; await drain(C.h); return n > 0

    try:
        x = await C.fresh(); await C.save(C.pol(rest=200)); await later(C.h, x); x._tested = {}
        # each release line has its own list, so a later release's checks never vouch for this one
        const = sys.modules[f"custom_components.{C.D}.const"]; line = getattr(const, "RELEASE_LINE", None); version = json.load(open(f"{CFG}/custom_components/{C.D}/manifest.json"))["version"]
        ck(line and mod.TESTED_URL == const.TESTED_URL and mod.TESTED_URL.endswith(f"/main/tested/{line}.json") and version.startswith(f"{line}."),
           f"not this release line's list: {mod.TESTED_URL}, release line {line}, version {version}")
        month = ".".join(mod.HA_VERSION.split(".")[:2])
        ck(month in mod.TESTED and mod.TESTED_UNTIL >= today.isoformat(), f"setup: {mod.HA_VERSION} isn't shipped as checked until {mod.TESTED_UNTIL}")
        ck(x.version_problem is None and not x.untested and x.waits() is None and await queued(x), f"the shipped month before TESTED_UNTIL doesn't trim: {x.version_problem} {x.waits()}")
        ck(x.overview()["version"]["problem"] is None, f"the page hears of a problem: {x.overview()['version']}")
        # the shipped list ran out and nothing newer was fetched
        mod.TESTED_UNTIL = past; await x.async_check_limit()
        ck(x.version_problem == "expired" and x.untested and C.issue("untested_version") and "run out" in (x.waits() or ""), f"after TESTED_UNTIL: {x.version_problem} {x.waits()}")
        ck(not await queued(x), "something was queued after TESTED_UNTIL"); await C.refused(x.async_run(), "run out")
        ck("run out" in (placeholders(C, "untested_version") or {}).get("why", ""), f"the notice doesn't say why: {placeholders(C, 'untested_version')}")
        # ...until the project's list comes, naming this month and still good
        x._tested = {"versions": [month], "valid_until": future}; await x.async_check_limit()
        ck(x.version_problem is None and await queued(x) and not C.issue("untested_version"), f"a fetched list that names {month} and is good: {x.version_problem}")
        x._tested = {"versions": [month], "valid_until": past}; ck(x.version_problem == "expired", f"a fetched list that ran out: {x.version_problem}")
        mod.TESTED_UNTIL = real_until; x._tested = {}
        # another month of Home Assistant
        mod.HA_VERSION = "2099.1.0"; await x.async_check_limit()
        ck(x.version_problem == "untested" and x.untested and C.issue("untested_version") and not await queued(x), f"an unchecked month: {x.version_problem}, notice {C.issue('untested_version')}")
        await C.refused(x.async_run(), "hasn't been checked")
        x._tested = {"versions": ["2099.1"], "valid_until": future}; ck(x.version_problem is None and await queued(x), f"a fetched list that names 2099.1: {x.version_problem}")
        x._tested = {"versions": ["2099.2"], "valid_until": future}; ck(x.version_problem == "untested", f"a fetched list of other months: {x.version_problem}")
        # the person's switch in Advanced
        await C.save(C.pol(rest=200, trim_untested=True)); await x.async_check_limit()
        ck(x.policy["trim_untested"] is True and x.version_problem == "untested" and not x.untested and x.waits() is None and await queued(x) and not C.issue("untested_version"),
           f"trim_untested doesn't trim on an unchecked month: {x.waits()}")
        await C.save(C.pol(rest=200)); ck(x.untested and not await queued(x), "trim_untested stays on after it was saved off")
        # the fetch: once a day, nothing but a GET, a bad reply changes nothing, and what came is kept over a restart
        asked = []
        class Reply:
            def __init__(self, body): self.body = body
            def raise_for_status(self): pass
            async def json(self, content_type=None): return self.body
        class Session:
            sent = []
            def __init__(self, body): self.body = body
            async def get(self, url, headers=None): asked.append(url); self.sent.append(headers); return Reply(self.body)
        mod.async_get_clientsession = lambda _h: Session({"versions": ["2099.1"], "valid_until": future})
        x._tested = {}; await x._fetch_tested()
        ck(asked == [mod.TESTED_URL] and x._tested.get("versions") == ["2099.1"] and x._tested.get("fetched") and x.version_problem is None, f"fetched {asked}: {x._tested}")
        ck(Session.sent == [{"User-Agent": "History Tiers"}], f"the request says more than it should: {Session.sent}")
        await x._fetch_tested(); ck(len(asked) == 1, f"fetched again within the day: {len(asked)}")
        # while this version isn't on a list it asks again every hour, not after 20 hours; once it is, daily again
        mod.async_get_clientsession = lambda _h: Session({"versions": ["2099.2"], "valid_until": future})
        x._tested = {**x._tested, "fetched": (dt_util.utcnow() - timedelta(days=1)).isoformat()}; await x._fetch_tested()
        ck(len(asked) == 2 and x.version_problem == "untested", f"setup: a list without this version: {len(asked)} fetches, {x.version_problem}")
        await x._fetch_tested(); ck(len(asked) == 3, f"this version isn't on the list, yet it waits 20 hours to ask again: {len(asked)} fetches")
        mod.async_get_clientsession = lambda _h: Session({"versions": ["2099.1"], "valid_until": future})
        await x._fetch_tested(); ck(len(asked) == 4 and x.version_problem is None, f"the list named it, yet: {len(asked)} fetches, {x.version_problem}")
        await x._fetch_tested(); ck(len(asked) == 4, f"listed now, and still asked every hour: {len(asked)} fetches")
        mod.async_get_clientsession = lambda _h: Session({"versions": "2099.1", "valid_until": future})
        x._tested = {**x._tested, "fetched": (dt_util.utcnow() - timedelta(days=1)).isoformat()}; await x._fetch_tested()
        ck(len(asked) == 5 and x._tested.get("versions") == ["2099.1"], f"a malformed reply replaced the list: {x._tested}")
        await x._save(); ck(((await C.store()).get("tested") or {}).get("versions") == ["2099.1"], f"the list isn't written down: {(await C.store()).get('tested')}")
        x = await C.reload(); ck(x._tested.get("versions") == ["2099.1"] and x.version_problem is None, f"the fetched list was lost at a restart: {x._tested}")
        # what a list must look like
        bad = (None, [], "x", {"versions": "2026.12", "valid_until": future}, {"versions": [2026.12], "valid_until": future}, {"versions": ["2026.12"]},
               {"versions": ["2026.12"], "valid_until": "2027-1-1"}, {"versions": ["2026.12"], "valid_until": "2027-13-01"}, {"versions": ["2026.12"], "valid_until": 20270101})
        for raw in bad:
            ck(mod._tested_list(raw) is None, f"a malformed list is taken: {raw!r} -> {mod._tested_list(raw)}")
        good = mod._tested_list({"versions": ["2026.12", "2027.1"], "valid_until": "2027-01-31", "fetched": "2026-12-20T00:00:00+00:00", "other": 1})
        ck(good == {"versions": ["2026.12", "2027.1"], "valid_until": "2027-01-31", "fetched": "2026-12-20T00:00:00+00:00"}, f"a good list: {good}")
    finally:
        mod.HA_VERSION, mod.TESTED_UNTIL, mod.async_get_clientsession = real_version, real_until, real_session
    await C.fresh()


# --- logs ---------------------------------------------------------------------------------------

async def s_logs(C):
    ck = C.ck
    e = await C.ent("guard_lg1")
    x = await C.fresh(); await C.save(C.pol(rest=365))
    with Logs(C) as logs:
        x = await C.reload(limit=60)
    said = logs.warnings(f"custom_components.{C.D}.manager")
    ck(any("paused" in w for w in said) and not any("clock" in w for w in said), f"the pause warning without a clock jump: {said}")
    x = await C.fresh(); await C.save(C.pol(rest=400))
    with Logs(C) as logs:
        await x.async_run(); await drain(C.h); await settle(C)
    ck(not logs.errors(), f"errors when a run finished: {logs.errors()[:1]}")
    ck(await C.rows_older(e, 400) == 0, "setup: the run didn't trim")


SCENARIOS = [s_version_check, s_limit_off, s_locked, s_limit_lowered, s_paused_after_off, s_broken_notices, s_broken_limit, s_broken_save,
             s_unarmed_first_on, s_unarmed_file, s_clock, s_clock_during_run, s_run_refusals, s_print, s_shorter_save, s_own_rules, s_ids,
             s_events_and_gone, s_run_promises, s_held_more, s_purge_service, s_purge_callers,
             s_logs]
