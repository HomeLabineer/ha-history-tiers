"""Problems found in the review before the first release. Each check fails on the code from before its fix."""
from harness import *  # noqa: F403
import threading
from datetime import timedelta
from homeassistant.helpers.storage import Store


async def armed(C, days=200):
    x = await C.fresh(); await C.save(C.pol(rest=days)); await later(C.h, x); await drain(C.h); return x


async def s_left_behind(C):
    """The files were deleted before the entry was removed, so the settings stayed. A new install doesn't pick them up and trim."""
    e = await C.ent("release_left", C.one); x = await armed(C, 30); entry = C.h.config_entries.async_get_entry("e1")
    C.ck(x.policy["enabled"] and entry.data.get("armed") and entry.data.get("saved"), f"setup: {dict(entry.data)}"); await C.unload()
    kept = await C.store(); C.ck(kept.get("policy", {}).get("enabled"), "setup: no settings left")
    C.h.config_entries.async_update_entry(entry, data={}); C.h.data.pop(C.mod.GUARD, None)  # what a new entry has
    x = await C.setup(); before = await C.rows_older(e, 30)
    C.ck(not x.policy["enabled"] and not x.armed and not x.broken and x.policy["default_days"] == 36500, f"settings of an earlier install are used: {x.policy['enabled']} {x.policy['default_days']} {x.broken}")
    await C.refused(x.async_run(), "turned off"); await x._nightly(None); await drain(C.h)
    C.ck(before and await C.rows_older(e, 30) == before, "a new install trimmed with the settings of an earlier one")
    await C.unload(); x = await C.setup(); C.ck(not x.policy["enabled"] and not x.broken, f"and after a restart: {x.broken}")
    await C.fresh()


async def s_removed_not_unloaded(C):
    """Home Assistant removes an entry also when unloading failed: the manager has to stop then."""
    x = await armed(C); go = await C.blocked()
    try:
        await x.async_run(); permit = x._permit; C.ck(permit.open > 0, "setup: nothing queued")
        await C.comp.async_remove_entry(C.h, C.h.config_entries.async_get_entry("e1"))  # without an unload before it
        C.ck(x.stopped and not permit.valid and not x._unsub and x._unsub_nightly is None and C.D not in C.h.data, "removed, but the old one can still trim")
    finally:
        go.set()
    await drain(C.h); C.h.data[C.D] = x; await C.fresh()  # the entry is still loaded as far as Home Assistant knows


async def s_question_with_switch(C):
    """The question before a save is about the settings in it, also the switch to trim on unchecked versions."""
    x = await armed(C); mod, real, tested = C.mod, C.mod.HA_VERSION, x._tested
    try:
        mod.HA_VERSION, x._tested = "2099.1.0", {}
        on = await x.async_preview(C.pol(rest=100, trim_untested=True)); off = await x.async_preview(C.pol(rest=100))
        C.ck(not on["stops"], f"switched on in this save, yet it says trimming waits: {on['stops']}"); C.ck(len(off["stops"]) == 1, f"left off, but: {off['stops']}")
    finally:
        mod.HA_VERSION, x._tested = real, tested
    await C.fresh()


async def s_old_page_trims(C):
    """Trim now in a page from before someone else saved."""
    x = await armed(C); ws = sys.modules[f"custom_components.{C.D}.websocket"]; shown = x.rev; await C.save(C.pol(rest=30))
    await C.refused(ws._run(x, {"rev": shown}), "changed somewhere else"); C.ck(x.last_run is None, "an old page trimmed with newer settings")
    await ws._run(x, {"rev": x.rev}); C.ck(x.last_run, "a page that is up to date can't trim"); await drain(C.h); await C.fresh()


async def s_other_line(C):
    """A fetched list counts only for the release line it was made for."""
    x = await armed(C); good = {"versions": ["2026.12"], "valid_until": "2099-01-01", "fetched": dt_util.utcnow().isoformat()}
    for line, kept in ((C.mod.RELEASE_LINE, True), ("0.0", False), (None, False)):
        x._tested = {**good, **({"line": line} if line else {})}; await x._save(); x = await C.reload()
        C.ck(bool(x._tested) == kept, f"a list of line {line}, this is {C.mod.RELEASE_LINE}: {x._tested}")
    await C.fresh()


async def s_list_withdrawn(C):
    """The list runs out or no longer names this version while deletions are queued: they stop within minutes."""
    e = await C.ent("release_list", C.two); x = await armed(C, 30); mod, real = C.mod, C.mod.TESTED_UNTIL; n = await C.rows_older(e, 30); go = await C.blocked()
    try:
        await x.async_run(); permit = x._permit; C.ck(n and permit.open > 0 and permit.valid, "setup: nothing queued")
        mod.TESTED_UNTIL, x._tested = "2000-01-01", {}; await x._tick()
        C.ck(not permit.valid and C.issue("untested_version"), "the list ran out, but what was queued goes on")
        go.set(); await drain(C.h); C.ck(await C.rows_older(e, 30) == n, "deleted after the list ran out")
    finally:
        go.set(); mod.TESTED_UNTIL = real
    await C.fresh()


async def s_stop_with_stuck_database(C):
    """A stop doesn't wait for ever for a database that hangs."""
    x = await armed(C); go, real, wait = threading.Event(), C.mod.engine.read_names, C.mod.asyncio.wait_for; asked = []
    async def quick(what, timeout): asked.append(timeout); return await wait(what, min(timeout, 1) if timeout else timeout)
    C.mod.engine.read_names = lambda *_a: go.wait(20) and {}
    fake = type("A", (), {**{k: getattr(asyncio, k) for k in dir(asyncio) if not k.startswith("__")}, "wait_for": staticmethod(quick)}); C.mod.asyncio = fake
    try:
        t = time.monotonic(); await asyncio.wait_for(x._look(last=True), 12); C.ck(time.monotonic() - t < 8 and 10 in asked, f"a stop waited {time.monotonic() - t:.0f} s, limits {asked}")
    except TimeoutError:
        C.ck(False, "a stop hangs with the database")
    finally:
        go.set(); C.mod.engine.read_names, C.mod.asyncio = real, asyncio
    await C.fresh()


SCENARIOS = [s_left_behind, s_removed_not_unloaded, s_question_with_switch, s_old_page_trims, s_other_line, s_list_withdrawn, s_stop_with_stuck_database]
