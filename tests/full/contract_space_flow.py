"""space_flow: the hourly disk-space check (async_check_space, _hourly), its warnings (_alert: one repair notice for the current step
and one message to space.alert_to per step up), the problem sensor and the notice before the recorder's own monthly repack. Alerts only:
nothing is cut, and nothing is repacked (no Repack now; the messages say how to repack by hand).

The disk and the database are faked (engine.read_disk, engine.read_size). Where numbers must come out exactly, the row counts are faked too (engine.read_usage: 7000 bytes
in 7 rows, 7 of them in the last week, so the history grows by 1000 bytes a day) and the clock (dt_util in the manager's namespace
only). Earlier state comes from a saved file through a restart (C.fresh(data=...)), never by setting attributes.
"""
from harness import *
import types
import threading
from datetime import timedelta
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.storage import Store

KINDS = ("space_soon", "space_full", "space_disk")
H = timedelta(hours=1)
D1 = timedelta(days=1)
# What a person reads, from _alert_text, with the figures worked out by hand for the sizes used below (warn when the disk is 80 % full)
ON_DISK = ("Free space on the disk first (other files, old backups) or add space. Keeping less history in History tiers makes room inside the "
           "database for new history; the file itself only gets smaller with a repack (Developer tools, action recorder.purge with keep days "
           "36500 and repack on), which needs free space for a second copy of the database.")
SOON = (1e9, 0, 1e11, 2e10 + 7000)  # a 1 GB database on a 100 GB disk, 7000 bytes short of 80 % full: 7 days at 1000 bytes a day
FULL = (1e9, 0, 1e11, 2e10)  # exactly 80 % full
DISK = (1.234e9, 0, 1e12, 4e10)  # 40 GB free of 1 TB: more than 95 % full
MSG_SOON = f"At the current growth, the disk is 80 % full in about 7 days. The history database takes 1.0 GB. {ON_DISK}"
MSG_FULL = f"The disk is 80 % full: the warning you set is reached (80 %). The history database takes 1.0 GB. {ON_DISK}"
MSG_DISK = f"The disk is almost full: 40.0 GB left. The history database takes 1.2 GB. {ON_DISK}"
OK = (1e6, 0, 1e11, 5e10)  # 1 MB on a disk that is half full: far from 80 %


class Fake:  # noqa: D101
    """The disk, the row counts, the clock and a notify service, all put back by undo()."""

    def __init__(self, C):
        self.C, self._undo, self.calls, self.hour = C, [], [], None

    def _swap(self, obj, name, new):
        old = getattr(obj, name); setattr(obj, name, new); self._undo.append(lambda: setattr(obj, name, old))

    def size(self, *a):
        if not hasattr(self, "_size"):
            self._swap(self.C.mod.engine, "read_size", lambda *_x: self._size)
            self._swap(self.C.mod.engine, "read_disk", lambda *_x: (self._size.disk_total, self._size.disk_free))  # the same disk, asked first
        self._size = self.C.mod.space.Size(*(int(v) for v in a))

    def usage(self, oldest):
        u = {"sensor.sf_grow": {"rows": 7, "bytes": 7000, "week": 7, "oldest": oldest}}
        self._swap(self.C.mod.engine, "read_usage", lambda *_x: {k: dict(v) for k, v in u.items()})
        self._swap(self.C.mod.engine, "read_shared", lambda *_x: {})

    def clock(self, t, hour):
        real, me = self.C.mod.dt_util, self; self.hour = hour

        class Clock:
            def __getattr__(_s, n): return getattr(real, n)
            def utcnow(_s): return t
            def now(_s, time_zone=None): return real.as_local(t).replace(hour=me.hour)
        self._swap(self.C.mod, "dt_util", Clock())

    def notify(self):
        async def got(call): self.calls.append(call.data.get("message"))
        self.C.h.services.async_register("notify", "sf_phone", got); self._undo.append(lambda: self.C.h.services.async_remove("notify", "sf_phone"))

    def undo(self):
        while self._undo:
            self._undo.pop()()


def iss(C, key): return ir.async_get(C.h).async_get_issue(C.D, key)
def shown(C): return {k for k in KINDS if iss(C, k)}
def armed(policy, **kw): return {"armed": True, "rev": 1, "policy": policy, "ledger": {"!stats": [1]}, **kw}
def told(p): p["space"]["alert_to"] = "notify.sf_phone"; return p
def ago(d): return (dt_util.utcnow() - d).isoformat()


def notice(C, key, severity, **placeholders):
    got = iss(C, key)
    C.ck(got is not None, f"no {key} notice; shown: {shown(C)}")
    if got is not None:
        C.ck(got.severity == severity, f"{key} is a {got.severity}, should be a {severity}")
        if placeholders:
            C.ck(dict(got.translation_placeholders or {}) == placeholders, f"{key} says {got.translation_placeholders}, should say {placeholders}")


async def settle(C):
    """Every start measures once in the background; wait for that, so it can't run in between."""
    for _ in range(3):
        ts = [t for t in C.h._background_tasks if not t.done() and "history_tiers" in getattr(t, "get_name", str)()]
        if not ts:
            break
        await asyncio.wait(ts, timeout=10)
    await C.h.async_block_till_done()


async def told_now(C):
    await C.h.async_block_till_done()  # the notify call runs as its own task


# --- the hourly check: measure, remember, warn before the recorder's own repack ------------------------------------------------------------

async def s_hourly(C):
    f = Fake(C)
    try:
        f.size(*OK); x = await C.fresh(); await settle(C)
        f.size(3e9, 0); before = set(C.h._background_tasks); fired = 0
        for t in list(C.h.loop._scheduled):  # the hour is up: fire the interval timer that calls x._hourly
            act = getattr(getattr(t._callback, "__self__", None), "action", None)
            if not t.cancelled() and getattr(act, "__self__", None) is x and getattr(act, "__name__", "") == "_hourly":
                cb, args = t._callback, t._args; t.cancel(); cb(*args); fired += 1
        await asyncio.sleep(0)
        ts = [t for t in C.h._background_tasks if t not in before and not t.done()]
        if ts:
            await asyncio.wait(ts, timeout=10)
        await C.h.async_block_till_done()
        C.ck(fired >= 1, "no hourly timer")
        C.ck(x.size is not None and x.size.file == int(3e9), f"after an hour the database size is {x.size}, the disk says 3.0 GB")
    finally:
        f.undo()


async def s_counts_at_first_check(C):
    e = await C.ent("sf_cnt", rows=30); f = Fake(C)
    try:
        f.size(*OK); x = await C.fresh(); await settle(C)  # nothing counted yet: the first check counts
        u = await Store(C.h, 1, f"{C.D}.usage").async_load()
        C.ck(bool(u) and e in u.get("usage", {}), "the first space check after a start without counts didn't count the rows")
    finally:
        f.undo()


async def s_space_unknown(C):
    """A disk that can't be seen (the database on another machine) can't be warned about: a notice, whether trimming is on or not."""
    f = Fake(C); p = C.pol(on=False, percent=80)
    try:
        f.size(1e9, 0); x = await C.fresh(data=armed(p)); await settle(C); await x.async_check_space()
        notice(C, "space_unknown", ir.IssueSeverity.WARNING); C.ck(x.space_status["level"] == "unknown", f"level {x.space_status}")
        f.size(1e9, 0, 1e11, 5e10); await x.async_check_space(); C.ck(iss(C, "space_unknown") is None and x.space_status["level"] == "ok", f"the disk can be seen, but the notice stays: {x.space_status}")
        f.size(1e9, 0); x = await C.fresh(data={"rev": 0, "policy": p}); await settle(C); await x.async_check_space()
        C.ck(iss(C, "space_unknown") is not None, "the warning can't be checked, and nobody is told because trimming was never on")
    finally:
        f.undo()


async def s_promises_at_check(C):
    """What the page shows counts as promised from the next check on, not only after the next trim. Not before trimming was ever on,
    and not while Home Assistant is still starting."""
    mv = await C.ent("sf_mv"); mv2 = await C.ent("sf_mv2"); f = Fake(C)
    try:
        f.size(*OK); x = await C.fresh(); await settle(C); await x.async_check_space()
        C.ck((await C.store()).get("ledger") == {}, f"promises written before trimming was ever on: {str((await C.store()).get('ledger'))[:100]}")
        await C.save(C.pol(rest=45, groups=[C.grp("sf_room", 400, ("area", C.two))])); x = C.m()
        C.devs.async_update_device(C.made[mv], area_id=C.two); await x.async_check_space()
        C.ck(((await C.store()).get("ledger") or {}).get(mv, [0])[0] == 400, f"moved into a 400-day room, the check wrote {((await C.store()).get('ledger') or {}).get(mv)}")
        x.started = False  # Home Assistant still starting: entities without a registry entry aren't there yet
        try:
            C.devs.async_update_device(C.made[mv2], area_id=C.two); await x.async_check_space()
            C.ck(((await C.store()).get("ledger") or {}).get(mv2, [0])[0] == 45, f"promise written while still starting: {((await C.store()).get('ledger') or {}).get(mv2)}")
        finally:
            x.started = True
    finally:
        f.undo()
        for e in (mv, mv2):
            C.devs.async_update_device(C.made[e], area_id=None)


# --- warnings ------------------------------------------------------------------------------------------------------------------

async def s_alert_steps(C):
    """One notice for the current step, one message per step up, none for staying or going down. Warn at 80 %, growth 1000 bytes a day.
    Nothing is deleted at any step."""
    f = Fake(C); W, E = ir.IssueSeverity.WARNING, ir.IssueSeverity.ERROR
    try:
        f.notify(); f.usage(time.time() - 30 * 86400); f.size(*OK)  # a month of history: the rows of the week are seven days' worth
        x = await C.fresh(data=armed(told(C.pol(rest=45, percent=80))), rev=1); await settle(C)
        C.ck(f.calls == [] and not shown(C), f"warned with room to spare: {f.calls} {shown(C)}")
        f.size(*SOON); await x.async_check_space(); await told_now(C)
        notice(C, "space_soon", W, text=MSG_SOON); C.ck(f.calls == [MSG_SOON], f"soon: {f.calls}")
        await x.async_check_space(); await told_now(C); C.ck(f.calls == [MSG_SOON], f"the same step told twice: {f.calls}")
        f.size(*FULL); await x.async_check_space(); await told_now(C)
        notice(C, "space_full", W, text=MSG_FULL); C.ck(shown(C) == {"space_full"}, f"full: notices {shown(C)}")
        C.ck(f.calls[1:] == [MSG_FULL], f"full: {f.calls[1:]}")
        f.size(*DISK); await x.async_check_space(); await told_now(C)
        notice(C, "space_disk", E, text=MSG_DISK); C.ck(shown(C) == {"space_disk"}, f"disk: notices {shown(C)}")
        C.ck(f.calls[2:] == [MSG_DISK], f"disk: {f.calls[2:]}")
        f.size(*OK); await x.async_check_space(); await told_now(C)
        C.ck(not shown(C) and len(f.calls) == 3, f"room again: {shown(C)}, {f.calls[3:]}")
        f.size(*FULL); await x.async_check_space(); await told_now(C); C.ck(len(f.calls) == 3, f"up and down within a day is told again: {f.calls[3:]}")
        async def a_day(): x._calm = (dt_util.utcnow() - D1).isoformat(); await x.async_check_space(); await told_now(C)
        # a day of less makes the next step up news again, also a day just under the line (README: once per step up)
        f.size(*SOON); await x.async_check_space(); await a_day(); f.size(*FULL); await x.async_check_space(); await told_now(C)
        C.ck(f.calls[3:] == [MSG_FULL], f"a day just under the line, then over it: {f.calls[3:]}")
        f.size(*DISK); await x.async_check_space(); await told_now(C); C.ck(f.calls[4:] == [MSG_DISK], f"almost full once more: {f.calls[4:]}")
        f.size(*OK); await x.async_check_space(); await a_day(); C.ck((await C.store()).get("alerted") == "ok", f"a day of room: {(await C.store()).get('alerted')}")
        f.size(*FULL); await x.async_check_space(); await told_now(C); C.ck(f.calls[5:] == [MSG_FULL], f"full again after room: {f.calls[5:]}")
        f.size(*OK); await x.async_check_space(); await a_day(); f.size(*FULL)
        await x.async_set_policy(told(C.pol(on=False, rest=45, percent=80)), x.rev); await told_now(C)
        C.ck(f.calls[6:] == [MSG_FULL], f"full with trimming off is still told: {f.calls[6:]}")
        await x.async_check_space(); await told_now(C); C.ck(len(f.calls) == 7, f"staying over the line is told again: {f.calls[7:]}")
    finally:
        f.undo()


async def s_levels(C):
    """The one warning, the disk this full (80 % by default), against a seen disk; almost full whatever the line; a disk that can't be seen."""
    f = Fake(C); G = 1e9
    try:
        f.usage(time.time() - 30 * 86400); f.size(2 * G, 0, 100 * G, 50 * G); x = await C.fresh(data=armed(C.pol(rest=45))); await settle(C)
        for space, size, level in (({}, (2 * G, 0, 100 * G, 50 * G), "ok"), ({}, (2 * G, 0, 100 * G, 19 * G), "full"), ({"percent": 90}, (2 * G, 0, 100 * G, 15 * G), "ok"),
                                   ({"percent": 90}, (2 * G, 0, 100 * G, 10 * G), "full"), ({"percent": 99}, (2 * G, 0, 100 * G, 4 * G), "disk"), ({}, (2 * G, 0), "unknown")):
            p = C.pol(rest=45); p["space"] = space
            x.policy = C.validate(p); f.size(*size); await x.async_check_space()  # set directly: the level alone is under test
            C.ck(x.space_status["level"] == level, f"{space} at {size}: {x.space_status}, want {level}")
    finally:
        f.undo()


async def s_database_trouble(C):
    """A database that doesn't answer still leaves the disk to be watched, and an hour that goes wrong still
    catches up a missed night."""
    f = Fake(C); Size, real_size, real_disk = C.mod.space.Size, C.mod.engine.read_size, C.mod.engine.read_disk
    try:
        f.notify(); f.size(*OK); x = await C.fresh(data=armed(told(C.pol(on=False, rest=45, percent=80)))); await settle(C)
        f._size = Size(0, 0, int(1e12), int(4e10), measured=False)  # the disk 96 % full, the database silent
        real_read = C.mod.engine.read_last_number
        def broken(*_a): raise C.mod.engine.OperationalError("SELECT", {}, Exception("gone"))
        C.mod.engine.read_last_number = broken
        try:
            try:
                await x.async_check_space(); await told_now(C)
            except Exception as err:  # noqa: BLE001
                C.ck(False, f"the hourly check gave up with the database: {type(err).__name__}: {err}")
        finally:
            C.mod.engine.read_last_number = real_read
        C.ck(iss(C, "space_disk") is not None and iss(C, "space_unmeasured") is not None and f.calls, f"a full disk isn't told while the database is silent: {shown(C)} {f.calls}")
        C.ck(x.size.file == int(1e6), f"the last size of the database didn't stand in: {x.size}")
        C.ck("can't be measured" in x._alert_text("space_disk") and "0.0 GB." not in x._alert_text("space_disk"),
             f"an old or zero size is told as now: {x._alert_text('space_disk')!r}")
        f._size = Size(0, 0, None, None, measured=False); await x.async_check_space()
        C.ck(x.space_status["level"] == "unknown" and not shown(C), f"a warning without any figures: {x.space_status} {shown(C)}")
        f.size(*OK); await x.async_check_space(); C.ck(iss(C, "space_unmeasured") is None, "the notice stays once the database answers")
        # the real reading: a database that refuses still gives the disk
        def refuse(): raise RuntimeError("no connection")
        fake = types.SimpleNamespace(db_url="sqlite:////tmp/x.db", dialect_name="sqlite", get_session=refuse)
        faked, C.mod.engine.read_disk = C.mod.engine.read_disk, real_disk
        try:
            got = await C.h.async_add_executor_job(real_size, fake, "/tmp")
        finally:
            C.mod.engine.read_disk = faked
        C.ck(not got.measured and got.seen, f"the disk wasn't measured when the database refused: {got}")
        ran = []
        async def fail(*_a, **_k): raise RuntimeError("hour gone wrong")
        async def night(*_a, **_k): ran.append(1)
        x.async_check_space, x._missed, x._tonight = fail, (lambda: True), night
        try:
            await x._hourly(None)
        except Exception as err:  # noqa: BLE001
            C.ck(False, f"the hour stopped there: {err}")
        C.ck(ran == [1], "an hour that went wrong didn't catch up the missed night")
    finally:
        f.undo()
    await C.fresh()


async def s_settings_while_measuring(C):
    """Settings saved while the disk was measured are the ones the level and the message are about."""
    f = Fake(C)
    try:
        f.notify(); f.size(*OK); x = await C.fresh(data=armed(told(C.pol(on=False, rest=45, percent=80)))); await settle(C)
        f._size = C.mod.space.Size(int(1e6), 0, int(1e12), int(1.5e11))  # 85 % full, as the disk is read first
        def measure(*_a):
            x.policy = {**x.policy, "space": {**x.policy["space"], "percent": 90}}  # saved meanwhile
            return f._size
        C.mod.engine.read_size = measure
        await x.async_check_space(); await told_now(C)
        C.ck(x.space_status["level"] != "full" and not f.calls and iss(C, "space_full") is None, f"the warning of before the save was told: {x.space_status} {f.calls}")
    finally:
        f.undo()
    await C.fresh()


async def s_no_byte_figures(C):
    """SQLite without its size table gives no bytes. Those are unknown, not nothing, and the
    growth forecast goes on from the size of the database."""
    real = C.mod.engine.database_usage.get_database_usage
    try:
        C.mod.engine.database_usage.get_database_usage = lambda *_a: {"entities": [{"entity_id": C.a, "states_bytes": None, "attributes_bytes": None}]}
        got = await C.h.async_add_executor_job(C.mod.engine.read_usage, C.i, 0)
        C.ck(got and all(u.get("unpriced") for u in got.values()), f"no byte figures read as 0 bytes: {list(got.values())[:1]}")
        x = await C.fresh(); await settle(C)
        x.usage = {}; await x.async_check_space(); await settle(C)  # the first count runs in the background
        C.ck(x.size and x.size.measured and x.usage and all(u["bytes"] > 0 for u in x.usage.values() if u["rows"]), f"rows without sizes cost nothing: {[(k, u['bytes']) for k, u in x.usage.items()][:3]}")
    finally:
        C.mod.engine.database_usage.get_database_usage = real
    await C.fresh()


async def s_disk_first(C):
    """Everything that asks the database gets DB_WAIT. One
    that hangs (anywhere) leaves the check to go on with the disk alone: the warning, the notice that the database can't be measured and
    the daily repeat all come; no second database part starts on top of a hanging one; two checks at once share one."""
    f = Fake(C); go = threading.Event(); wait, real_last = C.mod.DB_WAIT, C.mod.engine.read_last_number
    try:
        f.notify(); f.size(*OK); x = await C.fresh(data=armed(told(C.pol(on=False, rest=45, percent=80)))); await settle(C)
        f._size = C.mod.space.Size(int(1e6), 0, int(1e12), int(4e10))  # 96 % full
        def hang(*a): go.wait(30); return real_last(*a)
        C.mod.engine.read_last_number, C.mod.DB_WAIT = hang, 2
        await asyncio.wait_for(x.async_check_space(), 15); await told_now(C); first = x._db_part
        C.ck(iss(C, "space_disk") is not None and iss(C, "space_unmeasured") is not None and len(f.calls) == 1 and "can't be measured right now" in f.calls[0],
             f"a database that hangs held up the disk's warning, or old figures were told: {shown(C)} {f.calls}")
        x._sent_at = (dt_util.utcnow() - D1 - H).isoformat(); await asyncio.wait_for(x.async_check_space(), 15); await told_now(C)
        C.ck(len(f.calls) == 2 and x._db_part is first, f"while it hangs: repeat {f.calls[1:]}, a second database part {x._db_part is not first}")
        go.set(); C.mod.engine.read_last_number = real_last; await asyncio.wait_for(first, 30)
        C.mod.DB_WAIT = 60; await x.async_check_space(); await told_now(C)
        C.ck(x.size.measured and iss(C, "space_unmeasured") is None and len(f.calls) == 2, f"after the database answered: {x.size} {shown(C)} {f.calls[2:]}")
        # two checks at once share one database part and both have the figures
        await asyncio.gather(x.async_check_space(), x.async_check_space()); C.ck(x.size.measured and iss(C, "space_unmeasured") is None, f"two checks at once: {x.size}")
    finally:
        go.set(); C.mod.DB_WAIT, C.mod.engine.read_last_number = wait, real_last; f.undo()
    await C.fresh()


async def s_urgent_again(C):
    """The message "almost full" is sent again each day while it lasts; the other steps once. A test message reaches the service."""
    f = Fake(C)
    try:
        f.notify(); f.size(*OK); x = await C.fresh(data=armed(told(C.pol(on=False, rest=45, percent=80)))); await settle(C)
        f.size(*DISK); await x.async_check_space(); await told_now(C); C.ck(f.calls == [MSG_DISK], f"setup: {f.calls}")
        await x.async_check_space(); await told_now(C); C.ck(len(f.calls) == 1, f"sent again within the day: {f.calls[1:]}")
        x._sent_at = (dt_util.utcnow() - D1 - H).isoformat(); await x.async_check_space(); await told_now(C)
        C.ck(f.calls[1:] == [MSG_DISK], f"almost full for a day, not told again: {f.calls[1:]}")
        f.size(*FULL); await x.async_check_space(); x._sent_at = (dt_util.utcnow() - D1 - H).isoformat(); await x.async_check_space(); await told_now(C)
        C.ck(len(f.calls) == 2, f"a lesser step is repeated: {f.calls[2:]}")
        await x.async_test_alert("notify.sf_phone"); await told_now(C); C.ck(len(f.calls) == 3 and "test" in f.calls[2].lower(), f"no test message: {f.calls[2:]}")
        await C.refused(x.async_test_alert("notify.nobody_here"), "no notify service")
    finally:
        f.undo()
    await C.fresh()


async def s_recovery_text(C):
    """A disk warning says to free disk space first, that keeping less history frees room inside the database only,
    and how to repack by hand (there is no Repack now any more): the same advice whether a repack fits now or not."""
    f = Fake(C)
    try:
        f.size(*OK); x = await C.fresh(data=armed(C.pol(on=False, rest=45, percent=80))); await settle(C)
        for size in ((1e10, 2e9, 1e11, 1.5e10), (1e9, 2e8, 1e11, 1.5e10), (1e9, 0, 1e11, 1.5e10)):  # no room for a copy, room for one, nothing to give back
            f.size(*size); await x.async_check_space(); t = x._alert_text("space_full")
            C.ck(t == f"The disk is 85 % full: the warning you set is reached (80 %). The history database takes {size[0] / 1e9:.1f} GB. {ON_DISK}", f"{size}: {t!r}")
            C.ck("Repack now" not in t and "recorder.purge" in t and "36500" in t, f"{size}: the advice points at a button that is gone, or not at the way by hand: {t!r}")
    finally:
        f.undo()
    await C.fresh()


async def s_monthly_repack_room(C):
    """While the recorder repacks by itself each month, a notice says when the disk has no room for that second copy;
    not while its cleanup is paused here (then it doesn't repack)."""
    f = Fake(C)
    try:
        f.size(*OK); x = await C.fresh(data={"rev": 0, "policy": C.pol(on=False)}); await settle(C)
        C.ck(C.i.auto_purge and C.i.auto_repack, f"setup: auto_purge {C.i.auto_purge}, auto_repack {C.i.auto_repack}")
        f.size(1e10, 0, 1e11, 1.5e10); await x.async_check_space(); got = iss(C, "repack_no_room")
        C.ck(got is not None and got.translation_placeholders == {"free": "15.0", "need": "22.0"}, f"no notice before a monthly repack without room: {got and got.translation_placeholders}")
        f.size(1e9, 0, 1e11, 1.5e10); await x.async_check_space(); C.ck(iss(C, "repack_no_room") is None, "the notice stays once there is room")
        C.i.auto_purge = False; f.size(1e10, 0, 1e11, 1.5e10); await x.async_check_space()
        C.ck(iss(C, "repack_no_room") is None, "a notice about a repack that doesn't run (the recorder's cleanup is paused)")
    finally:
        C.i.auto_purge = True; f.undo()
    await C.fresh()


async def s_count_hangs(C):
    """With no counts yet, a count that hangs doesn't hold up the warning; it runs in the background."""
    f = Fake(C); go = threading.Event(); real = C.mod.engine.read_usage
    try:
        f.notify(); f.size(*OK); x = await C.fresh(data=armed(told(C.pol(on=False, rest=45, percent=80)))); await settle(C)
        def hang(*a): go.wait(20); return real(*a)
        C.mod.engine.read_usage = hang; x.usage = {}; f._size = C.mod.space.Size(int(1e6), 0, int(1e12), int(4e10))
        await asyncio.wait_for(x.async_check_space(), 10); await told_now(C)
        C.ck(iss(C, "space_disk") is not None and len(f.calls) == 1, f"a count that hangs held up the warning: {shown(C)} {f.calls}")
        ws = sys.modules[f"custom_components.{C.D}.websocket"]  # the page opens meanwhile, and says the growth isn't known
        view = await asyncio.wait_for(ws._overview(x, {}), 5); C.ck(view["space"]["growth"] is None and view["space"]["counting"], f"growth while counting: {view['space'].get('growth')}")
    except TimeoutError:
        C.ck(False, "the check waited for a count that hangs")
    finally:
        go.set(); C.mod.engine.read_usage = real; f.undo()
    await C.fresh()


async def s_one_urgent_at_a_time(C):
    """Two checks at once while the urgent message is on its way send it once."""
    f = Fake(C); calls = []
    async def slow(call): calls.append(call.data.get("message")); await asyncio.sleep(0.5)
    C.h.services.async_register("notify", "sf_slow", slow)
    try:
        f.size(*OK); x = await C.fresh(data=armed(C.pol(on=False, rest=45, percent=80))); await settle(C)
        x.policy = {**x.policy, "space": {**x.policy["space"], "alert_to": "notify.sf_slow"}}
        f.size(*DISK); await x.async_check_space(); await told_now(C); await asyncio.sleep(0.6)
        x._sent_at = (dt_util.utcnow() - D1 - H).isoformat(); await asyncio.gather(x._alert(), x._alert()); await asyncio.sleep(0.6)
        C.ck(len(calls) == 2, f"the daily repeat went out {len(calls) - 1} times at once")
        # a message on its way isn't saved as delivered
        async def fails(call): await asyncio.sleep(0.5); raise RuntimeError("not delivered")
        C.h.services.async_remove("notify", "sf_slow"); C.h.services.async_register("notify", "sf_slow", fails)
        old_sent = x._sent_at = (dt_util.utcnow() - D1 - H).isoformat(); x._told = (x._told[0], old_sent)
        task = C.h.async_create_task(x._alert()); await asyncio.sleep(0.1); await x._save(); mid = (await C.store()).get("sent"); await task
        C.ck(mid == old_sent, f"a message on its way was saved as sent: {mid}, last delivered {old_sent}")
    finally:
        C.h.services.async_remove("notify", "sf_slow"); f.undo()
    await C.fresh()


async def s_problem_sensor(C):
    """The problem sensor is on for a warning, off when fine, and unknown (not on for ever) while the disk can't be seen."""
    f = Fake(C); eid = C.reg.async_get_entity_id("binary_sensor", C.D, f"{C.D}_space_problem")
    def state(): return (C.h.states.get(eid) or types.SimpleNamespace(state=None)).state
    try:
        C.ck(eid is not None, "no problem sensor")
        f.size(*OK); x = await C.fresh(data=armed(C.pol(on=False, rest=45, percent=80))); await settle(C)
        await x.async_check_space(); await C.h.async_block_till_done(); C.ck(state() == "off", f"room to spare: {state()}")
        f.size(*FULL); await x.async_check_space(); await C.h.async_block_till_done(); C.ck(state() == "on", f"80 % full, warning at 80 %: {state()}")
        f.size(1e9, 0); await x.async_check_space(); await C.h.async_block_till_done()
        C.ck(x.space_status["level"] == "unknown" and state() in ("unknown", "unavailable"), f"a disk that can't be seen: level {x.space_status.get('level')}, sensor {state()}")
        f.size(*DISK); await x.async_check_space(); await C.h.async_block_till_done(); C.ck(state() == "on", f"almost full: {state()}")
    finally:
        f.undo()
    await C.fresh()

SCENARIOS = [s_count_hangs, s_one_urgent_at_a_time, s_disk_first, s_urgent_again, s_recovery_text, s_monthly_repack_room, s_hourly, s_counts_at_first_check, s_space_unknown, s_promises_at_check, s_levels,
             s_alert_steps, s_database_trouble, s_settings_while_measuring, s_no_byte_figures, s_problem_sensor]
