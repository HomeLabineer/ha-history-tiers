"""The file behind Download diagnostics, made to be put in a public GitHub issue.

Only numbers, times, fixed words and Home Assistant's own version numbers. Never a name somebody chose or that tells about the home:
no entities, devices, rooms, groups, integrations, notify services or messages from errors, since those can quote any of them.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Callable
from typing import Any

from homeassistant.components.recorder import get_instance
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import __version__ as HA_VERSION
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

from .const import DOMAIN, FOREVER_DAYS
from .guard import GUARD

# What can be wrong with the saved settings, as the manager says it. Anything else can quote a name, so it is only "other"
WRONG = {
    "The settings file is missing or damaged", "The promises in the settings file were changed outside History Tiers", "There are no saved settings",
    "The settings file has lost its promises", "The database has no record of these settings, as after a new database, or when the revision isn't recorded",
    "The settings are older than the history in the database, as after restoring a backup",
}


async def async_get_config_entry_diagnostics(hass: HomeAssistant, entry: ConfigEntry) -> dict[str, Any]:
    """Every part by itself: when something is broken, the rest has to come out all the same."""
    manager = hass.data.get(DOMAIN)
    parts: dict[str, Callable[[], Any]] = {"recorder": lambda: _recorder(hass)}
    if manager is not None:
        parts |= {"state": lambda: _state(hass, manager), "settings": lambda: _settings(manager), "size": lambda: _size(manager), "history": lambda: _history(manager)}
    out: dict[str, Any] = {"home_assistant": HA_VERSION, "loaded": manager is not None, "trimming_was_on": bool(entry.data.get("armed"))}
    for name, part in parts.items():
        try:
            out[name] = part()
        except Exception as err:  # noqa: BLE001 - only what kind of error: its text can quote a name
            out[name] = {"failed": type(err).__name__}
    return out


def _recorder(hass: HomeAssistant) -> dict[str, Any]:
    instance, guard = get_instance(hass), hass.data.get(GUARD)
    return {
        "engine": str(instance.dialect_name), "version": str(getattr(instance.database_engine, "version", None)), "recording": instance.recording, "backlog": instance.backlog,
        "keep_days": instance.keep_days, "auto_purge": instance.auto_purge, "auto_repack": instance.auto_repack,
        "paused_by_us": guard is not None, "configured": guard and {k: guard.get(k) for k in ("keep_days", "auto_purge")},
    }


def _state(hass: HomeAssistant, m: Any) -> dict[str, Any]:
    error = m.broken and m.broken["error"]
    return {
        "started": m.started, "blocked": m.blocked, "armed": m.armed, "broken": error if not error or error in WRONG else "other",
        "version_problem": m.version_problem, "checked_until": m.overview()["version"]["valid_until"], "checked_list_fetched": m._tested.get("fetched"),  # noqa: SLF001
        "waiting": bool(m.waits()), "clock_wait": m.clock_wait, "unsaved": m.unsaved, "unrecorded": m.unrecorded, "unsettled": m.unsettled, "counting": m.counting, "progress": m.progress,
        "revision": m.rev, "generation": m.gen, "held": len(m.held_view()), "others_that_purge": len(m.purge_callers()), "notes": len(m.notes()),
        "changed": m.changed, "last_run": m.last_run, "last_good": m.last_good, "waited": m.waited, "now": dt_util.utcnow().isoformat(),
    }


def _settings(m: Any) -> dict[str, Any]:
    p = m.policy
    return {
        **{k: p[k] for k in ("enabled", "time", "default_days", "events_days", "stats_days", "trim_untested")}, "moved": len(p["moved"]),
        "groups": [{"days": g["days"], "rules": dict(Counter(r["type"] for r in g["members"])), "categories": sorted(r["value"] for r in g["members"] if r["type"] == "kind")} for g in p["groups"]],
        "disk_warning": {"percent": p["space"]["percent"], "sent_to_someone": bool(p["space"]["alert_to"])},
        "promises": {"forever" if days >= FOREVER_DAYS else str(int(days)): n for days, n in sorted(Counter(k.days for k in m.ledger.promises.values()).items())},
    }


def _size(m: Any) -> dict[str, Any]:
    view = m.space_view()
    return {k: view[k] for k in ("level", "days", "growth", "size") if k in view}


def _history(m: Any) -> dict[str, Any]:
    now, kinds = dt_util.utcnow().timestamp(), defaultdict(lambda: {"entities": 0, "gone": 0, "rows": 0, "rows_a_day": 0.0, "bytes": 0, "oldest_days": 0})
    age = lambda at: round((now - at) / 86400) if at else 0  # noqa: E731
    for e in m.overview()["entities"]:
        k = kinds[e["kind"]]
        k["entities"] += 1
        k["gone"] += e["gone"]
        k["rows"] += e["rows"]
        k["rows_a_day"] = round(k["rows_a_day"] + e["day"], 1)
        k["bytes"] += e["bytes"]
        k["oldest_days"] = max(k["oldest_days"], age(e["oldest"]))
    return {"counted": m.usage_at, "categories": dict(kinds), "shared": {k: {"rows": rows, "oldest_days": age(oldest), "last_week": week} for k, (rows, oldest, week) in m.shared.items()}}
