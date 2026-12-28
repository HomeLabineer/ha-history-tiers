"""space_plan: what a preview, a space cut and the held cost say and do, against numbers worked out by hand.

Every scenario writes its own rows (known rows per day) and fakes two measurements: the bytes the recorder's usage report gives per
entity (so the bytes per row are known; every other entity gets 0 bytes) and the size of the database (engine.read_size, no disk, so
the limit is the fixed size of the settings). Both are put back in finally. Rows are N.5 days old (or exactly on a boundary when the
clock is frozen), so "older than N days" is never a matter of seconds.
"""
from harness import *
import math, threading, logging
from datetime import datetime, timezone
from sqlalchemy import delete, update

P = "space_plan"
GB = 10 ** 9
OLD = [d + .5 for d in range(7, 100)]  # 93 rows, 7.5 to 99.5 days old: none in the last week, so these entities don't grow


# --- helpers ------------------------------------------------------------------------------------------------------------------

class _Usage:
    """The recorder's usage report: known bytes for the given entities, nothing for the rest."""

    def __init__(self, real, sizes):
        self._real, self.sizes = real, sizes

    def __getattr__(self, name):
        return getattr(self._real, name)

    def get_database_usage(self, _instance):
        return {"entities": [{"entity_id": e, "states_bytes": b, "attributes_bytes": 0} for e, b in self.sizes.items()]}


class Fakes:
    """Known bytes per entity and a database of a known size, on a machine whose disk can't be seen."""

    def __init__(self, C, sizes, size=None):
        self.C, self.sizes, self.size = C, sizes, size or C.mod.space.Size(10 ** 6, 0)

    def __enter__(self):
        eng = self.C.mod.engine
        self.real, self.shared = (eng.database_usage, eng.read_size), getattr(eng, "read_shared", None)
        eng.read_shared = lambda *_a: {}  # growth is worked out by hand here, for entities only
        eng.database_usage, eng.read_size = _Usage(self.real[0], self.sizes), (lambda *_a: self.size)
        return self

    def __exit__(self, *_exc):
        self.C.mod.engine.database_usage, self.C.mod.engine.read_size = self.real
        self.C.mod.engine.read_shared = self.shared


class _Clock:
    def __init__(self, real, t):
        self._real, self._t = real, t

    def __getattr__(self, name):
        return getattr(self._real, name)

    def utcnow(self):
        return datetime.fromtimestamp(self._t, timezone.utc)

    def now(self, time_zone=None):
        return self.utcnow().astimezone(time_zone or self._real.get_default_time_zone())


class Frozen:
    """The manager's clock stands at t (a whole second, so differences are exact)."""

    def __init__(self, C, t):
        self.C, self.t = C, t

    def __enter__(self):
        self.real = self.C.mod.dt_util
        self.C.mod.dt_util = _Clock(self.real, self.t)

    def __exit__(self, *_exc):
        self.C.mod.dt_util = self.real


def iso(t):
    return datetime.fromtimestamp(t, timezone.utc).isoformat()


async def put(C, eid, ages, t0, null=False):
    """Rows of eid, one per age (days before t0). null: rows without a time, as some old databases have."""
    def f(s):
        mm = StatesMeta(entity_id=eid); s.add(mm); s.flush()
        s.add_all([States(metadata_id=mm.metadata_id, state="1", last_updated_ts=t0 - a * 86400) for a in ages])
        if null:
            s.flush(); s.execute(update(States).where(States.metadata_id == mm.metadata_id).values(last_updated_ts=None).execution_options(synchronize_session=False))
    await job(C.h, f)


async def wipe(C, eid):
    def f(s):
        for mid in s.execute(select(StatesMeta.metadata_id).where(StatesMeta.entity_id == eid)).scalars().all():
            s.execute(delete(States).where(States.metadata_id == mid).execution_options(synchronize_session=False))
    await job(C.h, f)


def reg_ent(C, name, area=None, device=True):
    """A registry entity without a state (so the recorder writes no rows for it), on its own device in a room."""
    d = None
    if device:
        d = C.devs.async_get_or_create(config_entry_id="e1", identifiers={("sp", name)}, name=name).id
        if area:
            C.devs.async_update_device(d, area_id=area)
    return C.reg.async_get_or_create("sensor", "mqtt", name, suggested_object_id=name, device_id=d).entity_id, d


def area(C, name):
    return C.areas.async_get_or_create(name).id


async def settle(C):
    """The space check that every start runs in the background is finished."""
    left = [t for t in getattr(C.h, "_background_tasks", ()) if getattr(t, "get_name", str)() == "history_tiers first space check" and not t.done()]
    if left:
        await asyncio.wait(left, timeout=10)
    await drain(C.h)


async def must(C, aw, what):
    try:
        return await aw
    except Exception as err:  # noqa: BLE001
        C.ck(False, f"{what}: {type(err).__name__}: {str(err)[:150]}")
        return None


def pol(C, groups, **kw):
    """Settings that leave everything else, logbook events and 5-minute averages alone."""
    return C.pol(**{"rest": 36500, "events": 36500, "stats": 36500, "groups": groups, **kw})


WS = {}


async def ask(C, n, **kw):
    """A websocket command from an admin, as the page sends it."""
    from homeassistant.components.websocket_api.connection import ActiveConnection
    if "user" not in WS:
        WS["user"] = await C.h.auth.async_create_user(f"{P}_adm", group_ids=["system-admin"])
    out = []
    ActiveConnection(logging.getLogger("ws"), C.h, out.append, WS["user"], None, "127.0.0.1").async_handle({"id": 1, "type": f"{C.D}/{n}", **kw})
    for _ in range(500):
        if out:
            break
        await asyncio.sleep(.01)
    m = out[-1] if out else {}
    return json.loads(m) if isinstance(m, (bytes, str)) else m


# --- growth and bytes per row ---------------------------------------------------------------------------------------------------

async def s_growth(C):
    """Bytes a day the data really grows (overview space.growth). Each entity below has 7 rows in the last week, so it adds its bytes
    per row a day, unless the settings are on, it keeps a number of days and its history already reaches back that far (keep - 1 days):
    then it loses as much as it gains."""
    t0 = float(int(time.time())); week = [k + .5 for k in range(7)]
    spec = {  # name: (ages, bytes per row)
        "ga": ([k + .5 for k in range(8)], 1),  # keeps 10, reaches back 7.5 days: grows
        "gs": ([k + .5 for k in range(15)], 2),  # 14.5 days: steady
        "gb": (week + [9.0], 4),  # exactly 9 days (10 - 1): steady
        "gc": ([k + .5 for k in range(10)], 8),  # 9.5 days: steady
        "gd": ([k + .5 for k in range(9)], 16),  # 8.5 days: grows
        "gf": ([k + .5 for k in range(30)], 32),  # forever: grows
        "gp": ([k + .5 for k in range(30)], 64),  # 1000 days, reaches back 30: grows
    }
    E = {n: f"sensor.{P}_{n}" for n in spec}; nul = f"sensor.{P}_gn"
    sizes = {E[n]: len(a) * b for n, (a, b) in spec.items()} | {nul: 5 * 128}
    groups = [C.grp("sp_g10", 10, *(("entity", E[n]) for n in ("ga", "gs", "gb", "gc", "gd"))), C.grp("sp_gfv", None, ("entity", E["gf"])),
              C.grp("sp_gsp", 1000, ("entity", E["gp"]))]
    with Fakes(C, sizes):
        try:
            for n, (ages, _b) in spec.items():
                await put(C, E[n], ages, t0)
            await put(C, nul, [1, 2, 3, 4, 5], t0, null=True)  # rows without a time: no oldest row is known
            norows, _d = reg_ent(C, f"{P}_gnr", device=False)  # an entity without any history
            x = await C.fresh(); await settle(C)
            await x.async_set_policy(pol(C, groups, on=False), x.rev)
            try:
                with Frozen(C, t0):
                    view = x.overview()
            except Exception as err:  # noqa: BLE001
                return C.ck(False, f"overview with an entity without history, or rows without a time: {type(err).__name__}: {err}")
            C.ck(view["space"]["growth"] == 1 + 2 + 4 + 8 + 16 + 32 + 64, f"trimming off: everything grows, 127 bytes a day, not {view['space']['growth']}")
            row = next((r for r in view["entities"] if r["id"] == norows), None)
            C.ck(row is not None and row["bytes"] == 0 and row["day_bytes"] == 0, f"entity without history: {row}")
            await must(C, C.save(pol(C, groups)), "turning on")
            if not x.policy["enabled"]:
                return
            try:
                with Frozen(C, t0):
                    view = x.overview()
            except Exception as err:  # noqa: BLE001
                return C.ck(False, f"overview: {type(err).__name__}: {err}")
            C.ck(view["space"]["growth"] == 1 + 16 + 32 + 64, f"trimming on: only what doesn't reach back its keep time grows, 113 bytes a day, not {view['space']['growth']}")
        finally:
            await wipe(C, nul)  # rows without a time would trip other areas' checks


# --- preview ------------------------------------------------------------------------------------------------------------------

async def put_shared(C, t0):
    """20 logbook events and 20 5-minute averages, 0.5 to 19.5 days old."""
    def f(s):
        t = EventTypes(event_type=f"{P}_made_up"); s.add(t); s.flush()
        s.add_all([Events(event_type_id=t.event_type_id, time_fired_ts=t0 - (d + .5) * 86400, origin_idx=0) for d in range(20)])
        m = StatisticsMeta(statistic_id=f"sensor.{P}_stat", source="recorder", unit_of_measurement="W", has_mean=True, has_sum=False, name=None); s.add(m); s.flush()
        s.add_all([StatisticsShortTerm(metadata_id=m.id, start_ts=t0 - (d + .5) * 86400, created_ts=t0, mean=1.0) for d in range(20)])
        return t.event_type_id, m.id
    return await job(C.h, f)


async def wipe_shared(C, ids):
    def f(s):
        s.execute(delete(Events).where(Events.event_type_id == ids[0]).execution_options(synchronize_session=False))
        s.execute(delete(StatisticsShortTerm).where(StatisticsShortTerm.metadata_id == ids[1]).execution_options(synchronize_session=False))
    await job(C.h, f)


async def older_shared(C, ev_days, st_days):
    """Logbook events and 5-minute averages in the database older than so many days (also other areas' ones)."""
    now = time.time()
    def f(s):
        return (s.execute(select(func.count()).select_from(Events).where(Events.time_fired_ts < now - ev_days * 86400)).scalar(),
                s.execute(select(func.count()).select_from(StatisticsShortTerm).where(StatisticsShortTerm.start_ts < now - st_days * 86400)).scalar())
    return await job(C.h, f)


async def s_preview_numbers(C):
    """groups, total, top, bytes, events and stats of a preview (and of the websocket reply), by hand. No cut for space: alerts only."""
    t0 = time.time()
    T = {k: f"sensor.{P}_t{k:02d}" for k in range(1, 13)}; u1, d1 = f"sensor.{P}_u1", f"sensor.{P}_d1"
    sizes = {T[k]: 10 * (50 + k) for k in T} | {u1: 1000 * 40}  # 10 bytes per row for the t's, 1000 for u1
    groups = [C.grp("sp_pa", 50, *(("entity", e) for e in T.values())), C.grp("sp_pb", 20, ("entity", u1))]
    raw = pol(C, groups, events=10, stats=5)
    ids = None
    with Fakes(C, sizes, C.mod.space.Size(GB + 100000, 1000)):
        try:
            for k, e in T.items():
                await put(C, e, [d + .5 for d in range(50 + k)], t0)  # t_k: k rows older than 50 days
            await put(C, u1, [d + .5 for d in range(40)], t0)  # 20 rows older than 20 days
            await put(C, d1, [d + .5 for d in range(100)], t0)  # no rule: everything else
            ids = await put_shared(C, t0)
            x = await C.fresh(); await settle(C)
            p = await must(C, x.async_preview(raw), "preview")
            ev, st = await older_shared(C, 10, 5)
            # 10 * (1 + ... + 12) + 1000 * 20 = 20780 bytes go; the rows that stay all reach back their keep time, so nothing grows
            # events and 5-minute averages count as half an average state row each
            sh = (ev + st) * sum(u["bytes"] for u in x.usage.values()) / sum(u["rows"] for u in x.usage.values()) / 2
            want = {"groups": {"sp_pa": 78, "sp_pb": 20}, "total": 98, "top": [[u1, 20]] + [[T[k], k] for k in range(12, 3, -1)], "bytes": 20780, "shared_bytes": round(sh),
                    "events": ev, "stats": st, "held": 0}
            if p:
                C.ck(ev >= 10 and st >= 15, f"setup: events {ev}, stats {st}")
                for key, value in want.items():
                    C.ck(p.get(key) == value, f"preview {key}: {str(p.get(key))[:200]} instead of {str(value)[:200]}")
            r = await ask(C, "preview", policy=raw)
            got = r.get("result") or {}
            C.ck(r.get("success") and all(got.get(k) == want[k] for k in ("groups", "total", "top", "bytes")) and "space" not in got, f"websocket preview: {str(r)[:300]}")
            # everything else has its own key, "", also when it is a shorter time
            p = await must(C, x.async_preview(pol(C, groups, rest=60, events=10, stats=5)), "preview, rest 60 days")
            C.ck(p and p["groups"].get("", 0) >= 40 and None not in p["groups"] and p["groups"].get("sp_pa") == 78, f"everything else: {p and p['groups']}")
        finally:
            if ids:
                await wipe_shared(C, ids)


async def s_preview_counts_first(C):
    """A preview with nothing counted yet counts first (the last count found no history at all)."""
    c1 = f"sensor.{P}_cf1"; groups = [C.grp("sp_cf", 30, ("entity", c1))]
    with Fakes(C, {c1: 600}):
        await put(C, c1, [d + .5 for d in range(60)], time.time())
        eng = C.mod.engine; real = eng.read_usage; eng.read_usage = lambda *_a: {}
        try:
            x = await C.fresh(); await settle(C)
        finally:
            eng.read_usage = real
        C.ck(not x.usage and x.size is not None, f"setup: counted {len(x.usage)}, measured {x.size}")
        p = await must(C, x.async_preview(pol(C, groups)), "preview")
        C.ck(p and p["groups"] == {"sp_cf": 30} and p["bytes"] == 300, f"a preview before anything was counted: {p and (p['groups'], p['bytes'])}")


async def s_preview_after_saving(C):
    """With trimming on, the preview shows what saving would allow: a group of its own made shorter by the person counts at once,
    history held by an older promise (a move into a shorter room) doesn't."""
    hi, lo = area(C, "SP pas hi"), area(C, "SP pas lo"); e = f"sensor.{P}_pe"; f, df = reg_ent(C, f"{P}_pf", hi)
    groups = lambda days: [C.grp("sp_pe", days, ("entity", e)), C.grp("sp_ph", 300, ("area", hi)), C.grp("sp_pl", 30, ("area", lo))]
    with Fakes(C, {}):
        t0 = time.time(); await put(C, e, [d + .5 for d in range(200)], t0); await put(C, f, [d + .5 for d in range(100)], t0)
        x = await C.fresh(); await settle(C); await C.save(pol(C, groups(100)))
        C.devs.async_update_device(df, area_id=lo); await asyncio.sleep(0)
        p = await must(C, x.async_preview(pol(C, groups(50))), "preview")
        C.ck(p and p["groups"] == {"sp_pe": 150} and p["total"] == 150 and p["held"] == 1, f"preview of a shorter own group, with one held entity: {p and (p['groups'], p['held'])}")


async def s_previews_kept(C):
    """Which previews let a save through: every one of this revision; not a run; not one that a change overtook, and that one doesn't
    throw away a newer one."""
    raw = lambda days: pol(C, [C.grp("sp_k1", days, ("entity", f"sensor.{P}_k1"))])
    with Fakes(C, {}):
        x = await C.fresh(); await settle(C)
        await x.async_preview(raw(400)); await x.async_preview(raw(401))
        await must(C, x.async_set_policy(raw(400), x.rev), "saving the first of two previews")
        C.ck(x.policy["enabled"] and x.policy["groups"][0]["days"] == 400, "the first of two previews wasn't saved")
        await must(C, x.async_run(), "run"); await drain(C.h)
        await C.refused(x.async_set_policy(raw(400), x.rev), "preview")  # a run counts, but nobody looked at it
        rn, _d = reg_ent(C, f"{P}_rn", device=False)
        real = C.mod.engine.count_shared; gate = {"in": threading.Event(), "out": threading.Event(), "n": 0}
        def first_waits(*a):
            gate["n"] += 1
            if gate["n"] == 1:
                gate["in"].set(); gate["out"].wait(8)
            return real(*a)
        C.mod.engine.count_shared = first_waits
        try:
            old = asyncio.ensure_future(x.async_preview(raw(402)))
            C.ck(await C.h.async_add_executor_job(gate["in"].wait, 8), "setup: the first preview never counted")
            r0 = x.rev; C.ren(rn, f"sensor.{P}_rn2"); await asyncio.sleep(0); await C.h.async_block_till_done()
            C.ck(x.rev == r0 + 1, f"setup: the rename didn't count as a change: {r0} -> {x.rev}")
            await x.async_preview(raw(403))
            gate["out"].set(); await must(C, old, "the overtaken preview")
        finally:
            gate["out"].set(); C.mod.engine.count_shared = real
        await C.refused(x.async_set_policy(raw(402), x.rev), "preview")
        await must(C, x.async_set_policy(raw(403), x.rev), "saving the preview made after the change")
        C.ck(x.policy["groups"][0]["days"] == 403, f"the newer preview was thrown away by an older one: {x.policy['groups'][0]['days']}")


# --- held history -------------------------------------------------------------------------------------------

async def held_setup(C, tag, late=False):
    hh, hl, hs, hl2 = (area(C, f"SP {tag} {n}") for n in ("hi", "lo", "space", "lo2"))
    made = [reg_ent(C, f"{P}_{tag}{k}", hh) for k in (1, 2, 3)]
    groups = [C.grp("sp_hh", 400, ("area", hh)), C.grp("sp_hl", 45, ("area", hl)), C.grp("sp_hs", 365, ("area", hs)), C.grp("sp_hl2", 30, ("area", hl2))]
    t0 = time.time()
    if not late:
        for e, _d in made:
            await put(C, e, [d + .5 for d in range(100)], t0)
    x = await C.fresh(); await settle(C); await C.save(pol(C, groups))
    if late:  # history that turned up after the last count
        for e, _d in made:
            await put(C, e, [d + .5 for d in range(100)], t0)
    for (e, d), to in zip(made, (hl, hs, hl2)):
        C.devs.async_update_device(d, area_id=to)
    await asyncio.sleep(0)
    held = {v["id"] for v in x.held_view()}
    C.ck({e for e, _d in made} <= held, f"setup: held {held}")
    return x, [e for e, _d in made]


async def s_held_cost(C):
    """How many rows would go if held entities were accepted: rows older than today's keep time; nothing for a time longer than the
    history, or for names that aren't held."""
    with Fakes(C, {}):
        x, (h1, h2, h3) = await held_setup(C, "hc")
        n = await must(C, x.async_held_cost([h1, h2, h3, f"sensor.{P}_hc_nope"]), "held cost")
        C.ck(n == 55 + 70, f"held cost {n}: want 55 (older than 45 days) + 0 (kept 365 days) + 70 (older than 30 days)")
        n = await must(C, x.async_held_cost([h1]), "held cost of one"); C.ck(n == 55, f"held cost of one: {n}")
        n = await must(C, x.async_held_cost([]), "held cost of none"); C.ck(n == 0, f"held cost of none: {n}")


async def s_held_cost_uncounted(C):
    """A held entity whose history wasn't counted yet still costs its rows: accepting it deletes them at the next run (a run counts
    first). Bug found 2026-12-17, fixed."""
    with Fakes(C, {}):
        x, (h1, _h2, h3) = await held_setup(C, "hu", late=True)
        n = await must(C, x.async_held_cost([h1, h3]), "held cost")
        C.ck(n == 55 + 70, f"held cost of history not counted yet: {n}, want 125")


SCENARIOS = [s_growth, s_preview_numbers, s_preview_counts_first, s_preview_after_saving, s_previews_kept,
             s_held_cost, s_held_cost_uncounted]
