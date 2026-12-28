"""engine: the database side (sizes, counts, the queued trim and its permit), the entry points in __init__.py and the websocket replies.

Expected values come from the docstrings, the README and hand arithmetic on rows seeded here. Seeded rows sit at fixed ages, and where a
boundary matters the clock is held still so a row can sit exactly on the cut-off.
"""
from harness import *
import sqlite3, types
from homeassistant.components import frontend
from homeassistant.components.recorder.db_schema import EventData
from homeassistant.config_entries import ConfigEntryState
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.storage import Store

D = "history_tiers"
DAY = 86400


# --- helpers ------------------------------------------------------------------------------------

class _at:
    """The clock stands still at T (a moment that just passed), so a row can sit exactly on a cut-off."""

    def __init__(self, T):
        self.T = T

    def __enter__(self):
        self.real = dt_util.utcnow; dt_util.utcnow = lambda: self.T; return self.T

    def __exit__(self, *_a):
        dt_util.utcnow = self.real


async def states_for(C, eid, stamps, state="1"):
    """History for a name that has no state and no registry entry: rows at the given times."""
    def f(s):
        mid = s.execute(select(StatesMeta.metadata_id).where(StatesMeta.entity_id == eid)).scalar()
        if mid is None:
            mm = StatesMeta(entity_id=eid); s.add(mm); s.flush(); mid = mm.metadata_id
        s.add_all([States(metadata_id=mid, state=state if isinstance(state, str) else state(k), last_updated_ts=ts) for k, ts in enumerate(stamps)])
    await job(C.h, f)


async def rows_of(C, eid, older=None):
    def f(s):
        q = select(func.count()).select_from(States).join(StatesMeta, States.metadata_id == StatesMeta.metadata_id).where(StatesMeta.entity_id == eid)
        return s.execute(q.where(States.last_updated_ts < older) if older is not None else q).scalar()
    return await job(C.h, f)


async def events_for(C, etype, stamps, data=True):
    """Events of our own type at the given times, each with its own event data (as real events have)."""
    def f(s):
        t = s.execute(select(EventTypes.event_type_id).where(EventTypes.event_type == etype)).scalar()
        if t is None:
            et = EventTypes(event_type=etype); s.add(et); s.flush(); t = et.event_type_id
        ids = []
        for k, ts in enumerate(stamps):
            did = None
            if data:
                ed = EventData(shared_data=json.dumps({"engine": etype, "k": k}), hash=(hash((etype, k)) & 0xFFFFFFFF)); s.add(ed); s.flush(); did = ed.data_id
            ev = Events(event_type_id=t, time_fired_ts=ts, origin_idx=0, data_id=did); s.add(ev); s.flush(); ids.append(ev.event_id)
        return ids
    return await job(C.h, f)


async def events_left(C, etype, older=None):
    def f(s):
        t = s.execute(select(EventTypes.event_type_id).where(EventTypes.event_type == etype)).scalar()
        q = select(func.count()).select_from(Events).where(Events.event_type_id == t)
        return s.execute(q.where(Events.time_fired_ts < older) if older is not None else q).scalar()
    return await job(C.h, f)


async def data_left(C, etype):
    """Event data rows of our own events: they belong to the event and go with it."""
    def f(s):
        return s.execute(select(func.count()).select_from(EventData).where(EventData.shared_data.like(f'%"engine": "{etype}"%'))).scalar()
    return await job(C.h, f)


async def all_events_older(C, ts, unlinked=False):
    def f(s):
        q = select(func.count()).select_from(Events).where(Events.time_fired_ts < ts)
        if unlinked:
            from sqlalchemy import exists
            q = q.where(~exists().where(States.event_id == Events.event_id))
        return s.execute(q).scalar()
    return await job(C.h, f)


async def stats_for(C, sid, stamps):
    def f(s):
        mid = s.execute(select(StatisticsMeta.id).where(StatisticsMeta.statistic_id == sid)).scalar()
        if mid is None:
            st = StatisticsMeta(statistic_id=sid, source="recorder", unit_of_measurement="W", has_mean=True, has_sum=False, name=None); s.add(st); s.flush(); mid = st.id
        s.add_all([StatisticsShortTerm(metadata_id=mid, start_ts=ts, created_ts=time.time(), mean=1.0) for ts in stamps])
    await job(C.h, f)


async def stats_left(C, sid=None, older=None):
    def f(s):
        q = select(func.count()).select_from(StatisticsShortTerm)
        if sid is not None:
            q = q.where(StatisticsShortTerm.metadata_id == s.execute(select(StatisticsMeta.id).where(StatisticsMeta.statistic_id == sid)).scalar())
        return s.execute(q.where(StatisticsShortTerm.start_ts < older) if older is not None else q).scalar()
    return await job(C.h, f)


async def settle(C, p):
    """Until every deletion handed over with this permit has finished. drain() alone can return while a task that puts itself back in
    the queue is running (it isn't in the backlog at that moment), so wait for the permit's count of open tasks too (bounded)."""
    await drain(C.h)
    for _ in range(60):
        if p.open == 0:
            break
        await drain(C.h)
    for _ in range(3):
        await asyncio.sleep(0)
    await C.h.async_block_till_done()


def ws_asker(C):
    from homeassistant.components.websocket_api.connection import ActiveConnection
    import logging
    out = []

    async def ask(user, n, **kw):
        """All replies to one command, once Home Assistant and the recorder have nothing left to do."""
        out.clear(); ActiveConnection(logging.getLogger("ws"), C.h, out.append, user, None, "127.0.0.1").async_handle({"id": 1, "type": n if "/" in n or n == "get_panels" else f"{D}/{n}", **kw})
        await C.h.async_block_till_done(); await drain(C.h)
        for _ in range(300):
            if out:
                break
            await asyncio.sleep(.01)
        await C.h.async_block_till_done()
        return [json.loads(m) if isinstance(m, (bytes, str)) else m for m in out]
    return ask


async def admin(C, name):
    return await C.h.auth.async_create_user(name, group_ids=["system-admin"])


def entry(C):
    return C.h.config_entries.async_get_entry("e1")


def sqlite_now(C):
    """page_size, page_count and freelist_count of the database file, read on a connection of our own, and the file sizes."""
    path = make_url_db(C)
    con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        ps, pc, fl = (con.execute(f"PRAGMA {p}").fetchone()[0] for p in ("page_size", "page_count", "freelist_count"))
    finally:
        con.close()
    side = sum(os.path.getsize(path + x) for x in ("-wal", "-shm") if os.path.exists(path + x))
    return ps, pc, fl, side, path


def make_url_db(C):
    from sqlalchemy.engine import make_url
    return make_url(C.i.db_url).database


# --- __init__.py: async_setup ------------------------------------------------------------------

def fake_hass(entries):
    """Just enough of Home Assistant to watch what async_setup asks for."""
    calls = {"flows": [], "static": [], "services": []}

    async def nothing():
        return None

    def init(domain, context=None, data=None):
        calls["flows"].append((domain, context, data)); return nothing()

    async def static(configs):
        calls["static"].extend(configs)

    hs = types.SimpleNamespace(data={})
    hs.config_entries = types.SimpleNamespace(async_entries=lambda *a, **k: list(entries), flow=types.SimpleNamespace(async_init=init))
    hs.async_create_task = lambda coro, *a, **k: coro.close()
    hs.http = types.SimpleNamespace(async_register_static_paths=static)
    hs.services = types.SimpleNamespace(async_register=lambda domain, service, *a, **k: calls["services"].append((domain, service)))
    return hs, calls


async def s_setup_hook(C):
    """The page is the only way to set it up: a history_tiers block in configuration.yaml starts nothing; the page and run_now are there."""
    for entries, config in (([], {D: {"enabled": True}}), ([entry(C)], {D: {"enabled": True}}), ([], {}), ([entry(C)], {})):
        hs, calls = fake_hass(entries)
        await C.comp.async_setup(hs, config)
        what = f"{'an entry' if entries else 'no entry'}, {'YAML' if config else 'no YAML'}"
        C.ck(not calls["flows"] and not any("yaml" in str(k) for k in hs.data), f"{what}: flows {calls['flows']}, data {list(hs.data)}")
        C.ck((D, "run_now") in calls["services"], f"{what}: no run_now service")
        C.ck(any(getattr(s, "url_path", None) == f"/{D}" and os.path.exists(os.path.join(s.path, "panel.js")) for s in calls["static"]), f"{what}: the page's files aren't served: {calls['static']}")
    # and in the real Home Assistant: the page's script is served
    import aiohttp
    try:
        async with aiohttp.ClientSession() as web, web.get(f"http://127.0.0.1:{C.h.http.server_port or 8123}/{D}/panel.js") as r:
            status, body = r.status, await r.read()
    except Exception as err:  # noqa: BLE001
        status, body = repr(err), b""
    C.ck(status == 200 and len(body) > 100, f"/{D}/panel.js: {status}")


async def run_now(h):
    """None when the service ran, else what it said."""
    try:
        await h.services.async_call(D, "run_now", {}, blocking=True)
    except ServiceValidationError as err:
        return f"refused: {err}"
    except Exception as err:  # noqa: BLE001
        return f"failed: {type(err).__name__}: {err}"
    return None


async def s_run_service(C):
    """history_tiers.run_now runs a trim, says why it can't, and says when the integration isn't loaded."""
    h = C.h; w = await C.ent("engine_svc")
    x = await C.fresh(); await C.save(C.pol(rest=300))
    said = await run_now(h); await settle(C, x._permit)
    C.ck(said is None and x.last_run is not None and await C.rows_older(w, 301) == 0 and await C.rows_older(w, 290) > 0, f"run_now didn't trim: {said}, last run {x.last_run}")
    await x.async_set_policy(C.pol(on=False, rest=300), x.rev)
    said = await run_now(h); C.ck(said is not None and said.startswith("refused") and "turned off" in said, f"run_now with trimming off: {said}")
    await C.unload()
    said = await run_now(h); C.ck(said is not None and said.startswith("refused") and "isn't set up" in said, f"run_now while not loaded: {said}")
    await C.setup()


# --- __init__.py: entry setup and unload --------------------------------------------------------

async def s_panel(C):
    """The page is in the sidebar while loaded, gone after unloading, and a page someone else put at that address stays theirs."""
    h = C.h; ask = ws_asker(C); adm = await admin(C, "eng_panel")
    async def panels():
        r = await ask(adm, "get_panels"); return (r[-1].get("result") or {}) if r else {}
    x = await C.fresh()
    C.ck(entry(C).state is ConfigEntryState.LOADED, f"not loaded: {entry(C).state}")
    C.ck("history-tiers" in await panels() and x.page, "the page isn't in the sidebar")
    # platforms that can't be unloaded: nothing is taken away, the manager keeps working
    async def fail(*_a, **_k):
        return False
    h.config_entries.async_unload_platforms = fail
    try:
        res = await C.comp.async_unload_entry(h, entry(C))
    finally:
        del h.config_entries.async_unload_platforms
    C.ck(res is False and h.data.get(D) is x and "history-tiers" in await panels(), f"a failed unload still took things away: {res}, manager {h.data.get(D) is x}")
    await C.unload()
    C.ck("history-tiers" not in await panels(), "the page stays after unloading")
    C.ck(h.data.get(D) is None, "the manager stays after unloading")
    frontend.async_register_built_in_panel(h, "iframe", sidebar_title="Someone else", frontend_url_path="history-tiers", config={"url": "http://127.0.0.1/x"})
    try:
        x = await C.setup(); C.ck(entry(C).state is ConfigEntryState.LOADED and not x.page, "with the address taken, the protection didn't load")
        await C.unload(); C.ck((await panels()).get("history-tiers", {}).get("component_name") == "iframe", "unloading removed someone else's page")
    finally:
        frontend.async_remove_panel(h, "history-tiers")
    x = await C.setup(); C.ck(x.page and "history-tiers" in await panels(), "the page didn't come back")


async def s_note_on_unload(C):
    """README: promises are written down before every reload or stop."""
    h = C.h; mv = await C.ent("engine_mv")
    x = await C.fresh(); await C.save(C.pol(rest=45, groups=[C.grp("room", 400, ("area", C.two))]))
    C.ck((await C.store())["ledger"].get(mv, [0])[0] == 45, "setup")
    C.devs.async_update_device(C.made[mv], area_id=C.two); await asyncio.sleep(0)
    await C.unload()  # well within the few seconds the move would otherwise wait
    C.ck((await C.store())["ledger"].get(mv, [0])[0] >= 400, f"a move just before unloading isn't written down: {(await C.store())['ledger'].get(mv)}")
    C.devs.async_update_device(C.made[mv], area_id=None); await C.setup()


# --- websocket.py -------------------------------------------------------------------------------

async def s_ws_replies(C):
    """Every command answers once, with what the page needs: an overview after changes, the run after a run."""
    h = C.h; ask = ws_asker(C); adm = await admin(C, "eng_ws")
    await C.unload()
    r = await ask(adm, "overview"); C.ck(len(r) == 1 and r[0].get("error", {}).get("code") == "not_loaded", f"not loaded: {str(r)[:200]}")
    x = await C.setup()
    r = await ask(adm, "save", policy=C.pol(on=False, rest=77), rev=x.rev)
    C.ck(len(r) == 1 and (r[0].get("result") or {}).get("policy", {}).get("default_days") == 77 and r[0]["result"].get("rev") == x.rev, f"save reply: {str(r)[:200]}")
    w = await C.ent("engine_wsrun"); x = await C.fresh(); await C.save(C.pol(rest=300))
    r = await ask(adm, "run", rev=x.rev); await settle(C, x._permit)
    C.ck(len(r) == 1 and r[0].get("result") == x.last_run and (x.last_run or {}).get("states", 0) > 0 and await C.rows_older(w, 301) == 0, f"run reply: {str(r)[:200]}")
    e1 = await C.ent("engine_h1", C.two); e2 = await C.ent("engine_h2", C.two)
    x = await C.fresh(); await C.save(C.pol(rest=45, groups=[C.grp("room", 400, ("area", C.two))]))
    for e in (e1, e2):
        C.devs.async_update_device(C.made[e], area_id=C.one)
    await asyncio.sleep(0); await x.async_check_limit()
    view = {v["id"]: v for v in x.held_view()}; C.ck({e1, e2} <= view.keys(), f"setup: held {list(view)}")
    r = await ask(adm, "accept_held", shown=[{k: view[e1][k] for k in ("id", "promised", "now")}], answer=(await ask(adm, "held_cost", ids=[e1]))[0]["result"]["answer"]); res = (r[0].get("result") or {}) if r else {}
    held = [v["id"] for v in res.get("held", [])]
    C.ck(x.ledger.promises[e1].days < 400 and e1 not in held and e2 in held, f"accept: {x.ledger.promises[e1]}, reply held {held}")
    for e in (e1, e2):
        C.devs.async_update_device(C.made[e], area_id=C.two)


# --- engine.py: sizes ---------------------------------------------------------------------------

async def s_read_size(C):
    """The database's size is its pages plus its write-ahead log; reusable room is its free pages and that log; the disk is the one it is on."""
    h = C.h; i = C.i
    x = await C.fresh()
    await states_for(C, "sensor.engine_free", [time.time() - 10 * DAY] * 4000, state="x" * 250)
    def gone(s):
        mid = s.execute(select(StatesMeta.metadata_id).where(StatesMeta.entity_id == "sensor.engine_free")).scalar()
        s.query(States).filter(States.metadata_id == mid).delete()
    await job(h, gone); await drain(h)
    real_wal, real_url = mod_engine(C).database_usage._sqlite_wal_bytes, i.db_url
    go = await C.blocked()
    try:
        await x.async_check_space(); sz = x.overview()["space"]["size"]
        ps, pc, fl, side, path = await h.async_add_executor_job(sqlite_now, C); du = shutil.disk_usage(os.path.dirname(path))
        C.ck(fl > 0, f"setup: no free pages ({fl})")
        C.ck(sz["file"] == pc * ps + side, f"file {sz['file']}, pages {pc}x{ps} + log {side}")
        C.ck(sz["reusable"] == fl * ps + side, f"reusable {sz['reusable']}, free pages {fl}x{ps} + log {side}: the log isn't history")
        C.ck(sz["disk_total"] == du.total and abs((sz["disk_free"] or 0) - du.free) < 2e8, f"disk {sz['disk_total']}/{sz['disk_free']}, really {du.total}/{du.free}")
        mod_engine(C).database_usage._sqlite_wal_bytes = lambda _s: None  # as for a database without a log file
        await x.async_check_space(); C.ck(x.size.file == pc * ps, f"without a log: {x.size.file} instead of {pc * ps}")
        mod_engine(C).database_usage._sqlite_wal_bytes = real_wal
        other = shutil.disk_usage("/dev/shm"); C.ck(other.total != du.total, "setup: /dev/shm is the same disk")
        i.db_url = "sqlite:////dev/shm/engine_elsewhere.db"  # a database file on another disk
        await x.async_check_space(); C.ck(x.size.disk_total == other.total, f"database on another disk: measured {x.size.disk_total}, that disk has {other.total}")
        i.db_url = "sqlite://"  # no file at all
        try:
            await x.async_check_space(); C.ck(x.size.disk_total == du.total, f"database without a file: {x.size.disk_total}")
        except Exception as err:  # noqa: BLE001
            C.ck(False, f"database without a file: {type(err).__name__}: {err}")
    finally:
        mod_engine(C).database_usage._sqlite_wal_bytes, i.db_url = real_wal, real_url; go.set()
    await drain(h)
    # a repack by hand, as the messages say (no Repack now any more)
    await h.services.async_call("recorder", "purge", {"keep_days": 36500, "repack": True}, blocking=True); await h.async_block_till_done(); await drain(h)
    ps, pc, fl, side, path = await h.async_add_executor_job(sqlite_now, C)
    C.ck(fl == 0, f"a repack left {fl} free pages")
    go = await C.blocked()
    try:
        await x.async_check_space(); sz = x.overview()["space"]["size"]; ps, pc, fl, side, path = await h.async_add_executor_job(sqlite_now, C)
        C.ck(fl == 0 and sz["reusable"] == side and sz["file"] == pc * ps + side, f"after a repack: reusable {sz['reusable']}, file {sz['file']} vs {pc * ps + side}")
    finally:
        go.set()
    await drain(h)


def mod_engine(C):
    return C.mod.engine


# --- engine.py: counting rows -------------------------------------------------------------------

async def s_usage(C):
    """Per entity: rows, bytes (the recorder's usage report: states plus attributes), rows a day over the last week, oldest row."""
    h = C.h; now = time.time()
    u = {n: f"sensor.engine_u{n}" for n in range(1, 6)}
    await states_for(C, u[1], [now - d * DAY - 43200 for d in range(500)])
    await states_for(C, u[2], [now - d * DAY - 43200 for d in range(10, 200)])  # nothing in the last week
    for n in (3, 4, 5):
        await states_for(C, u[n], [now - d * DAY - 43200 for d in range(20)])
    def legacy(s):  # a row from before entity ids moved to their own table: no metadata id
        s.add(States(metadata_id=None, state="old", last_updated_ts=now - 3 * DAY))
    await job(h, legacy)
    du = mod_engine(C).database_usage; real = du.get_database_usage
    report = {u[1]: (1000, 234), u[2]: (None, None), u[3]: (None, 50), u[4]: (70, None)}  # u5 isn't in the report at all

    def fake(instance):
        r = real(instance)
        ents = [e for e in r["entities"] if e["entity_id"] not in u.values()]
        ents += [{"entity_id": e, "states": 1, "states_bytes": sb, "attributes_bytes": ab} for e, (sb, ab) in report.items()]
        return {**r, "entities": ents}
    du.get_database_usage = fake
    try:
        x = await C.fresh(); await x.async_refresh(); rows = {r["id"]: r for r in x.overview()["entities"]}
    except Exception as err:  # noqa: BLE001
        rows = {}; C.ck(False, f"counting failed: {type(err).__name__}: {err}")
    finally:
        du.get_database_usage = real
        def clean(s):
            s.query(States).filter(States.metadata_id.is_(None), States.state == "old").delete()
        await job(h, clean)
    want = {1: (500, 1.0, 1234), 2: (190, 0.0, 0), 3: (20, 1.0, 50), 4: (20, 1.0, 70), 5: (20, 1.0, 0)}
    for n, (count, day, size) in want.items():
        r = rows.get(u[n], {})
        C.ck((r.get("rows"), r.get("day"), r.get("bytes")) == (count, day, size), f"{u[n]}: rows/day/bytes {(r.get('rows'), r.get('day'), r.get('bytes'))}, expected {(count, day, size)}")
    C.ck(abs((rows.get(u[1], {}).get("oldest") or 0) - (now - 499 * DAY - 43200)) < 1e-3, f"oldest row of {u[1]}: {rows.get(u[1], {}).get('oldest')}")


# --- engine.py: trimming ------------------------------------------------------------------------

def batch_first(prefix, lead):
    """Entity names that make Python walk a set of them plus `lead` starting with `lead`, whatever order they were added in. Set
    order follows the string hashes of this process, so: names whose first slot is above lead's, for the table size that a set of
    that many gets (8, 32, 128, 512 slots), checked in four orders. None in the rare process where lead sits too high every time."""
    for m, mask in ((1, 7), (5, 31), (20, 127), (77, 511)):
        low, names, used = hash(lead) & mask, [], set()
        for k in range(5000):
            c = f"{prefix}{k}"; slot = hash(c) & mask
            if slot > low and slot not in used:
                names.append(c); used.add(slot)
                if len(names) == m:
                    break
        if len(names) == m and all(next(iter(frozenset(o))) == lead for o in ([lead, *names], [*names, lead], [lead, *names[::-1]], [*names[::-1], lead])):
            return names
    return None


async def s_shared(C):
    """Logbook events and 5-minute averages are trimmed to their own keep times, exactly what the preview counted, nothing newer.

    Events 100 days, averages 50, one entity 100 days, everything else 100 years. Rows sit at d + 0.5 days, plus rows exactly on the
    cut-off: "older than" is strict, as in the recorder's own purge.
    """
    h = C.h; T = dt_util.utcnow(); t = T.timestamp()
    # entities kept 100 days share a batch with the logbook events (also 100 days); these names come after the events in it
    names = batch_first("sensor.engine_b", "!events")
    if names is None:
        print("engine.shared: no names come after !events in a set in this process; that part is skipped this time", flush=True); names = ["sensor.engine_b"]
    eb, more = names[0], names[1:]  # eb has the rows on the cut-off
    await states_for(C, eb, [t - d * DAY - 43200 for d in range(300)] + [t - 100 * DAY, t - 100 * DAY - 1, t - 100 * DAY + 1])
    for e in more:
        await states_for(C, e, [t - d * DAY - 43200 for d in range(150)])
    await events_for(C, "engine_ev", [t - d * DAY - 43200 for d in range(200)] + [t - 100 * DAY, t - 100 * DAY + 1])
    await stats_for(C, "sensor.engine_stat", [t - d * DAY - 43200 for d in range(120)] + [t - 50 * DAY])
    raw = C.pol(rest=36500, events=100, stats=50, groups=[C.grp("engb", 100, ("entity", eb)), C.grp("engc", 100, *(("entity", e) for e in more))] if more else [C.grp("engb", 100, ("entity", eb))])
    x = await C.fresh(); await C.save(raw)
    p0 = await x.async_preview(C.pol(rest=36500, events=36500, stats=36500, groups=[C.grp("engb", 36500, ("entity", eb))]))
    C.ck(p0["events"] == 0 and p0["stats"] == 0 and p0["total"] == 0, f"nothing is 100 years old, preview says {p0['events']} events, {p0['stats']} averages, {p0['total']} rows")
    ev_old, st_old = await all_events_older(C, t - 100 * DAY), await stats_left(C, older=t - 50 * DAY)
    with _at(T):  # the preview and the run see the clock at T, so the rows placed on the cut-off are exactly on it
        p = await x.async_preview(raw)
        C.ck(p["events"] == ev_old and p["stats"] == st_old, f"preview: {p['events']} events / {p['stats']} averages, older than the cut-offs are {ev_old} / {st_old}")
        C.ck(p["total"] == 201 + 50 * len(more) and p["groups"].get("engb") == 201, f"preview: {p['total']} rows, {p['groups']}; {201 + 50 * len(more)} are older than 100 days")
        out = await x.async_run()
    await settle(C, x._permit)
    C.ck(out["events"] == ev_old and out["stats"] == st_old and out["states"] == 201 + 50 * len(more), f"run said {out}")
    C.ck(await events_left(C, "engine_ev") == 102 and await events_left(C, "engine_ev", t - 100 * DAY) == 0, f"events left {await events_left(C, 'engine_ev')}, expected 102 (100 days and the two on or after the cut-off)")
    C.ck(await all_events_older(C, t - 100 * DAY) == 0, "events older than 100 days are left")
    C.ck(await data_left(C, "engine_ev") == await events_left(C, "engine_ev"), f"event data of deleted events is left: {await data_left(C, 'engine_ev')} for {await events_left(C, 'engine_ev')} events")
    C.ck(await stats_left(C, "sensor.engine_stat") == 51 and await stats_left(C, older=t - 50 * DAY) == 0, f"averages left {await stats_left(C, 'sensor.engine_stat')}, expected 51")
    C.ck(await rows_of(C, eb) == 102 and await rows_of(C, eb, t - 100 * DAY) == 0, f"{eb}: {await rows_of(C, eb)} rows left, expected 102")
    for e in more:  # rows at d + 0.5 days, d < 150: 100 stay
        C.ck(await rows_of(C, e) == 100, f"{e}: {await rows_of(C, e)} rows left, expected 100")


async def s_withdrawn(C):
    """Deletions still queued stop when the settings change: also logbook events and 5-minute averages."""
    h = C.h; t = time.time()
    await events_for(C, "engine_wd", [t - d * DAY - 43200 for d in range(200)], data=False)
    await stats_for(C, "sensor.engine_wd_stat", [t - d * DAY - 43200 for d in range(120)])
    x = await C.fresh(); await C.save(C.pol(rest=36500, events=100, stats=50))
    go = await C.blocked()
    try:
        await x.async_run(); p = x._permit
        await x.async_set_policy(C.pol(on=False, rest=36500, events=100, stats=50), x.rev); C.ck(not p.valid, "setup: the change didn't withdraw")
    finally:
        go.set()
    await settle(C, p)
    C.ck(await events_left(C, "engine_wd") == 200 and await stats_left(C, "sensor.engine_wd_stat") == 120, f"withdrawn deletions happened: {await events_left(C, 'engine_wd')} events, {await stats_left(C, 'sensor.engine_wd_stat')} averages left")


async def s_legacy(C):
    """engine._loose: in databases from before mid-2022 old states can hang on their event; those events stay. Others go as usual."""
    h = C.h; i = C.i; real_bind = i.max_bind_vars; t = time.time()
    def linked(s):
        return s.execute(select(func.max(States.event_id))).scalar()
    C.ck(await job(h, linked) is None, "setup: states with an event id already")
    x = await C.fresh(); await C.save(C.pol(rest=36500, events=100, stats=36500))
    i.use_legacy_events_index = True  # an old database whose index is still there
    try:
        # the index is there, but no state hangs on an event any more: the recorder's normal purge, event data included
        await events_for(C, "engine_leg1", [t - d * DAY - 43200 for d in range(200)])
        await x.async_run(); await settle(C, x._permit)
        C.ck(await events_left(C, "engine_leg1") == 100 and await data_left(C, "engine_leg1") == 100, f"index without old states: {await events_left(C, 'engine_leg1')} events, {await data_left(C, 'engine_leg1')} data rows left, expected 100 each")
        # now one old state hangs on an old event
        T = dt_util.utcnow(); t = T.timestamp()
        await events_for(C, "engine_leg2", [t - d * DAY - 43200 for d in range(200)] + [t - 100 * DAY], data=False)
        lid = (await events_for(C, "engine_leg2", [t - 300 * DAY], data=False))[0]
        def hang(s):
            mm = StatesMeta(entity_id="sensor.engine_legacy"); s.add(mm); s.flush(); s.add(States(metadata_id=mm.metadata_id, state="1", last_updated_ts=t - 300 * DAY, event_id=lid))
        await job(h, hang); C.mod.engine._NO_LEGACY.clear()  # rows that can't appear in a running database: forget it was clean
        i.max_bind_vars = 20  # a large database: many batches
        with _at(T):
            want = await all_events_older(C, t - 100 * DAY, unlinked=True)
            p = await x.async_preview(x.policy)
            C.ck(want >= 100 and p["events"] == want, f"preview counts {p['events']} events, {want} are old and not held by a state")
            await x.async_run()
        await settle(C, x._permit)
        C.ck(await events_left(C, "engine_leg2") == 102, f"{await events_left(C, 'engine_leg2')} events left, expected 102 (100 days, the one on the cut-off, the one a state hangs on)")
        C.ck(await all_events_older(C, t - 100 * DAY, unlinked=True) == 0, "old events that no state hangs on are left")
        def held(s):
            return s.execute(select(func.count()).select_from(Events).where(Events.event_id == lid)).scalar(), s.execute(select(func.count()).select_from(States).where(States.event_id == lid)).scalar()
        C.ck(await job(h, held) == (1, 1), f"the event an old state hangs on, and the state: {await job(h, held)}")
    finally:
        i.max_bind_vars, i.use_legacy_events_index = real_bind, False
        def unhang(s):
            s.query(States).filter(States.event_id.is_not(None)).delete()
        await job(h, unhang); await drain(h)


async def start_with(C, data, states, armed=True):
    """Like C.fresh, but the revision sensor's recent history is what is given here (C.fresh writes a number on top)."""
    h = C.h; await C.unload(); h.data.pop(C.mod.GUARD, None); C.i.keep_days, C.i.auto_purge, C.i.auto_repack = 36500, True, True
    for key in (D, f"{D}.usage"):
        await Store(h, 1, key).async_remove()
    await Store(h, 1, D).async_save(data)
    await no_numbers(h)
    for s in states:
        h.states.async_set(C.rev_entity, s); await drain(h)
    h.states.async_remove(C.rev_entity)
    h.config_entries.async_update_entry(entry(C), data={"armed": True} if armed else {})
    for (dom, key) in list(ir.async_get(h).issues):
        if dom == D:
            ir.async_delete_issue(h, D, key)
    await h.config_entries.async_setup("e1"); await h.async_block_till_done(); await drain(h); await h.async_block_till_done()
    return h.data.get(D)


NOT_NUMBERS = ["unavailable", "unknown", "1.2.3", "unavailable", "unknown", "x.5", "unavailable", "unknown", "1.2.3", "unavailable"]


async def s_revision(C):
    """The last number the revision sensor has in the database; 0 when there is none. Other states (unavailable, typed by hand) don't count."""
    x = await start_with(C, {"armed": True, "rev": 0, "policy": C.pol(on=False), "ledger": {"!stats": [1]}}, ["0", *NOT_NUMBERS])
    C.ck(entry(C).state is ConfigEntryState.LOADED and x is not None, f"didn't start: {entry(C).state}")
    C.ck(x is not None and not x.broken, f"no newer number in the database, but: {x and x.broken}")
    x = await start_with(C, {"armed": True, "rev": 3, "policy": C.pol(on=False), "ledger": {"!stats": [1]}}, ["7", "unavailable"])
    C.ck(x is not None and x.broken and "older" in x.broken["error"] and x.rev == 7, f"settings older than the database not noticed: {x and x.broken}, rev {x and x.rev}")
    await C.fresh()


# --- bugs these found, fixed 2026-12-17; kept as checks ------

async def s_bug_revision_window(C):
    """read_last_number only looks at the 10 newest rows: after 10 non-numbers (restarts while not loaded, states typed by hand) the
    last number is missed, and restored older settings are trusted. The docstring says: the last number the database has."""
    x = await start_with(C, {"armed": True, "rev": 3, "policy": C.pol(on=False), "ledger": {"!stats": [1]}}, ["9", *NOT_NUMBERS])
    C.ck(x is not None and x.broken and "older" in x.broken["error"], f"settings at revision 3 trusted although the database saw 9: started {x is not None}, broken {x and x.broken}, rev {x and x.rev}")
    await C.fresh()


async def s_bug_legacy_event_data(C):
    """With states hanging on events (old database), the trim deletes events by id only: their event data stays behind for good."""
    h = C.h; i = C.i; t = time.time()
    x = await C.fresh(); await C.save(C.pol(rest=36500, events=100, stats=36500))
    i.use_legacy_events_index = True
    try:
        await events_for(C, "engine_bug1", [t - d * DAY - 43200 for d in range(200)])
        lid = (await events_for(C, "engine_bug1x", [t - 300 * DAY], data=False))[0]
        def hang(s):
            mm = StatesMeta(entity_id="sensor.engine_bug1"); s.add(mm); s.flush(); s.add(States(metadata_id=mm.metadata_id, state="1", last_updated_ts=t - 300 * DAY, event_id=lid))
        await job(h, hang); C.mod.engine._NO_LEGACY.clear()  # rows that can't appear in a running database: forget it was clean
        await x.async_run(); await settle(C, x._permit)
        C.ck(await events_left(C, "engine_bug1") == 100, "setup: events not trimmed")
        C.ck(await data_left(C, "engine_bug1") == 100, f"event data of deleted events left behind: {await data_left(C, 'engine_bug1')} rows for 100 events")
    finally:
        i.use_legacy_events_index = False
        def unhang(s):
            s.query(States).filter(States.event_id.is_not(None)).delete()
        await job(h, unhang); await drain(h)


async def s_bug_legacy_flag_off(C):
    """_loose trusts the recorder's legacy flag. On the first run after migrating a schema <= 28 database the flag is still off
    (migration.EventIDPostMigration.needs_migrate_impl returns early) while old states hang on events: those events are deleted, and
    with the old foreign key's ON DELETE CASCADE their states too. Here (new schema, no foreign key) only the event goes."""
    h = C.h; t = time.time()
    x = await C.fresh(); await C.save(C.pol(rest=36500, events=100, stats=36500))
    lid = (await events_for(C, "engine_bug2", [t - 300 * DAY], data=False))[0]
    def hang(s):
        mm = StatesMeta(entity_id="sensor.engine_bug2"); s.add(mm); s.flush(); s.add(States(metadata_id=mm.metadata_id, state="1", last_updated_ts=t - 300 * DAY, event_id=lid))
    await job(h, hang); C.mod.engine._NO_LEGACY.clear()
    try:
        await x.async_run(); await settle(C, x._permit)
        C.ck(await events_left(C, "engine_bug2") == 1, "an event an old state hangs on was deleted (legacy flag off)")
    finally:
        def unhang(s):
            s.query(States).filter(States.event_id.is_not(None)).delete()
        await job(h, unhang); await drain(h)


async def s_diagnostics(C):
    """The file for a public GitHub issue: useful, also when things are broken, and without a single name from the home."""
    import json
    from homeassistant.components.diagnostics import util as _util  # noqa: F401 - the integration the file goes through is there
    from custom_components.history_tiers import diagnostics as D
    from homeassistant.helpers.json import ExtendedJSONEncoder
    entry = C.h.config_entries.async_get_entry("e1"); secret = "zzprivate"; e1 = await C.ent(f"{secret}_phone", C.two); e2 = await C.ent(f"{secret}_door", C.two)
    C.areas.async_update(C.two, name=f"{secret} room")
    async def get():
        text = json.dumps(got := await D.async_get_config_entry_diagnostics(C.h, entry), cls=ExtendedJSONEncoder); names = {*C.h.states.async_entity_ids(), *C.reg.entities, C.one, C.two}
        C.ck(secret not in text.lower() and not [n for n in names if f'"{n}"' in text or ("." in n and n in text)], f"a name from the home is in the file: {text[:600]}"); C.ck('"failed"' not in text, f"a part failed: {text[:600]}"); return got
    try:
        x = await C.fresh(); await C.save({**C.pol(rest=200, groups=[C.grp(secret, 400, ("entity", e1), ("area", C.two)), C.grp(f"{secret}2", None, ("kind", "doors"), ("entity", e2))], moved={e2: "noise"}), "space": {"percent": 80, "alert_to": f"notify.mobile_app_{secret}"}})
        await x.async_refresh(); r = await get()
        C.ck(r["loaded"] and r["settings"]["groups"] == [{"days": 400, "rules": {"entity": 1, "area": 1}, "categories": []}, {"days": None, "rules": {"kind": 1, "entity": 1}, "categories": ["doors"]}] and r["settings"]["moved"] == 1 and r["settings"]["disk_warning"] == {"percent": 80, "sent_to_someone": True}, f"settings: {r['settings']}")
        C.ck(sum(k["rows"] for k in r["history"]["categories"].values()) == sum(u["rows"] for u in x.usage.values()) > 0, f"rows: {r['history']} against {sum(u['rows'] for u in x.usage.values())}")
        C.ck(r["settings"]["promises"].get("400", 0) >= 1 and r["settings"]["promises"].get("forever", 0) >= 1 and sum(r["settings"]["promises"].values()) == len(x.ledger.promises), f"promises: {r['settings']['promises']}"); C.ck(r["recorder"]["keep_days"] == 36500 and r["state"]["broken"] is None, f"recorder or state: {r['recorder']} {r['state']}")
        x.broken = {"error": f"Two groups are called {secret}"}; C.ck((await get())["state"]["broken"] == "other", "an error that quotes a name isn't left out")
        x.broken = {"error": "The settings file is missing or damaged"}; C.ck((await get())["state"]["broken"] == x.broken["error"], "a fixed error isn't said"); x.broken = None
        real, x.purge_callers = x.purge_callers, lambda: 1 / 0
        try: r = await D.async_get_config_entry_diagnostics(C.h, entry); C.ck(r["state"] == {"failed": "ZeroDivisionError"} and r["settings"]["groups"], f"one broken part takes the rest with it: {str(r)[:300]}")
        finally: x.purge_callers = real
        await C.unload(); r = await get(); C.ck(r["loaded"] is False and "recorder" in r, f"not loaded: {r}")
    finally:
        C.areas.async_update(C.two, name="Two")
    await C.fresh()


SCENARIOS = [s_diagnostics, s_setup_hook, s_run_service, s_panel, s_note_on_unload, s_ws_replies, s_read_size, s_usage, s_shared, s_withdrawn, s_legacy, s_revision]
SCENARIOS += [s_bug_revision_window, s_bug_legacy_event_data, s_bug_legacy_flag_off]
