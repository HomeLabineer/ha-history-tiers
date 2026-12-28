"""Where a new install starts, and the question before a save: what it says has to be what happens."""
from harness import *
from datetime import datetime
from homeassistant.util import dt as dt_util


def days(policy):
    return [policy["default_days"], policy["events_days"], policy["stats_days"]]


async def s_start_everything(C):
    """A new install keeps everything 100 years, whatever the recorder keeps, before and after its limit is raised."""
    for limit in (180, 36500):
        x = await C.fresh(limit=limit); C.ck(days(x.policy) == [36500] * 3 and not x.policy["groups"], f"limit {limit}: starts at {days(x.policy)} with {len(x.policy['groups'])} groups")
    x = await C.fresh(limit=180); await x._save(); x = await C.reload(limit=36500); C.ck(days(x.policy) == [36500] * 3, f"limit raised and restarted: {days(x.policy)}")
    x = await C.fresh(limit=180, data={"rev": 1, "start": 180}, rev=1); C.ck(days(x.policy) == [36500] * 3, f"a start from an older version still counts: {days(x.policy)}")
    x = await C.fresh(); e = await C.ent("start_all"); had = await C.rows_older(e, 1); await C.save({**x.policy, "enabled": True}); await x.async_run(); await drain(C.h)
    left = await C.rows_older(e, 1); C.ck(x.trimming and had > 400 and left == had, f"trimming on without a choice deleted something: {had} rows before, {left} after")
    x = await C.fresh(limit=180); await C.save(C.pol(on=False, rest=77)); x = await C.reload(limit=36500); C.ck(x.policy["default_days"] == 77 and not x.overview()["held"], f"a shorter first choice isn't used: {days(x.policy)}, held {x.overview()['held'][:2]}")


async def s_start_keeps_all(C):
    """Without its nightly cleanup the recorder keeps everything, and so do the first settings. Lost settings: nobody knows, so everything too."""
    from homeassistant.helpers.storage import Store
    await C.fresh(limit=10); await C.unload(); C.i.auto_purge = False
    async with C.h.data["history_tiers_writing"]:  # behind a write that is still under way, as a removal does, or that write brings the file back
        await Store(C.h, 1, "history_tiers").async_remove()
    C.h.config_entries.async_update_entry(C.h.config_entries.async_get_entry("e1"), data={})  # a new install, not one that lost its file
    try:
        x = await C.setup(); C.ck(days(x.policy) == [36500] * 3, f"cleanup off, limit 10: starts at {days(x.policy)}")
        C.ck(all(c["before"] == [None, None] or c["before"][0] is None for c in (await x.async_preview(C.pol(rest=90)))["changes"]), "cleanup off, but the question says something is kept shorter now")
    finally:
        C.i.auto_purge = True
    x = await C.fresh(limit=10, armed=True); C.ck(x.broken and days(x.policy) == [36500] * 3, f"lost settings start at {days(x.policy)}")


async def s_nothing_changes(C):
    """Turning it on without picking anything deletes nothing: the question says 60 days become 100 years, or that nothing changes."""
    for limit in (60, 36500):
        x = await C.fresh(limit=limit); seen = await x.async_preview(x.policy)
        C.ck(seen["changes"] and not seen["total"] and all(c["before"] == [limit] and c["after"] == [36500] and not c["delete"] for c in seen["changes"]), f"limit {limit}, no choice made: {seen['total']} rows, {seen['changes'][:3]}")
    x = await C.reload(limit=36500); on = {**x.policy, "enabled": True}; await x.async_preview(on); await x.async_set_policy(on, x.rev); C.ck(x.trimming and not x.waits(), f"can't be turned on as it starts: {x.waits()}")


async def s_says_what_happens(C):
    """Counts and days in the question against the rows in the database, before and after the run."""
    one, two, three = [await C.ent(f"says_{n}", rows=300) for n in ("a", "b", "c")]
    x = await C.fresh(limit=36500); raw = C.pol(rest=200, events=120, stats=100, groups=[C.grp("short", 50, ("entity", one)), C.grp("long", None, ("entity", two))])
    seen = await x.async_preview(raw); each = {name: (count, keep) for name, count, keep in seen["each"]}
    C.ck(each.get(one) == (await C.rows_older(one, 50), 50) and each[one][0] > 200, f"one: {each.get(one)}"); C.ck(two not in each, f"kept forever, yet listed: {each.get(two)}")
    C.ck(each.get(three) == (await C.rows_older(three, 200), 200), f"the rest: {each.get(three)}")
    C.ck(sum(c["delete"] for c in seen["changes"]) == seen["total"] + seen["events"] + seen["stats"] and sum(n for n, _k in each.values()) == seen["total"], "the parts don't add up to the total")
    C.ck(not any("names" in c for c in seen["changes"]) and {c["kind"] for c in seen["changes"]} >= {"!events", "!stats"}, "events or averages missing")
    C.ck(all(c["before"] == [36500] for c in seen["changes"]), "before it is on, the recorder's own limit is what counts")
    C.ck([c["after"] for c in seen["changes"] if c["kind"] == "!events"] == [[120]] and seen["stops"] == [], f"events or stops: {seen['stops']}")
    at = dt_util.as_local(datetime.fromisoformat(seen["next"])); C.ck((at.hour, at.minute, at.second) == (3, 30, 0) and 0 < (at - dt_util.now()).total_seconds() <= 86400 + 3600, f"next run {at}")
    keep = await C.rows_older(two, 0); await x.async_set_policy(raw, x.rev); C.ck(await C.rows_older(one, 50) == each[one][0], "saving itself deleted")
    await x.async_run(); await drain(C.h)
    C.ck((await C.rows_older(one, 50), await C.rows_older(three, 200), await C.rows_older(two, 0)) == (0, 0, keep), "the run did something else than the question said")
    again = await x.async_preview(raw); C.ck(one not in {e[0] for e in again["each"]} and all(c["before"] == c["after"] for c in again["changes"]), "after the run the same settings still change something")
    # held: renamed into nothing special, so the longer promise counts; the question has to say that, not what the settings say
    x.ledger.promises[three] = C.mod.Keep.of(280); held = await x.async_preview(raw); got = {tuple(c["after"]) for c in held["changes"]}
    C.ck((280,) in got and held["held"] >= 1 and three not in {e[0] for e in held["each"]}, f"a promise that still counts isn't in the question: {got}")


async def s_one_count(C):
    """Two questions at once are counted one after the other; the nightly run doesn't wait for a question."""
    x = await C.fresh(); real, busy, most = x._count, [0], [0]
    async def slow(policy, saved, *_rest):
        if not saved: busy[0] += 1; most[0] = max(most[0], busy[0]); await asyncio.sleep(.05)
        try: return await real(policy, saved)
        finally: busy[0] -= not saved
    x._count = slow; await asyncio.gather(*(x.async_preview(C.pol(rest=r)) for r in (100, 110, 120))); C.ck(most[0] == 1, f"{most[0]} counts at the same time")
    await x.async_set_policy(C.pol(rest=100), x.rev)
    async with x._preview_lock: await asyncio.wait_for(x.async_run(), 20)
    await drain(C.h); await C.fresh()


async def s_progress(C):
    """The question counts every row again, but takes the sizes of the last count (they take minutes), and says how far it is."""
    x = await C.fresh(); await x.async_refresh(); eng = C.mod.engine; real, step, asked, said = eng.database_usage.get_database_usage, x._step, [], []
    had = {n: dict(u) for n, u in x.usage.items()}; one = max(had, key=lambda n: had[n]["rows"]); C.ck(had[one]["bytes"] > 0, "no size to start from")
    x.usage[one] = {**had[one], "rows": 1, "bytes": had[one]["bytes"] / had[one]["rows"]}  # an old count: the rows have to come from the database
    eng.database_usage.get_database_usage = lambda *a: (asked.append(1), real(*a))[1]; x._step = lambda *a: (step(*a), said.append(x.progress))[0]
    try:
        r = await x.async_preview(C.pol(rest=30)); C.ck(not asked, "the question measures every size again")
        C.ck(x.usage[one]["rows"] >= had[one]["rows"] and abs(x.usage[one]["bytes"] / x.usage[one]["rows"] - had[one]["bytes"] / had[one]["rows"]) < 1, f"rows or size per row wrong without measuring: {x.usage[one]} was {had[one]}")
        C.ck(r["total"] > 0 and r["bytes"] > 0, "no rows or no size in the question"); steps = [s["percent"] for s in said if s]
        C.ck(len(steps) >= 4 and steps == sorted(steps) and steps[-1] <= 100 and x.progress is None, f"progress doesn't go up, or stays afterwards: {steps} {x.progress}")
        said.clear(); await x.async_refresh(); C.ck(asked and not any(said), "a full count doesn't measure sizes, or shows as a question's progress")
        asked.clear(); x.usage = {}; await x.async_preview(C.pol(rest=30)); C.ck(asked and any(u["bytes"] for u in x.usage.values()), "without earlier sizes they aren't measured")
        x._count, count = (lambda *_a: 1 / 0), x._count
        try: await x.async_preview(C.pol(rest=30))
        except ZeroDivisionError: pass
        finally: x._count = count
        C.ck(x.progress is None, "a failed count leaves its progress standing")
    finally:
        eng.database_usage.get_database_usage = real; del x._step
    await C.fresh()


SCENARIOS = [s_start_everything, s_start_keeps_all, s_nothing_changes, s_says_what_happens, s_one_count, s_progress]
