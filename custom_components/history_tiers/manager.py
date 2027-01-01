"""Keeps the settings, the nightly run and the safety check."""

from __future__ import annotations

import asyncio
import dataclasses
from collections import defaultdict
from dataclasses import replace
from datetime import datetime, timedelta
import json
import logging
import math
from pathlib import Path
from typing import Any
from uuid import uuid4
import hashlib

from homeassistant.const import __version__ as HA_VERSION, EVENT_CALL_SERVICE, EVENT_HOMEASSISTANT_STOP, EVENT_STATE_CHANGED
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryNotReady, HomeAssistantError
from homeassistant.helpers import area_registry as ar, device_registry as dr, entity_registry as er, issue_registry as ir
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.event import async_call_later, async_track_time_change, async_track_time_interval
from homeassistant.helpers.recorder import get_instance
from homeassistant.helpers.start import async_at_started
from homeassistant.helpers.storage import Store
from homeassistant.loader import async_get_integrations
from homeassistant.util import dt as dt_util

from . import engine, space
from .const import DEFAULT_POLICY, DOMAIN, FOREVER_DAYS, RELEASE_LINE, REVISION_AGAIN, REVISION_EVENT, STORE_KEY, STORE_VERSION, TESTED, TESTED_UNTIL, TESTED_URL, WRITING
from .guard import GUARD, pause, release_guard
from .ledger import EVENTS, FOREVER, STATS, Keep, Ledger
from .kinds import KINDS, classify, from_device
from .policy import Entity, PolicyError, length, longest_needed, matches, resolve, validate

_LOGGER = logging.getLogger(__name__)
CHECK_EVERY = timedelta(hours=1)
LIMIT_FIRST = f"First set purge_keep_days: {FOREVER_DAYS} under recorder: in configuration.yaml and restart."
SYNC_WAIT = 120  # seconds a count waits for the recorder to finish what is queued (renames) before it may forget names
DB_WAIT = 120  # seconds the hourly check waits for the database's size before it counts as not measured
REPEAT = timedelta(days=1)  # an urgent warning that stays is sent again this often
SETTLED = 300  # seconds after which a new revision must be in the database, on top of the recorder's own commit interval


def _landed(path: str, stamp: str) -> bool:
    """Is this the file that was just written? Home Assistant only logs a write that fails."""
    try:
        return json.loads(Path(path).read_bytes())["data"]["stamp"] == stamp
    except (OSError, ValueError, KeyError, TypeError):
        return False


def _digest(*what: Any) -> str:
    return hashlib.sha256(json.dumps(what, sort_keys=True).encode()).hexdigest()


def all_devices(devs: dr.DeviceRegistry) -> list[dr.DeviceEntry]:
    """Iterating the registry gives entries on new versions and IDs on older ones."""
    return [d for x in devs.devices if (d := devs.async_get(x) if isinstance(x, str) else x)]


class Manager:
    """One per Home Assistant."""

    def __init__(self, hass: HomeAssistant, entry) -> None:
        self.hass, self.entry = hass, entry
        self.store: Store[dict[str, Any]] = Store(hass, STORE_VERSION, STORE_KEY, atomic_writes=True)  # whole or not at all, also when the power fails
        self.usage_store: Store[dict[str, Any]] = Store(hass, STORE_VERSION, f"{STORE_KEY}.usage")
        self._writing: asyncio.Lock = hass.data.setdefault(WRITING, asyncio.Lock())
        self.policy: dict[str, Any] = validate(DEFAULT_POLICY)
        self.ui_policy: dict[str, Any] | None = None  # the saved settings, when they could be read
        self.kept: dict[str, Any] | None = None  # what the file had, readable or not: written back until a person saves
        self.broken: dict[str, Any] | None = None  # settings or promises that can't be read
        self.rev = 0  # goes up with every change, so an old page can't save over a newer one
        self.armed = False  # trimming was turned on once, so long history may exist that only the guard protects
        self.ledger = Ledger()  # what every entity was promised
        self.clock_wait: str | None = None
        self._clock: str | None = None
        self._clock_paused = False
        self._update_soon = False
        self._tested: dict[str, Any] = {}  # the project's list of checked versions, as last fetched (TESTED_URL)
        self.unrecorded = False  # the revision doesn't reach the database, so a restored backup wouldn't be noticed
        self._marked = (0, 0.0)  # the revision, and since when
        self._fired = 0  # the last revision sent as an event
        self._unread = False  # the settings file couldn't be opened; it may be fine, so it isn't written over until a person saves
        self.unsaved = False  # the last write of the settings file failed
        self._purged_at: datetime | None = None
        self.kinds: dict[str, str] = {}  # last known category of entities that only exist as a state
        self._note_soon = None
        self.page = False
        self._held_asked: tuple[str, str] | None = None  # the last question about held history: its number and what it was about
        self._stored_ids: dict[str, str] = {}
        self.ids: dict[str, str] = {}  # entity registry id per entity, to notice renames that happened while this wasn't running
        self.started = self.stopped = False
        self.blocked = False  # turned on, but the recorder limit is too short
        self.last_run: dict[str, Any] | None = None
        self.usage: dict[str, dict[str, Any]] = {}
        self.usage_at: str | None = None
        self.shared: dict[str, list[Any]] = {}  # events and averages: rows, oldest, rows in the last week
        self.unsettled = False  # the last stop came before it was known which history every promise is about
        self._ended_well = False
        self.names: dict[str, str] = {}  # integration names for people
        self._previewed: dict[tuple[int, str], tuple[str, str]] = {}  # revision and settings: the number of the last question about them, and what it was about
        self._count_lock = asyncio.Lock()
        self._trim_lock = asyncio.Lock()
        self._preview_lock = asyncio.Lock()
        self.progress: dict[str, Any] | None = None  # how far the count for the page's question is: percent and what it is doing
        self._permit = engine.Permit(self._trim_done)  # for ordinary runs
        self._unsub: list[Any] = []
        self._unsub_nightly = None
        self.size: space.Size | None = None
        self.space_status: dict[str, Any] = {}
        self._alerted = "ok"  # the worst that was told, and to whom
        self._calm: str | None = None  # since when it is less bad than that
        self._sent_at: str | None = None  # when the last message went out
        self._told: tuple[str, str | None] = ("ok", None)  # what was really delivered: only this is saved
        self._db_part: asyncio.Task | None = None  # the part of the hourly check that asks the database, and since when
        self._db_part_at = 0.0
        self._counting_first = False
        self.last_good: str | None = None  # when the last nightly work was really carried out
        self.waited: str | None = None  # when trimming last waited for something that can take weeks
        self.changed: str | None = None  # when a person last saved or confirmed: nights before that don't count as missed
        self._written: str | None = None  # what the settings file has of what changes by itself
        self.gen = 0  # goes up when the promises change; the database records rev + gen, so a backup from before either is noticed
        self._saved: Any = None  # the promises as last written, per name and per history
        self._registry_seen = 0  # registry changes so far: a count that saw an older registry must not forget names
        self._renamed, self._settled = 0, -1  # the last of them that was a rename, and up to where the recorder has carried them out

    async def async_start(self) -> None:
        # Until the file is understood, the recorder's own cleanup stays paused if trimming was ever on: nothing in the file, and no
        # file that can't be opened, may end the start before async_check_limit has decided
        if self.entry.data.get("armed"):
            pause(self.hass)
        error, counted = None, {}
        async with self._writing:  # after a reload, what the old manager was still writing
            try:
                data = await self.store.async_load() or {}
            except Exception as err:  # noqa: BLE001 - a disk error, or a file from a newer version
                _LOGGER.error("The settings file can't be opened: %s", err)
                data, error, self._unread = {}, f"The settings file can't be opened: {err}", True
            try:
                counted = await self.usage_store.async_load() or {}  # counting is slow, so not at every start
            except Exception as err:  # noqa: BLE001 - counts can always be made again
                _LOGGER.warning("The saved counts can't be opened: %s", err)
        if not isinstance(data, dict):
            data, error = {}, "The settings file is missing or damaged"
        if data and not (self.entry.data.get("saved") or self.entry.data.get("armed")):
            # The files of an earlier install: when the integration is deleted before its entry, Home Assistant never asks to remove them.
            # A new install starts with nothing, as after a proper removal, and trims only once a person turns it on
            _LOGGER.warning("Settings of an earlier install were found and are not used. Everything is kept until you choose")
            data, counted = {}, {}
        if data.get("armed"):
            pause(self.hass)
        try:
            self._read(data, counted)
        except Exception as err:  # noqa: BLE001 - whatever is wrong with the file, the history must stay
            _LOGGER.error("The saved settings can't be used: %s", err)
            error = error or f"The settings file is damaged: {err}"
            self._read({}, {})
        if not data and not self._unread:
            # A new install counts on from the time, so it's always past the numbers of an earlier install, and a settings file from
            # that one is noticed as old
            self.rev = max(self.rev, int(dt_util.utcnow().timestamp() // 60))
        self._clock_ok()
        self.armed = bool(data.get("armed", False) or self.entry.data.get("armed", False))
        if not data and self.entry.data.get("saved"):
            # Not a new install: there was a file. Without it nobody knows what was promised, also when trimming was never on as far as
            # this Home Assistant knows, because it can be a restored one whose database is newer
            error = error or "The settings file is missing or damaged"
        try:
            self.ledger = Ledger.load(data.get("ledger", {}), data.get("history"), data.get("names"))
            if "check" in data and data["check"] != _digest(data.get("ledger"), data.get("history"), data.get("names")):
                error = error or "The promises in the settings file were changed outside History Tiers"  #
            if data.get("policy"):
                self.ui_policy = validate(data["policy"])
            elif self.armed and not error:
                error = "There are no saved settings" if data else "The settings file is missing or damaged"
        except Exception as err:  # noqa: BLE001 - whatever is wrong with the file, the history must stay
            _LOGGER.error("The saved settings can't be used: %s", err)
            error = str(err) or type(err).__name__
        if self.armed and "ledger" not in data:  # also with YAML: without the promises nobody knows what must stay
            error = error or "The settings file is missing or damaged"
        if self.armed and not error and not self.ledger.promises:  # turning trimming on always promises something
            error = "The settings file has lost its promises"
        # The database knows the last revision of the settings. Older settings mean a backup was restored without its database
        try:
            seen = await asyncio.wait_for(self._revision_in_database(), DB_WAIT)
        except Exception as err:  # noqa: BLE001 - also one that hangs
            # Without it a restored backup can't be noticed: the recorder's cleanup stays paused and Home Assistant tries the start again
            # later
            pause(self.hass)
            raise ConfigEntryNotReady(f"The database can't be read yet: {err or type(err).__name__}") from err
        if seen is None:
            self.usage, self.usage_at = {}, None
            self.ledger = Ledger(self.ledger.promises)  # another database: its ids mean something else
            self.unsettled = False  # and what those promises were about isn't in it, so no history here is kept for them
        if data and seen is None and not error:  # also before trimming was ever on: a backup from then can come back too
            error = "The database has no record of these settings, as after a new database, or when the revision isn't recorded"
        seen = seen or 0
        # The database is behind the file: after a crash, or because the revision isn't recorded any more, and then an older file would
        # look just like this. So nothing is trimmed until the number of now has arrived
        self.unrecorded = bool(data) and seen < self.marker
        if data and seen > self.marker:  # data: a new install after a removal has no file, but the database remembers
            error = error or "The settings are older than the history in the database, as after restoring a backup"
        if error and not self.armed:  # whether trimming was on since is unknown, so everything stays, and the recorder's cleanup with it
            self.armed = True
        if self.armed and not self.entry.data.get("armed"):  # also there, so the recorder can be paused before this file is read
            self.hass.config_entries.async_update_entry(self.entry, data={**self.entry.data, "armed": True})
        # Written down, because the next start can't see it any more: the revision moves up below and is saved
        error = error or (data.get("suspect") and str(data["suspect"]))
        suspect = error  # about the file; kept also while the YAML can't be read, or fixing the YAML would trust it again
        self.rev += max(0, seen - self.marker)  # from here on the database's number is no news
        self.kept = data.get("policy")
        if error:
            self.broken = {"error": error}
            if suspect:
                self.broken["suspect"] = suspect  # a file that can't be trusted stays so until a person saves or confirms
        if self.ui_policy:
            self.policy = self.ui_policy
        else:
            self.policy = validate(DEFAULT_POLICY)  # nothing saved yet, or lost settings: everything is kept until a person picks something
        self._catch_up_renames()
        self._unsub.append(self.hass.bus.async_listen(er.EVENT_ENTITY_REGISTRY_UPDATED, self._registry_changed))
        for changed in (dr.EVENT_DEVICE_REGISTRY_UPDATED, ar.EVENT_AREA_REGISTRY_UPDATED):
            self._unsub.append(self.hass.bus.async_listen(changed, self._surroundings_changed))
        self._unsub.append(async_track_time_interval(self.hass, self._hourly, CHECK_EVERY))
        self._unsub.append(async_track_time_interval(self.hass, self._tick, timedelta(minutes=5)))
        self._unsub.append(self.hass.bus.async_listen(EVENT_CALL_SERVICE, self._service_called))
        self._unsub.append(self.hass.bus.async_listen(EVENT_STATE_CHANGED, self._surroundings_changed, event_filter=self._measures_changed))
        await self.async_check_limit()
        if not self._unread and not self.unsaved and not self.entry.data.get("saved"):  # from here on there is a file, so a missing one is a lost one
            self.hass.config_entries.async_update_entry(self.entry, data={**self.entry.data, "saved": True})
        self._schedule()

        async def started(_hass) -> None:
            # Entities without a registry entry only exist now, so this can't be done earlier
            if self.stopped:
                return
            if self.armed and not self.broken:
                self.ledger.lengthen(self._keeps(self.policy))  # what turned up while this was off: longer counts at once, shorter is held
            self._note_ids()
            self.started = True
            await self.async_check_limit()
            self._note_soon = self._note_soon or async_call_later(self.hass, 5, self._note)  # also keeps what category state-only entities have
            self.hass.async_create_background_task(self.async_check_space(), "history_tiers first space check")

        self._unsub.append(async_at_started(self.hass, started))
        self._unsub.append(self.hass.bus.async_listen(EVENT_HOMEASSISTANT_STOP, self._stopping))

    def _read(self, data: dict[str, Any], counted: Any) -> None:
        """The plain fields of the saved files. A value that can't be read raises here, before anything relies on it."""
        def when(value: Any) -> Any:
            if value is not None and (not isinstance(value, str) or dt_util.parse_datetime(value) is None):
                raise ValueError(f"not a time: {value!r}")
            return value

        def number(value: Any) -> bool:
            return isinstance(value, int | float) and not isinstance(value, bool)

        def count(value: Any, whole: bool = False) -> Any:
            if not number(value) or not 0 <= value < math.inf or (whole and not isinstance(value, int)):
                raise ValueError(f"not a count: {value!r}")
            return value

        def names(value: Any) -> dict[str, str]:
            if not isinstance(value, dict) or not all(isinstance(k, str) and isinstance(v, str) for k, v in value.items()):
                raise ValueError("a list of names can't be read")
            return value

        usage = counted.get("usage", {}) if isinstance(counted, dict) else None
        try:  # counts can always be made again, so wrong counts are only dropped
            if not isinstance(usage, dict) or not all(isinstance(u, dict) and all(number(u.get(k)) for k in ("rows", "bytes", "week")) for u in usage.values()):
                raise ValueError("counts")
            self.usage, self.usage_at = usage, when(counted.get("at"))
            self.shared = {k: v for k, v in (counted.get("shared") or {}).items() if isinstance(v, list) and len(v) == 3 and number(v[0]) and number(v[2]) and (v[1] is None or number(v[1]))}
        except (ValueError, AttributeError):
            self.usage, self.usage_at, self.shared = {}, None, {}
        self.unsettled = data.get("unsettled") is True
        self.kinds, self.ids = names(data.get("kinds", {})), names(data.get("ids", {}))
        self._stored_ids = dict(self.ids)  # as they were when this stopped: a name that is someone else's now is gone too
        run = data.get("last_run")
        if run is not None and not isinstance(run, dict):
            raise ValueError("the last run can't be read")
        self.last_run = run
        self._alerted = data.get("alerted", "ok") if isinstance(data.get("alerted", "ok"), str) else "ok"
        self.waited, self.last_good = when(data.get("waited")), when(data.get("last_good", (run or {}).get("at")))
        self._calm, self.changed = when(data.get("calm")), when(data.get("changed")) or dt_util.utcnow().isoformat()
        self._sent_at = when(data.get("sent"))
        got = _tested_list(data.get("tested"))
        self._tested = {**got, "line": RELEASE_LINE} if got and data["tested"].get("line") == RELEASE_LINE else {}  # another line's checks say nothing about this code
        self._told = (self._alerted, self._sent_at)
        self.rev = count(data.get("rev", 0), True)
        self.clock_wait, self._clock = when(data.get("clock_wait")), when(data.get("clock"))
        self.gen, self._saved = count(data.get("gen", 0), True), (data.get("ledger"), data.get("history", {}))

    @callback
    def async_stop(self) -> None:
        """Stop for good: nothing queued or under way may delete after this. The recorder's cleanup stays paused if it would delete
        long history; a restart or removal gives it back."""
        self.stopped = True
        self._permit.valid = False
        if self._db_part and not self._db_part.done():
            self._db_part.cancel()
        if self._note_soon:
            self._note_soon()
            self._note_soon = None
        for unsub in self._unsub:
            unsub()
        self._unsub = []
        if self._unsub_nightly:
            self._unsub_nightly()
            self._unsub_nightly = None

    async def _save(self) -> None:
        """Writes, in the order asked. Asked after the stop: not at all, a newer manager may own the file by then. Asked before: it
        lands before a newer manager reads the file (the lock is shared and first come, first served)."""
        if self.stopped:
            return
        if self._unread and self.broken:
            async_dispatcher_send(self.hass, DOMAIN)
            self._mark()
            return  # what is in the file may be fine: a restart can read it again
        self._unread = False
        stamp, landed = uuid4().hex, True
        async with self._writing:
            written = self._by_itself()
            # All of it read here, with the lock: what waited for an earlier write would mix old promises with newer settings
            promises, history, names = self.ledger.dump(), self.ledger.dump_history(), self.ledger.dump_names()
            if (promises, history) != self._saved:
                self.gen += 1  # longer promises are a change too: a backup from before them must be noticed
            self._saved = promises, history
            if self.marker != self._marked[0]:
                self._marked = (self.marker, self.hass.loop.time())
            await self._write(self.store, {
                "policy": self.ui_policy or self.kept, "rev": self.rev, "armed": self.armed,
                **({} if self.broken and not self.ledger.promises else {"ledger": promises, "history": history, "names": names, "check": _digest(promises, history, names)}),
                "ids": self.ids, "last_run": self.last_run,
                "gen": self.gen, "suspect": (self.broken or {}).get("suspect"), "alerted": self._told[0], "calm": self._calm, "sent": self._told[1], "changed": self.changed, "clock": self._clock, "clock_wait": self.clock_wait,  "kinds": self.kinds, "unsettled": self.unsettled or not (self._ended_well or self.broken), "waited": self.waited, "last_good": self.last_good, "tested": self._tested or None, "stamp": stamp,
            })
            if not self.hass.is_stopping:  # then Home Assistant writes it later
                landed = await self.hass.async_add_executor_job(_landed, self.store.path, stamp)
        if not landed and not self.unsaved:
            _LOGGER.error("The settings couldn't be written to %s. They are lost at the next restart", self.store.path)
        self.unsaved = not landed
        self._written = written
        if not self.stopped:
            self._issue("not_saved", self.unsaved)
        # Also when the write failed: the database then knows more than the file, so the next start notices and keeps everything
        async_dispatcher_send(self.hass, DOMAIN)  # the revision goes to the database as well
        self._mark()

    async def _write(self, store: Store[dict[str, Any]], data: dict[str, Any]) -> None:
        """Home Assistant 2027.1 raises when a file can't be written, earlier versions only log it. What comes after a save has to happen
        either way: the notice, and the mark in the database that tells the next start."""
        try:
            await store.async_save(data)
        except HomeAssistantError as err:
            _LOGGER.error("%s couldn't be written: %s", store.path, err)

    @callback
    def _mark(self, again: bool = False) -> None:
        """The revision as an event too. The sensor can be renamed, disabled or filtered out of the recorder; an event of its own type
        reaches the database unless someone excludes that very type or pauses recording, and then the unrecorded notice says so."""
        if again or self.marker != self._fired:
            self._fired = self.marker
            self.hass.bus.async_fire(REVISION_EVENT, {"marker": self.marker})

    @callback
    def _again(self) -> None:
        """A recent row of the revision, so cleanups by age never take them all."""
        async_dispatcher_send(self.hass, REVISION_AGAIN)
        self._mark(True)


    async def _registry_changed(self, event) -> None:
        """A renamed entity keeps its rule and its history. Anything that should now be kept longer stops what is queued."""
        old, new = event.data.get("old_entity_id"), event.data.get("entity_id")
        self._registry_seen += 1
        self._ended_well = False
        if event.data["action"] == "update" and old and old != new:
            self._renamed = self._registry_seen
            self._withdraw()
            self._renamed_all({old: new})
            self.rev += 1
            if self.armed and self.started and not self.broken:
                self.ledger.lengthen(self._keeps(self.policy))  # the new name can be under a longer rule, a pattern for example
            await self._save()
        else:
            self._surroundings_changed(event)

    @callback
    def held(self) -> dict[str, Keep]:
        """What would now be kept shorter than promised, because something around it changed."""
        if not self.armed or self.broken:  # while broken the settings here aren't the person's, so there is nothing to compare with
            return {}
        # A name that was renamed away has nothing left to decide about: its history went along. The promise stays until the next count,
        # and if the recorder refused the rename, that count lists the name again
        return self._to_decide(self.ledger.held(self._keeps(self.policy)))

    @callback
    def _to_decide(self, held: dict[str, Keep]) -> dict[str, Keep]:
        """Without what there is nothing to decide about."""
        own, ents = self._own, er.async_get(self.hass).entities
        return {name: keep for name, keep in held.items()
                if name != own and (name in (EVENTS, STATS) or name in ents or name in self.usage or name in self.ledger.names or self.hass.states.get(name) is not None)}

    @callback
    def _held_about(self, names: list[str]) -> str:
        """What a question about held history is about: these settings, and for each name its times and which history it has now."""
        view = {h["id"]: h for h in self.held_view()}
        return _digest(self.rev, {n: [view[n]["promised"], view[n]["now"], sorted(self.ledger.names.get(n, ()))] if n in view else None for n in names})

    async def async_held_question(self, names: list[str]) -> dict[str, Any]:
        """How many rows would go, and the number of this question: only the last one can be answered, while it still holds. Another
        entity can have taken over a name with the same times."""
        await self.async_refresh(forget=False)  # what is under these names now; the last count can be from before a rename nobody saw
        about = self._held_about(names)
        rows = await self.async_held_cost(names)
        if about != self._held_about(names):
            raise PolicyError("This list has changed in the meantime. Look at it again.")
        self._held_asked = (uuid4().hex, about)
        return {"rows": rows, "answer": self._held_asked[0]}

    async def async_accept_held(self, shown: list[dict[str, Any]], answer: str | None = None, page: bool = False) -> None:
        """Only what the person saw, and only if it's still the same. The page (page=True) has to say which question it answers."""
        self._must_be_started()
        if self.broken:
            raise PolicyError("The settings can't be read, so there is nothing to accept yet.")
        await self._renames_done()
        if self.stopped:
            raise PolicyError("History Tiers was reloaded in the meantime, so nothing was changed. Load the page again.")  #
        current = {h["id"]: h for h in self.held_view()}
        if any(s.get("id") not in current or any(current[s["id"]][k] != s.get(k) for k in ("promised", "now")) for s in shown):
            raise PolicyError("This list has changed in the meantime. Look at it again.")
        if (page or answer is not None) and self._held_asked != (answer, self._held_about([s["id"] for s in shown])):
            raise PolicyError("This list has changed in the meantime. Look at it again.")
        self._held_asked = None
        self._withdraw()
        self.ledger.accept([s["id"] for s in shown], self._keeps(self.policy))
        self._person_decided()
        self.rev += 1
        await self.async_check_limit()

    @callback
    def _person_decided(self) -> None:
        """Nights before now aren't missed."""
        self.changed = dt_util.utcnow().isoformat()

    @callback
    def _schedule(self) -> None:
        if self.stopped:
            return  # a timer of a manager that was stopped would never be cancelled
        if self._unsub_nightly:
            self._unsub_nightly()
        hour, minute = map(int, self.policy["time"].split(":"))
        self._unsub_nightly = async_track_time_change(self.hass, self._nightly, hour=hour, minute=minute, second=0)

    async def _nightly(self, _now) -> None:
        if not self.started:
            return
        rev = self.rev  # the settings of when it was due, before any wait
        self._again()
        if self.unrecorded:
            await self._check_recorded()  # it may have arrived since the last look
        if self.waits():
            await self.async_refresh()
            return
        await self._tonight(_now, rev)

    @callback
    def _missed(self) -> bool:
        """The nightly run didn't happen, for example because Home Assistant restarts every night at that time. Only
        nights since the last save: saving never deletes by itself, and the question said when the first run is."""
        if self.waits() or self.clock_wait or self._trim_lock.locked():
            return False
        now, (hour, minute) = dt_util.now(), map(int, self.policy["time"].split(":"))
        due = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
        if due > now:
            due -= timedelta(days=1)
        return now - due > timedelta(minutes=30) and due > self._last_night

    @property
    def _last_night(self) -> datetime:
        """From when nights count: the last run, the last time a person saved, or the last time trimming had a good reason to wait. Not for
        the revision that is still on its way: that is so after most restarts, and then a restart every night would hide the missed runs."""
        return max(dt_util.parse_datetime(at) for at in (self.changed, self.waited, (self.last_run or {}).get("at")) if at)

    async def _tonight(self, _now=None, rev: int | None = None) -> None:
        try:
            await self.async_run(rev=self.rev if rev is None else rev)
        except PolicyError as err:
            _LOGGER.warning("Nothing was trimmed tonight: %s", err)


    async def async_check_limit(self) -> None:
        """Trimming is locked until the recorder's own limit is 100 years, so the recorder never deletes anything by itself, also when
        this integration isn't loaded. One rule for everybody, whatever the keep times are.

        If the limit is lowered once trimming was on, the recorder's own cleanup is paused. That is a bridge, not a solution: it can't
        work while Home Assistant runs without this integration. It ends when the limit is raised, or when a person hands the cleanup back.
        """
        if self.stopped:
            return
        instance, before, own, locked = get_instance(self.hass), self.hass.data.get(GUARD), self.own_limit, self.locked
        self.blocked = self.policy["enabled"] and not self.broken and locked
        if self.trimming and not self.armed:
            self.armed = True
            self.ledger.lengthen(self._keeps(self.policy))
            self.hass.config_entries.async_update_entry(self.entry, data={**self.entry.data, "armed": True})
        self._clock_paused = bool(self.clock_wait)
        jumped = self.armed and bool(self.clock_wait)  # with a wrong clock the recorder would delete too much as well
        if (self.armed and locked) or jumped:
            if not before or before.get("provisional"):
                self.hass.data[GUARD] = {"auto_purge": before["auto_purge"] if before else instance.auto_purge, "keep_days": own}
                _LOGGER.warning("The recorder's nightly cleanup is paused so nothing is lost: %s", f"it keeps {own} days instead of {FOREVER_DAYS}" if locked else "the clock jumped")
            instance.auto_purge, instance.keep_days = False, FOREVER_DAYS  # keep_days too, because recorder.purge uses it
        else:
            release_guard(self.hass)
        self._issue("limit_too_short", self.armed and locked and not self.broken, now=own, needed=FOREVER_DAYS,
                    risk=f": without it, the recorder deletes everything older than {own} days the next night" if self._recorder_cleans else "")
        self._issue("limit_first", not self.armed and locked and not self.broken, warning=True, now=own, needed=FOREVER_DAYS)
        self._issue("clock_jumped", jumped, until=(self.clock_wait or "")[:16].replace("T", " "))
        self._issue("untested_version", self.untested and self.policy["enabled"], version=HA_VERSION, why=UNTESTED[self.version_problem or "untested"].format(version=HA_VERSION))
        self._issue("settings_broken", self.broken, error=(self.broken or {}).get("error"))
        callers = self.purge_callers() if self.started and self.armed else []
        self._issue("purge_callers", callers, warning=True, names=", ".join(callers[:8]))
        held = self.held() if self.started else {}
        self._issue("held", held, warning=True, count=len(held), names=", ".join({EVENTS: "events", STATS: "5-minute averages"}.get(n, n) for n in sorted(held)[:5]))
        self._update_permit()
        await self._save()

    async def async_set_policy(self, raw: dict[str, Any], rev: int, preview: str | None = None, page: bool = False) -> None:
        """preview: the digest of the question the person said yes to. The page (page=True) has to send it; elsewhere the last preview counts."""
        stale = "The settings were changed somewhere else in the meantime. Load them again and repeat your change."
        self._must_be_started()
        policy = validate(raw)
        if not self.usage:
            await self.async_refresh()
        if self.stopped:
            raise PolicyError("History Tiers was reloaded in the meantime, so nothing was changed. Load the page again.")  #
        # From here to the end of the change there is no waiting, so nothing can come in between
        if rev != self.rev:
            raise PolicyError(stale)
        if policy["enabled"]:
            if self.locked:
                then = ("Until then its own cleanup stays paused, so it deletes nothing." if GUARD in self.hass.data  # what the overview calls guarding
                        else f"Until then the recorder deletes everything older than {self.own_limit} days by itself." if self._recorder_cleans
                        else "Until then nothing is trimmed.")
                raise PolicyError(f"{LIMIT_FIRST} {then}")
            self._previewed_check(policy, preview, "Look at the preview of these settings first.", page)
        self._withdraw()
        if policy["enabled"]:
            self.ledger = self._after_saving(policy)
        elif self.armed:
            self.ledger.lengthen(self._keeps(policy))  # nobody saw a preview of what gets shorter
        self.policy = self.ui_policy = policy
        self.broken = None
        self._person_decided()
        self.rev += 1
        self._note_ids()
        self._schedule()
        await self.async_check_limit()
        try:
            await self.async_check_space()  # never delete from a click on Save
        except Exception:  # noqa: BLE001 - the settings are saved, so the page mustn't hear that they aren't
            _LOGGER.exception("Saved, but the space couldn't be measured. That is tried again every hour")

    # --- entities -------------------------------------------------------------------------------

    @callback
    def entities(self, policy: dict[str, Any] | None = None) -> dict[str, Entity]:
        """Everything with a state, a registry entry or history. With a policy, the person's own moves between categories count."""
        ents, devs = er.async_get(self.hass), dr.async_get(self.hass)
        found: dict[str, Entity] = {}
        # Promised names too: their rows may not be counted yet, for example after a rename the recorder hasn't carried out yet
        for entity_id in {*self.usage, *self.hass.states.async_entity_ids(), *ents.entities, *(n for n in self.ledger.promises if n not in (EVENTS, STATS))}:
            entry = ents.async_get(entity_id)
            if entry is None:
                state = self.hass.states.get(entity_id)
                if state and state.state not in ("unavailable", "unknown"):
                    self.kinds[entity_id] = classify(entity_id, state.attributes.get("device_class"), None, state.attributes.get("unit_of_measurement"))
                found[entity_id] = Entity(entity_id, kind=self.kinds.get(entity_id) or classify(entity_id, None, None))  # offline isn't a new category
                continue
            device = devs.async_get(entry.device_id) if entry.device_id else None
            found[entity_id] = Entity(
                entity_id, entry.platform, entry.device_id, entry.area_id or (device.area_id if device else None),
                classify(entity_id, entry.device_class or entry.original_device_class, entry.entity_category, entry.unit_of_measurement),
            )
        siblings: dict[str, list[tuple[str, str]]] = defaultdict(list)
        for ent in found.values():
            if ent.device_id:
                siblings[ent.device_id].append((ent.entity_id, ent.kind))
        for ent in list(found.values()):
            if ent.kind == "other" and ent.device_id and (kind := from_device(siblings[ent.device_id])):
                found[ent.entity_id] = replace(ent, kind=kind)
        for entity_id, kind in (policy["moved"] if policy else {}).items():
            if entity_id in found:
                found[entity_id] = replace(found[entity_id], kind=kind)
        return found

    async def _check_recorded(self) -> None:
        """Does the revision reach the database? If not, a restored backup couldn't be noticed, so nothing may be trimmed."""
        entity_id = er.async_get(self.hass).async_get_entity_id("sensor", DOMAIN, f"{DOMAIN}_revision")
        entry = entity_id and er.async_get(self.hass).async_get(entity_id)
        marker, since = self._marked
        seen = await self._revision_in_database() or 0
        if self.unrecorded and seen < self.marker and await self._synced():
            seen = await self._revision_in_database() or 0  # it can still be on its way, right after a start for example
        if self.stopped:
            return
        instance = get_instance(self.hass)
        if seen >= self.marker:
            self.unrecorded = False
        elif marker == self.marker and seen < marker and self.hass.loop.time() - since > SETTLED + (instance.commit_interval or 0) and not instance.backlog:
            if not self.unrecorded:
                self._withdraw()  # what is queued was decided when the number was expected to arrive
            self.unrecorded, self.waited = True, dt_util.utcnow().isoformat()  # it really doesn't come, unlike just after a start
        if self.unrecorded:
            self._again()  # in case someone deleted the rows: the next check finds this one
        self._issue("unrecorded", self.unrecorded and self.armed, entity=entity_id or "sensor.history_tiers_settings_revision")

    async def _revision_in_database(self) -> int | None:
        entity_id = er.async_get(self.hass).async_get_entity_id("sensor", DOMAIN, f"{DOMAIN}_revision")
        instance = get_instance(self.hass)
        return await instance.async_add_executor_job(engine.read_last_number, instance, entity_id, REVISION_EVENT)

    async def _synced(self, wait: float | None = None) -> bool:
        """Wait until the recorder has carried out what it was asked so far, also what it is doing right now. False when that takes too long."""
        future = self.hass.loop.create_future()
        engine.synchronize(get_instance(self.hass), future)
        try:
            await asyncio.wait_for(future, SYNC_WAIT if wait is None else wait)
        except TimeoutError:
            return False
        return True

    @callback
    def _renames_settled(self) -> None:
        if self._renamed > self._settled:
            raise PolicyError("The recorder is still busy, for example with a rename, so a count could miss history. Try again in a few minutes.")

    async def _renames_done(self) -> None:
        """Before anything is counted for a person to decide on: a rename the recorder hasn't carried out yet would leave history under the
        old name, counted as staying."""
        if self._renamed > self._settled:
            seen = self._registry_seen
            if await self._synced():
                self._settled = seen
        self._renames_settled()

    async def async_load_names(self) -> None:
        wanted = {e.integration for e in self.entities().values() if e.integration} - self.names.keys()
        for domain, found in (await async_get_integrations(self.hass, wanted)).items():
            self.names[domain] = domain if isinstance(found, Exception) else found.name

    async def async_refresh(self, forget: bool = True) -> None:
        """Count rows. Slow on a large database, so only on request and once a night. forget=False for the question before a save: it
        only waits for the recorder when a rename may not be in the database yet, may not drop names, and takes the sizes of the last count:
        those are only for the "about so many GB", and take most of the time."""
        async with self._count_lock:
            instance, seen, mark = get_instance(self.hass), self._registry_seen, (id(self.ledger), self.ledger.gen)
            week = (dt_util.utcnow() - timedelta(days=7)).timestamp()
            if not forget:
                await self._renames_done()
            if synced := forget and await self._synced():  #
                self._settled = seen
            sizes = forget or not any(use["bytes"] for use in self.usage.values())
            if not forget:
                self._step(5, "Counting all rows" + (" and their sizes, the slow part" if sizes else ""))
            usage = await instance.async_add_executor_job(engine.read_usage, instance, week, sizes)
            # Sizes that couldn't be had: the last ones stand in, so the growth forecast goes on. Without any, every row is taken as an
            # average one of what history takes now, so the two-week warning still comes
            rows = sum(use["rows"] for use in usage.values())
            average = self.size.live / rows if self.size and self.size.measured and rows else 0
            for name, use in usage.items():
                if use.pop("unpriced", False):
                    was = self.usage.get(name)
                    use["bytes"] = round(use["rows"] * (was["bytes"] / was["rows"] if was and was.get("rows") and (was.get("bytes") or not sizes) else average))  # not asked for: a measured 0 stays 0
            if not forget:
                self._step(30, "Counting events and averages")
            shared = await instance.async_add_executor_job(engine.read_shared, instance, week)
            if not forget:
                self._renames_settled()  # one that came in while counting
            # Every trim comes after this, so whatever the database calls some history now, it has its promise
            stale = mark != (id(self.ledger), self.ledger.gen)  # learnt while counting: this count may add, not prune
            self._saw({name: use["id"] for name, use in usage.items() if "id" in use}, stale)
            self.usage, self.usage_at, self.shared = usage, dt_util.utcnow().isoformat(), shared
            # With work still queued, renames may not be in the database yet; a change while counting may not be in the count
            if forget and synced and not stale and self.started and not self.broken and not instance.backlog and seen == self._registry_seen:  #
                self.ledger.forget({*self.usage, *self.hass.states.async_entity_ids(), *er.async_get(self.hass).entities})
            if not self.stopped:
                async with self._writing:
                    await self._write(self.usage_store, {"usage": self.usage, "at": self.usage_at, "shared": self.shared})
        await self.async_check_limit()  # rows may have turned up that were promised more than the limit

    @callback
    def overview(self) -> dict[str, Any]:
        instance = get_instance(self.hass)
        ents, devs, areas = er.async_get(self.hass), dr.async_get(self.hass), ar.async_get(self.hass)
        rows, used = [], set()
        for entity_id, ent in sorted(self.entities().items()):
            entry, state = ents.async_get(entity_id), self.hass.states.get(entity_id)
            use = self.usage.get(entity_id, {})
            used.add(ent.device_id)
            rows.append({
                "id": entity_id,
                "name": (entry and (entry.name or entry.original_name)) or (state and state.name) or entity_id,
                "integration": ent.integration, "kind": ent.kind, "device": ent.device_id, "area": ent.area_id,
                "gone": entry is None and state is None,
                "rows": use.get("rows", 0), "day": round(daily := self._daily(use.get("week", 0), use.get("oldest"), self._counted()), 1),
                "bytes": use.get("bytes", 0), "day_bytes": round(self._per_row(entity_id) * daily), "oldest": use.get("oldest"),
            })
        return {
            "kinds": [[key, *text] for key, text in KINDS.items()], "integrations": self.names,
            "policy": self.policy, "usage_at": self.usage_at, "last_run": self.last_run,
            "version": {"ha": HA_VERSION, "problem": self.version_problem, "valid_until": max(TESTED_UNTIL, self._tested.get("valid_until", ""))},
            "recorder": {"keep_days": self.own_limit, "auto_purge": instance.auto_purge, "cleans": self._recorder_cleans, "engine": instance.dialect_name},
            "held": self.held_view(), "started": self.started, "blocked": self.blocked, "armed": self.armed, "guarding": GUARD in self.hass.data, "needed": FOREVER_DAYS, "rev": self.rev, "broken": self.broken and self.broken["error"], "clock_wait": self.clock_wait, "purgers": self.purge_callers(), "waits": bool(self.waits() or self.clock_wait), "notes": self.notes(), "entities": rows, "own": self._own,
            "space": self.space_view(),
            "shared": {k: {"bytes": round(rows * self._shared_row()), "day_bytes": round(self._daily(week, oldest, self._counted()) * self._shared_row()), "oldest": oldest} for k, (rows, oldest, week) in self.shared.items()},
            "devices": {d.id: {"name": d.name_by_user or d.name or d.id, "area": d.area_id} for d in all_devices(devs) if d.id in used},
            "areas": {a.id: a.name for a in areas.async_list_areas()},
        }

    @callback
    def resolve_all(self, raw: dict[str, Any]) -> dict[str, list[Any]]:
        """Per entity: its group, the days of that group, what kind of rule put it there, and the days it would really be kept, promises included."""
        policy = validate(raw)
        out, ledger, keeps = {}, self._after_saving(policy), self._keeps(policy)
        for entity_id, ent in self.entities(policy).items():
            group, days, rule = resolve(policy, ent)
            out[entity_id] = [group, days, rule["type"] if rule else None, ledger.effective(entity_id, keeps.get(entity_id, Keep(FOREVER))).dump()[0]]  # the revision sensor: never trimmed
        return out

    # --- disk space ---------------------------------------------------------------------------------

    @staticmethod
    def _daily(week: float, oldest: float | None, now: float) -> float:
        """Rows a day, from the rows of the last 7 days. History that is kept a day or two only has that much: by the days it covers, or a
        group kept for a day would look like it took a seventh of what it does."""
        return week / min(7.0, max(1.0, (now - (oldest or now)) / 86400))

    def _counted(self) -> float:
        """When the rows were counted: rows a day are as of then, or they would shrink by the hour."""
        at = self.usage_at and dt_util.parse_datetime(self.usage_at)
        return at.timestamp() if at else dt_util.utcnow().timestamp()

    def _per_row(self, entity_id: str) -> float:
        use = self.usage.get(entity_id)
        return use["bytes"] / use["rows"] if use and use["rows"] else 0

    def growth(self, policy: dict[str, Any], ledger: Ledger | None = None, ents: dict[str, Entity] | None = None) -> float:
        """Bytes a day the data really grows."""
        return sum(rate for rate, left in self._growing(policy, ledger, ents) if left > 0)

    def _growing(self, policy: dict[str, Any], ledger: Ledger | None = None, ents: dict[str, Entity] | None = None) -> list[tuple[float, float]]:
        """What is added: bytes a day, and for how many days more. At its keep time something loses as much as it gains."""
        now, out = dt_util.utcnow().timestamp(), []
        at = self._counted()
        goes = policy["enabled"] and not (policy is self.policy and (self.waits() or self.clock_wait))  # nothing is lost while trimming waits
        gates = self._gates(policy, self.ledger if ledger is None else ledger, ents) if goes else {}
        if not goes and self._recorder_cleans and GUARD not in self.hass.data and self.own_limit < FOREVER_DAYS:
            gates = dict.fromkeys([*self.usage, EVENTS, STATS], self.own_limit)  # the recorder's own nightly cleanup goes on: steady too
        for entity_id, use in self.usage.items():
            out.append((self._per_row(entity_id) * self._daily(use["week"], use["oldest"], at), gates.get(entity_id, math.inf) - 1 - (now - (use["oldest"] or now)) / 86400))
        # Events and averages grow too, also while every entity already loses as much as it gains; hourly averages are never deleted
        for what, name in (("events", EVENTS), ("stats", STATS), ("hourly", None)):
            _rows, oldest, week = self.shared.get(what) or (0, None, 0)
            out.append((self._shared_row() * self._daily(week, oldest, at), gates.get(name, math.inf) - 1 - (now - (oldest or now)) / 86400))
        return out

    def _shared_row(self) -> float:
        """Events and 5-minute averages leave room too. Not measured per row, so half of an average state row: a cut for space may come
        a day later than needed, but no history goes because their room wasn't counted."""
        rows = sum(u["rows"] for u in self.usage.values())
        return sum(u["bytes"] for u in self.usage.values()) / rows / 2 if rows else 0

    @callback
    def space_view(self) -> dict[str, Any]:
        notify = sorted(f"notify.{name}" for name in self.hass.services.async_services().get("notify", {}) if name not in ("send_message", "notify", "persistent_notification"))
        size = self.size
        return {
            **self.space_status, "notify": notify, "growth": round(self.growth(self.policy)) if self.usage else None, "counting": self.counting,
            "size": size and {"file": size.file, "reusable": size.reusable, "live": size.live, "disk_total": size.disk_total, "disk_free": size.disk_free, "measured": size.measured},
        }

    async def _hourly(self, _now) -> None:
        if self.started:
            try:
                await self.async_check_space()
            except Exception:  # noqa: BLE001 - a missed night is still caught up
                _LOGGER.exception("The hourly check went wrong. Tried again in an hour")
            if self._missed():
                _LOGGER.info("The nightly run didn't happen, so it is done now")
                await self._tonight()

    async def async_check_space(self) -> None:
        """Measure and warn. Nothing is deleted for space: the person decides what to keep shorter.

        The disk is read first, on Home Assistant's own threads, not the recorder's. Everything that asks the database is one task with
        DB_WAIT to finish; one that doesn't is left to finish by itself, no second one starts while it hangs, and the check goes on with the
        disk alone: so the warnings, the daily repeat and the notice that the database can't be measured all still come."""
        instance = get_instance(self.hass)
        if self._permit.open and not self._permit.failed and not self._permit.idle(7200):
            self.last_good = dt_util.utcnow().isoformat()  # under way: a first trim can take days, also across a restart
        if not self.trimming or self.untested or self.clock_wait:
            self.waited = dt_util.utcnow().isoformat()  # whatever the reason is, also off or broken in YAML, where nobody saves
        self.hass.async_create_background_task(self._fetch_tested(), "history_tiers checked versions")
        if self._purged_at and dt_util.utcnow() - self._purged_at > timedelta(days=7):
            self._purged_at = None
            self._issue("purged_by_other", False)
        try:
            disk = await asyncio.wait_for(self.hass.async_add_executor_job(engine.read_disk, instance, self.hass.config.config_dir), 30)
        except Exception as err:  # noqa: BLE001 - also a timeout: the database part reads it again
            _LOGGER.warning("The disk can't be measured: %s", err)
            disk = None
        # A new one unless one is under way: a recent one (two checks at once) is waited for, one that hangs is left alone, no second on top
        if self._db_part is None or self._db_part.done():
            self._db_part, self._db_part_at = self.hass.async_create_background_task(self._measure(instance), "history_tiers database part"), self.hass.loop.time()
        part = self._db_part
        if not part.done():
            await asyncio.wait({part}, timeout=max(0.0, DB_WAIT - (self.hass.loop.time() - self._db_part_at)))
        if part.done() and not part.cancelled() and part.exception() is None:
            size = part.result()
        else:
            _LOGGER.warning("The database didn't answer within %s seconds, so only the disk was measured", DB_WAIT)
            size = space.Size(0, 0, measured=False)
        if disk is not None:  # this check's own disk: a shared database part can be about another disk choice
            size = space.Size(size.file, size.reusable, *disk, measured=size.measured)
        if self.stopped:
            return  # stopped while measuring: the recorder's settings are no longer this one's to change
        if not size.measured and self.size:  # the last figures of the database stand in for the page, marked as such; the disk is new
            size = space.Size(self.size.file, self.size.reusable, size.disk_total, size.disk_free, measured=False)
        self.size = size
        if not self.usage and size.measured and not self._counting_first:
            # Counted in the background, and the check runs again after it: a count can take minutes, and the warnings can't wait for it
            #. Rows without sizes of their own are priced from the size measured here
            self._counting_first = True
            self.hass.async_create_background_task(self._first_count(), "history_tiers first count")
        # The settings of now, for the level and for the message alike: one saved while this measured is the one that counts
        self.space_status = space.status(size, self.policy["space"], self._growing(self.policy))
        self._issue("space_unknown", self.space_status["level"] == "unknown", warning=True)  # also before trimming was on: the warning is for everybody
        self._issue("space_unmeasured", not size.measured, warning=True)
        # The recorder's monthly repack writes a second copy too; it runs with its nightly cleanup
        monthly = instance.auto_purge and instance.auto_repack and size.seen and size.measured and not space.repack_room(size, instance.dialect_name)
        self._issue("repack_no_room", monthly, warning=True, free=f"{(size.disk_free or 0) / 1e9:.1f}", need=f"{space.repack_need(size, instance.dialect_name) / 1e9:.1f}")
        await self._alert()
        await self._save()
        async_dispatcher_send(self.hass, DOMAIN)

    async def _first_count(self) -> None:
        if self.stopped:  # reloaded before it began: the new one counts
            self._counting_first = False
            return
        try:
            await self.async_refresh()
        except Exception:  # noqa: BLE001 - tried again within the hour
            _LOGGER.exception("The rows couldn't be counted. Tried again in an hour")
        finally:
            self._counting_first = False
        if self.usage and not self.stopped:
            await self.async_check_space()

    async def _measure(self, instance) -> space.Size:
        """Everything of the hourly check that asks the database, ending in its size. Never raises: a size that couldn't be read says so."""
        try:
            if self.armed and self.started and not self.broken:
                self.ledger.lengthen(self._keeps(self.policy))  # what the page has been showing counts as promised, not only what a trim saw
                self._update_permit()
                await self._look()
            if self.started:
                try:
                    await self._check_recorded()
                except Exception:  # noqa: BLE001 - a database in trouble: the disk can still fill up, and that is told
                    _LOGGER.exception("The revision in the database can't be read. Tried again in an hour")
            return await instance.async_add_executor_job(engine.read_size, instance, self.hass.config.config_dir)
        except Exception:  # noqa: BLE001
            _LOGGER.exception("The database couldn't be measured")
            return space.Size(0, 0, measured=False)

    @callback
    def _alert_text(self, kind: str) -> str:
        """What is said, for the repair notice and the message alike."""
        size, conf, days = self.size, self.policy["space"], round(self.space_status.get("days") or 0)
        db = f"The history database takes {size.file / 1e9:.1f} GB." if size.measured else "The history database can't be measured right now."
        help_ = ("Free space on the disk first (other files, old backups) or add space. Keeping less history in History tiers makes room inside "
                 "the database for new history; the file itself only gets smaller with a repack (Developer tools, action recorder.purge with "
                 "keep days 36500 and repack on), which needs free space for a second copy of the database.")
        if kind == "space_soon":
            return f"The disk will be {conf['percent']} % full in about {days} days. {db} {help_}"
        if kind == "space_full":
            return f"The disk is {100 * (size.disk_total - size.disk_free) / size.disk_total:.0f} % full: the warning you set is reached ({conf['percent']} %). {db} {help_}"
        return f"The disk is almost full: {(size.disk_free or 0) / 1e9:.1f} GB left. {db} {help_}"

    async def _alert(self) -> None:
        """One repair notice and one message per step up, not one an hour."""
        kind = {"soon": "space_soon", "full": "space_full", "disk": "space_disk"}.get(self.space_status["level"])
        for other in ("space_soon", "space_full", "space_disk"):
            if other != kind:
                ir.async_delete_issue(self.hass, DOMAIN, other)
        if kind:
            ir.async_create_issue(
                self.hass, DOMAIN, kind, is_fixable=False, translation_key=kind, translation_placeholders={"text": self._alert_text(kind)},
                severity=ir.IssueSeverity.WARNING if kind in ("space_soon", "space_full") else ir.IssueSeverity.ERROR,
            )
        # Told is what was really sent, and to whom: a service that isn't there yet, or is chosen later, still gets it.
        # Only when it gets worse: a home that lives at its line goes up and down all the time
        to, (told, _, told_to) = self.policy["space"]["alert_to"], self._alerted.partition(" ")
        rank, now = {k: n for n, k in enumerate(("ok", "space_soon", "space_full", "space_disk"))}, dt_util.utcnow()
        if told not in rank:
            told = "ok"  # from a version that had other kinds
        if rank[kind or "ok"] >= rank[told]:
            self._calm = None
        elif self._calm is None:
            self._calm = now.isoformat()
        elif now - dt_util.parse_datetime(self._calm) >= timedelta(days=1):
            told, self._calm = kind or "ok", None  # a day of less, so the next step up is news again
            self._alerted = f"{told} {told_to}" if kind else "ok"
            self._told = (self._alerted, self._sent_at)
        if not kind or not to:
            return
        again = kind == "space_disk" and told == kind and to == told_to and (not self._sent_at or now - dt_util.parse_datetime(self._sent_at) >= REPEAT)
        if to != told_to or rank[kind] > rank[told] or again:  # the urgent one again each day while it lasts
            name = to.removeprefix("notify.")
            if not self.hass.services.has_service("notify", name):
                return
            was, self._alerted = self._alerted, f"{kind} {to}"  # before the wait, so a check at the same time doesn't send it twice
            sent_was, self._sent_at = self._sent_at, now.isoformat()  # the same for the daily repeat
            try:
                async with asyncio.timeout(30):  # waiting for it, or a failure would only be in the log
                    await self.hass.services.async_call("notify", name, {"title": "Home Assistant history", "message": self._alert_text(kind)}, blocking=True)
                self._told = (f"{kind} {to}", now.isoformat())
            except Exception as err:  # noqa: BLE001 - whatever is wrong with that service, the rest of the check has to go on
                _LOGGER.warning("The message to %s couldn't be sent, so it is tried again in an hour: %s", to, err)
                if self._alerted == f"{kind} {to}":
                    self._alerted, self._sent_at = was, sent_was

    # --- trimming -------------------------------------------------------------------------------


    async def async_preview(self, raw: dict[str, Any], saved: bool = False) -> dict[str, Any]:
        """What a run would delete with these settings. Reads only. One count at a time for the page: on a large database it can take
        minutes, and someone who presses twice must not make it slower."""
        if saved:
            return await self._count(validate(raw), True)
        async with self._preview_lock:
            policy, self.progress = validate(raw), {"percent": 0, "text": "Waiting for another count" if self.counting else "Getting ready"}
            try:
                return await self._count(policy, False)
            finally:
                self.progress = None

    @callback
    def _step(self, percent: float, text: str) -> None:
        """The parts are weighed by what they took on 22 million rows."""
        if self.progress:
            self.progress = {"percent": round(percent), "text": text}

    async def _count(self, policy: dict[str, Any], saved: bool) -> dict[str, Any]:
        if not saved or not self.usage:
            await self.async_refresh(forget=saved)  # the question counts what is there now, also what turned up since the last count
        rev, instance = self.rev, get_instance(self.hass)
        ledger = self.ledger.copy() if saved else self._after_saving(policy)
        ents = self.entities(policy)  # one picture of what is where, for everything below: it takes a while, and things move
        asked, question = uuid4().hex, self._question(policy, ledger, ents)  # this one question, and what it is about: a move before saving can change that
        if saved:
            ledger.lengthen(self._keeps(policy, ents))
        now = dt_util.utcnow()
        gates = self._gates(policy, ledger, ents)
        counts, days_of, done, rows = {}, {}, 0, sum(use["rows"] for use in self.usage.values()) or 1

        async def tally(wanted: dict[str, int]) -> None:
            nonlocal done
            by_days, counted = defaultdict(list), set()
            for name, days in wanted.items():
                by_days[days].append(name)
            for days, ids in by_days.items():
                days_of.update(dict.fromkeys(ids, days))
                for start in range(0, len(ids), 100):  # in parts, so a person sees it move
                    if not saved:
                        self._step(40 + 35 * min(done / rows, 1), f"Counting what would go: {len(counted):,} of {len(wanted):,} entities")
                    part = ids[start:start + 100]
                    counts.update(await instance.async_add_executor_job(engine.count_older, instance, part, (now - timedelta(days=days)).timestamp()))
                    counted.update(part)
                    done += sum(self.usage.get(name, {}).get("rows", 0) for name in part)

        await tally({name: days for name, days in gates.items() if name in self.usage})
        gone = sum(count * self._per_row(entity_id) for entity_id, count in counts.items())
        if not saved:
            self._step(75, "Counting old events and averages")
        events, stats = await instance.async_add_executor_job(
            engine.count_shared, instance, (now - timedelta(days=gates[EVENTS])).timestamp(), (now - timedelta(days=gates[STATS])).timestamp(),
        )
        shared = (events + stats) * self._shared_row()
        groups = defaultdict(int)
        for entity_id, count in counts.items():
            groups[resolve(policy, ents[entity_id])[0] or ""] += count
        worst = sorted(([name, count] for name, count in counts.items()), key=lambda x: -x[1])
        changes = self._changes(policy, ledger, ents)
        lost = dict(worst) | {EVENTS: events, STATS: stats}
        for change in changes:
            change["delete"] = sum(lost.get(name, 0) for name in change.pop("names"))
        if not saved and rev == self.rev:  # a preview counts for the settings as they were while it counted, and only the last one
            key = self._print(policy)
            self._previewed = {k: v for k, v in self._previewed.items() if k[0] == rev} | {(rev, key): (asked, question)}
        return {"groups": dict(groups), "total": sum(groups.values()), "events": events, "stats": stats, "top": worst[:10],
                "each": [[name, count, days_of[name]] for name, count in worst if count], "changes": changes, "at": now.isoformat(),
                "next": self._next_run(policy["time"]), "stops": self._stops(policy), **({"about": question} if saved else {"digest": asked}),
                "bytes": round(gone), "shared_bytes": round(shared),
                "held": len(self._to_decide(ledger.held(self._keeps(policy)))), "rows": sum(u["rows"] for u in self.usage.values())}


    @callback
    def _changes(self, policy: dict[str, Any], ledger: Ledger, ents: dict[str, Entity]) -> list[dict[str, Any]]:
        """Per category: how long it is kept now and how long after saving, promises included. For the question before a save."""
        was, now = self._keeps(self.policy), self._keeps(policy, ents)
        own = self._own
        auto = self.hass.data.get(GUARD, {}).get("auto_purge", get_instance(self.hass).auto_purge)
        plain = Keep.of(self.own_limit if auto else None)  # what the recorder does by itself
        found: dict[tuple[Any, ...], dict[str, Any]] = {}
        for name, keep in now.items():
            if name == own:
                continue
            if not self.armed:
                before = plain
            elif self.broken:
                before = self.ledger.promises.get(name)  # what the settings were is unknown
            else:
                before = self.ledger.effective(name, was.get(name, keep))
            after = ledger.effective(name, keep)
            key = (name if name in (EVENTS, STATS) else ents[name].kind, before, after)
            row = found.setdefault(key, {"kind": key[0], "before": before and before.dump(), "after": after.dump(), "names": []})
            row["names"].append(name)
        return [{**row, "entities": len(row["names"])} for row in found.values()]

    @callback
    def _next_run(self, time: str) -> str:
        hour, minute = (int(x) for x in time.split(":"))
        return dt_util.find_next_time_expression_time(dt_util.now(), [0], [minute], [hour]).isoformat()

    async def async_run(self, rev: int | None = None) -> dict[str, Any]:
        """Trim now with the saved settings. rev: of a nightly run, the settings of when it was due; if they changed while it waited for the
        lock, it is theirs to say when."""
        due = rev
        def check() -> None:
            if why := self.waits():
                raise PolicyError(why)
            self._must_be_started()
            if not self._clock_ok():
                raise PolicyError("The clock of this computer moved by days, or Home Assistant was off that long. Trimming waits a day to be safe.")

        await self._tick()  # a clock that just jumped has to stop the recorder's own cleanup as well
        if self.unrecorded:
            await self._check_recorded()  # it may have arrived since the last look
        check()
        await self._check_recorded()
        async with self._trim_lock:
            check()
            if due is not None and due != self.rev:
                raise PolicyError("The settings changed while this waited. The next run is at the time they say.")
            rev, permit = self.rev, self._permit
            await self.async_refresh()
            preview = await self.async_preview(self.policy, saved=True)
            check()
            if rev != self.rev or not permit.valid:
                raise PolicyError("Something changed while counting, so nothing was deleted. Try again.")
            now = dt_util.utcnow()
            # This run has everything again that an earlier one has left to do, so that one ends here. Added to it, work that the recorder lost
            # once would keep it open for ever
            self._permit.valid = False
            self._permit = engine.Permit(self._trim_done)
            self._queue(now)
            self._note_ids()
            self.last_run = {"at": now.isoformat(), "states": preview["total"], "events": preview["events"], "stats": preview["stats"]}
            await self._save()
            _LOGGER.info("Queued trimming: %s", self.last_run)
            return self.last_run

    @callback
    def waits(self) -> str | None:
        """Why nothing is trimmed now, for people. None when it goes on. (A clock that jumped is looked at where time matters.)"""
        if self.stopped or not self.policy["enabled"]:
            return "Trimming is turned off. Turn it on in History tiers first."
        if self.broken:
            return "The saved settings can't be trusted, so nothing is trimmed. Check them on the History tiers page first."
        if self.blocked:
            return LIMIT_FIRST
        return next(iter(self._stops()), None)

    @callback
    def _stops(self, policy: dict[str, Any] | None = None) -> list[str]:
        """policy: settings that aren't saved yet, for the question before a save."""
        out = []
        if self.version_problem and not (policy or self.policy).get("trim_untested"):
            out.append(UNTESTED[self.version_problem].format(version=HA_VERSION))
        if self.unrecorded:
            out.append("The settings revision doesn't reach the database. Without it a restored backup can't be noticed, so nothing is trimmed. Check that recording isn't paused and that the recorder's exclude doesn't leave out both the revision sensor and the event history_tiers_revision. Until this is gone, don't restore a backup: an older one would look current.")
        return out

    @callback
    def notes(self) -> list[str]:
        """What the page has to say that has no place of its own."""
        lost = ["The settings couldn't be written to disk, for example because it is full. They are in use now, but a restart loses them. It's tried again every hour."]
        out = [*(lost if self.unsaved else []), *(self._stops() if self.policy["enabled"] else [])]
        if self.started and not self.waits() and not self.clock_wait and (days := (dt_util.utcnow() - max(dt_util.parse_datetime(at) for at in (self.changed, self.waited, self.last_good) if at)).days) >= 3:
            why = "The runs start but don't finish." if (dt_util.utcnow() - self._last_night).days < 3 else f"Does it restart every night around {self.policy['time']}?"
            out.append(f"Nothing was trimmed for {days} days, although trimming is on. The log of Home Assistant says why. {why}")
        to = self.policy["space"]["alert_to"]
        if self.started and to and not self.hass.services.has_service("notify", to.removeprefix("notify.")):
            out.append(f"Warnings about disk space go to {to}, but that doesn't exist (any more). Choose another one.")
        return out

    @property
    def _recorder_cleans(self) -> bool:
        """The recorder's own nightly cleanup is on, as configured (also while it is paused here)."""
        return self.hass.data.get(GUARD, {}).get("auto_purge", get_instance(self.hass).auto_purge)

    @callback
    def _withdraw(self) -> None:
        """Deletions that are still queued were decided under other circumstances, so they must not happen."""
        self._permit.valid = False
        if not self.stopped:
            self._permit = engine.Permit(self._trim_done)

    @callback
    def _note_ids(self) -> None:
        self.ids = {**self.ids, **{entity_id: entry.id for entity_id, entry in er.async_get(self.hass).entities.items()}}

    @callback
    def _catch_up_renames(self) -> None:
        now = {entry.id: entity_id for entity_id, entry in er.async_get(self.hass).entities.items()}
        if renames := {old: now[uid] for old, uid in self.ids.items() if uid in now and now[uid] != old}:
            self._renamed_all(renames)
            self.rev += 1


    @staticmethod
    def _print(policy: dict[str, Any]) -> str:
        return json.dumps({**policy, "enabled": True}, sort_keys=True)

    async def async_test_alert(self, to: str) -> None:
        """A test message to the service a person picked, so they know warnings get through. Settings aren't changed."""
        name = to.removeprefix("notify.")
        if not to.startswith("notify.") or name in ("send_message", "notify", "persistent_notification") or not self.hass.services.has_service("notify", name):
            raise PolicyError(f"There is no notify service {to}.")
        try:
            async with asyncio.timeout(30):
                await self.hass.services.async_call("notify", name, {"title": "Home Assistant history", "message": "A test from History tiers: warnings about disk space come here."}, blocking=True)
        except Exception as err:  # noqa: BLE001 - said to the person who pressed it
            raise PolicyError(f"The test couldn't be sent: {err}") from err

    def _renamed_all(self, renames: dict[str, str]) -> None:
        """Rules, moves and promises follow the entities. All at once, because names can be swapped or passed on.

        The promise also stays with the old name: if the recorder couldn't merge two histories, rows are still there under it.
        Names without any rows are dropped after the next count.
        """
        self.ledger.rename(renames)
        usage, ids = dict(self.usage), dict(self.ids)
        for old, new in renames.items():
            if old in usage and (new not in usage or new in renames):  # a name that was itself renamed away: a swap or chain
                self.usage[new] = usage[old]
                if old not in renames.values():
                    self.usage.pop(old, None)
            if old in ids:
                self.ids[new] = ids[old]
                if old not in renames.values():
                    self.ids.pop(old, None)
        for policy in filter(None, (self.ui_policy, self.policy)):
            if policy.get("_done"):
                continue
            policy["_done"] = True  # both names can point at the same settings
            best: dict[str, tuple[tuple[float, bool], str]] = {}
            for group in policy["groups"]:
                keep = []
                for member in group["members"]:
                    value = member["value"]
                    if member["type"] != "entity" or (value not in renames and value not in renames.values()):
                        keep.append(member)
                        continue
                    name = renames.get(value, value)  # a rule on a name that passed to another entity moves away with the first one
                    rank = (length(group["days"]), value in renames)  # longest wins; on a tie the rule that came with the entity
                    if name not in best or rank > best[name][0]:
                        best[name] = (rank, group["id"])
                group["members"] = keep
            for name, (_days, gid) in best.items():
                next(g for g in policy["groups"] if g["id"] == gid)["members"].append({"type": "entity", "value": name})
            policy["moved"] = {renames.get(e, e): k for e, k in policy["moved"].items()}
        for policy in filter(None, (self.ui_policy, self.policy)):
            policy.pop("_done", None)

    @callback
    def _measures_changed(self, data) -> bool:
        """Only entities without a registry entry get their category from their state, so only their state matters here.

        Coming online counts too: while offline the category is the last one seen online, or a guess from the name if there was none.
        """
        old, new = data.get("old_state"), data.get("new_state")
        if new is None:
            return False
        online = old is None or (old.state in ("unavailable", "unknown") and new.state not in ("unavailable", "unknown"))
        if not online and all(old.attributes.get(k) == new.attributes.get(k) for k in ("device_class", "unit_of_measurement")):
            return False
        return er.async_get(self.hass).async_get(data["entity_id"]) is None

    @callback
    def _surroundings_changed(self, _event) -> None:
        if self.stopped:
            return
        if self._permit.open and not self._update_soon:  # registries change in bursts; one look at the end of the burst is enough
            self._update_soon = True

            def update() -> None:
                self._update_soon = False
                self._update_permit()

            self.hass.loop.call_soon(update)
        if not self._note_soon and self.started:
            self._note_soon = async_call_later(self.hass, 5, self._note)

    async def _stopping(self, _event) -> None:
        await self._note(last=True)

    async def _note(self, _now=None, last: bool = False) -> None:
        """Write down what applies now. What the page shows counts as promised, also when no trim has seen it yet."""
        if self._note_soon:
            self._note_soon()
            self._note_soon = None
        if self.armed and self.started and not self.broken and not self.stopped:
            self.ledger.lengthen(self._keeps(self.policy))
            self._note_ids()  # with the promises, or a rename while this isn't running can't be followed
            self._update_permit()
            await self._look(last)
            if last or self.unsaved or self._by_itself() != self._written:  # an entity that drops out every minute mustn't rewrite it every minute
                await self._save()

    @callback
    def _by_itself(self) -> str:
        """What can change without anybody saving."""
        return _digest(self.ledger.dump(), self.ledger.dump_history(), self.ledger.dump_names(), self.ids, self.kinds)

    async def _look(self, last: bool = False) -> None:
        """Which history the promises are about, also of entities that came after the last count. last: this
        stops now, so the newest has to be in the database first, but nobody waits minutes for that."""
        try:
            seen, mark = self._registry_seen, (id(self.ledger), self.ledger.gen)
            if synced := last and await self._synced(10):
                self._settled = seen
            instance = get_instance(self.hass)
            names = await asyncio.wait_for(instance.async_add_executor_job(engine.read_names, instance), 10 if last else None)  # a stop can't wait for a database that hangs
        except Exception as err:  # noqa: BLE001 - the promises per name are there, and the next look is within the hour
            _LOGGER.warning("The names in the database can't be read: %s", err)
            return
        if not self.stopped:
            # A look that began before something newer was learnt is dropped: even adding would bring back an old name's longer promise
            # for history a person just decided about. The next look is within the hour
            if mark == (id(self.ledger), self.ledger.gen) and seen == self._registry_seen:
                self._saw(names)
            self._ended_well = last and self._renamed <= self._settled and seen == self._registry_seen and synced

    @callback
    def _saw(self, found: dict[str, int], stale: bool = False) -> None:
        """Which history is under which name now. stale: of a count that began before something newer was learnt."""
        exact, ents = self._renamed <= self._settled and not stale, er.async_get(self.hass).entities
        if self.unsettled and exact and self.armed and not self.broken:  #
            gone = lambda n: (n not in ents and self.hass.states.get(n) is None) or (n in ents and n in self._stored_ids and ents[n].id != self._stored_ids[n])
            self.ledger.adopt(found, [n for n in self.ledger.promises if n not in (EVENTS, STATS) and n not in found and not self.ledger.names.get(n) and gone(n)])
            self.unsettled = False
        self.ledger.seen(found, exact)



    @property
    def locked(self) -> bool:
        """The recorder still deletes by itself after some days, so it would go past the keep times whenever this integration isn't there."""
        return self.own_limit < FOREVER_DAYS

    @property
    def promised_days(self) -> int:
        """How far back the settings and all promises reach."""
        return FOREVER_DAYS if self.broken else max(longest_needed(self.policy), self.ledger.needed() if self.armed else 0)

    @property
    def marker(self) -> int:
        """What the revision sensor records: it moves with every change of settings and of promises."""
        return self.rev + self.gen

    @property
    def version_problem(self) -> str | None:
        """None when this Home Assistant is on a list of checked versions that is still good: the one this release came with, or the
        project's, renewed while its checks pass. "untested" or "expired" otherwise: a dead man's switch."""
        month, today = ".".join(HA_VERSION.split(".")[:2]), dt_util.now().date().isoformat()
        lists = [(TESTED, TESTED_UNTIL), (self._tested.get("versions", ()), self._tested.get("valid_until", ""))]
        if any(month in versions and until >= today for versions, until in lists):
            return None
        return "expired" if any(month in versions for versions, _until in lists) else "untested"

    @property
    def untested(self) -> bool:
        """Nothing is deleted on a version that isn't checked, unless a person turned that off in Advanced."""
        return self.version_problem is not None and not self.policy.get("trim_untested")

    async def _fetch_tested(self) -> None:
        """The project's list of checked versions, once a day, or every hour while this version isn't on it. Nothing is sent but the request. Can't be had: the last one counts until its day."""
        if self.version_problem is None and (at := self._tested.get("fetched")) and dt_util.utcnow() - dt_util.parse_datetime(at) < timedelta(hours=20):
            return  # while this version isn't on a list, every hour: right after a Home Assistant update it may be listed already
        try:
            async with asyncio.timeout(20):
                response = await async_get_clientsession(self.hass).get(TESTED_URL, headers={"User-Agent": "History Tiers"})  # not the usual one, that names the versions here
                response.raise_for_status()
                got = _tested_list(await response.json(content_type=None))
        except Exception as err:  # noqa: BLE001 - offline, moved, or not published yet
            _LOGGER.debug("The list of checked Home Assistant versions can't be fetched: %s", err)
            return
        if got and not self.stopped:
            self._tested = {**got, "line": RELEASE_LINE, "fetched": dt_util.utcnow().isoformat()}
            await self.async_check_limit()

    @property
    def counting(self) -> bool:
        return self._count_lock.locked()

    @property
    def own_limit(self) -> int:
        """What configuration.yaml says, also while the pause has raised it."""
        return self.hass.data.get(GUARD, {}).get("keep_days", get_instance(self.hass).keep_days)

    @callback
    def held_view(self) -> list[dict[str, Any]]:
        now, out = self._keeps(self.policy), []
        for name, promised in sorted(self.held().items()):
            out.append({"id": name, "promised": promised.dump(), "now": now[name].dump(), "rows": self.usage.get(name, {}).get("rows", 0)})
        return out

    def _must_be_started(self) -> None:
        if not self.started:
            raise PolicyError("Home Assistant is still starting. Try again in a moment.")

    @property
    def trimming(self) -> bool:
        return self.policy["enabled"] and not self.broken and not self.blocked

    @callback
    def _issue(self, key: str, active: Any, warning: bool = False, **values: Any) -> None:
        if active:
            ir.async_create_issue(
                self.hass, DOMAIN, key, is_fixable=False, severity=ir.IssueSeverity.WARNING if warning else ir.IssueSeverity.ERROR,
                translation_key=key, translation_placeholders={k: str(v) for k, v in values.items()},
            )
        else:
            ir.async_delete_issue(self.hass, DOMAIN, key)

    @callback
    def _keeps(self, policy: dict[str, Any], ents: dict[str, Entity] | None = None) -> dict[str, Keep]:
        """What these settings alone would give every entity, plus events and 5-minute averages."""
        out, own = {EVENTS: Keep.of(policy["events_days"]), STATS: Keep.of(policy["stats_days"])}, self._own
        for entity_id, ent in (self.entities(policy) if ents is None else ents).items():
            if entity_id == own:
                continue  # never trimmed, so never decided about either: a save can't shorten what its name holds
            _group, days, _rule = resolve(policy, ent)
            out[entity_id] = Keep.of(days)
        return out

    @callback
    def _own_rules(self, policy: dict[str, Any]) -> dict[str, Any]:
        """Entities that have a rule of their own, and what it says."""
        return {m["value"]: g["days"] for g in policy["groups"] for m in g["members"] if m["type"] == "entity"}

    @callback
    def _after_saving(self, policy: dict[str, Any]) -> Ledger:
        """The promises as they would be if a person saved this now. The preview shows exactly what this allows."""
        ledger = self.ledger.copy()
        if not self.armed:
            ledger = Ledger(names=self.ledger.names)  # nothing was promised before trimming was turned on
            ledger.lengthen(self._keeps(policy))
            return ledger
        if self.broken:
            ledger.lengthen(self._keeps(policy))  # what the old settings were is unknown
            return ledger
        was, now = self._own_rules(self.policy), self._own_rules(policy)
        ledger.save(self._keeps(self.policy), self._keeps(policy), [e for e, rule in now.items() if was.get(e) != rule])
        return ledger

    @callback
    def _gates(self, policy: dict[str, Any], ledger: Ledger, ents: dict[str, Entity] | None = None) -> dict[str, int]:
        """For everything that may lose something: the days that stay. Every deletion is worked out here and nowhere else."""
        ents, out = self.entities(policy) if ents is None else ents, {}
        own = self._own
        for name, keep in self._keeps(policy, ents).items():
            if name == own:
                continue  # how a restored backup is noticed: never trimmed here
            if (days := ledger.gate(name, keep)) is not None:
                out[name] = days
        return out

    @property
    def _own(self) -> str | None:
        """The revision sensor: how a restored backup is noticed, so it is never trimmed, planned for, or asked about."""
        return er.async_get(self.hass).async_get_entity_id("sensor", DOMAIN, f"{DOMAIN}_revision")

    @callback
    def _question(self, policy: dict[str, Any], ledger: Ledger, ents: dict[str, Entity] | None = None) -> str:
        """What a question is about besides the settings: every promise, and the group everything is in, because groups with the same
        times can still go in another order when space runs out.

        Only what has counted history: entities without any that come and go all the time would make every answer come too late, and there
        is nothing of them to lose."""
        counted = {*self.usage, EVENTS, STATS}
        groups = {name: resolve(policy, ent)[0] for name, ent in (self.entities(policy) if ents is None else ents).items() if name in counted}
        return _digest({name: keep for name, keep in ledger.dump().items() if name in counted}, groups)

    def _previewed_check(self, policy: dict[str, Any], preview: str | None, first: str, page: bool) -> None:
        """Only the question that was on screen counts: the last preview of these settings, by its own number, and what it was about still
        holds now. One the person backed out of, or one from another page or before a restart, doesn't, also when it looks the same."""
        seen = self._previewed.get((self.rev, self._print(policy)))
        if not seen or (page and not preview):
            raise PolicyError(first)
        if self._question(policy, self._after_saving(policy)) != seen[1] or (preview is not None and preview != seen[0]):
            raise PolicyError("Something changed since the preview: an entity moved, or was added or renamed. Look at the preview again.")

    @callback
    def _queue(self, now) -> None:
        """The only place where deletions are handed over. No waiting in here: what is queued is what the gate says this very moment."""
        if self.waits() or not self._clock_ok():
            return
        permit = self._permit
        self.ledger.lengthen(self._keeps(self.policy))
        permit.days = gates = self._gates(self.policy, self.ledger)
        by_days = defaultdict(list)
        for name, days in gates.items():
            if name in (EVENTS, STATS) or (name in self.usage and (self.usage[name]["oldest"] or 0) < (now - timedelta(days=days)).timestamp()):
                by_days[days].append(name)
        engine.queue_trim(get_instance(self.hass), by_days, now, permit, {name: use["id"] for name, use in self.usage.items() if "id" in use})

    @callback
    def _clock_ok(self) -> bool:
        """A clock that jumped ahead makes everything look old. After a jump of days, wait a day, so there's time to notice."""
        now = dt_util.utcnow()
        if self._clock and abs((now - dt_util.parse_datetime(self._clock)).total_seconds()) > 2 * 86400:
            self.clock_wait = (now + timedelta(days=1)).isoformat()
            _LOGGER.warning("The clock moved by more than two days since the last check, so trimming waits a day")
            self._withdraw()  # queued deletions were decided with the wrong time, wherever the jump is noticed
        self._clock = now.isoformat()
        if self.clock_wait and now >= dt_util.parse_datetime(self.clock_wait):
            self.clock_wait = None
        return not self.clock_wait

    def _trim_done(self, permit: engine.Permit) -> None:
        """Called in the recorder's thread when everything that was queued is finished."""
        def done() -> None:
            if permit.open:
                return
            failed, permit.failed = permit.failed, False
            if permit is self._permit and not failed:
                self.last_good = dt_util.utcnow().isoformat()

        self.hass.loop.call_soon_threadsafe(done)

    @callback
    def _update_permit(self) -> None:
        """Tell deletions that are still queued what the gate says now."""
        if self._permit.open:
            self._permit.days = self._gates(self.policy, self.ledger)

    async def async_held_cost(self, shown: list[str]) -> int:
        """How many rows would go if these were accepted."""
        await self._renames_done()
        now, by_days = self._keeps(self.policy), defaultdict(list)
        for name in shown:
            if name in now and name not in (EVENTS, STATS) and (days := now[name].days) < FOREVER:  # counted or not: a run counts first, then deletes
                by_days[int(days)].append(name)
        instance, at, total = get_instance(self.hass), dt_util.utcnow(), 0
        if shared := [n for n in (EVENTS, STATS) if n in shown and n in now]:  # not states: counted where they are
            cut = {n: (at - timedelta(days=now[n].days)).timestamp() if n in shared else 0 for n in (EVENTS, STATS)}
            total += sum(await instance.async_add_executor_job(engine.count_shared, instance, cut[EVENTS], cut[STATS]))
        for days, names in by_days.items():
            total += sum((await instance.async_add_executor_job(engine.count_older, instance, names, (at - timedelta(days=days)).timestamp())).values())
        self._renames_settled()
        return total

    @callback
    def purge_callers(self) -> list[str]:
        """Automations and scripts that tell the recorder to delete. They go past everything that is promised here."""
        found = []
        for domain in ("automation", "script"):
            for entity in getattr(self.hass.data.get(domain), "entities", ()):
                if "recorder.purge" in str(getattr(entity, "raw_config", "")):
                    found.append(entity.name or entity.entity_id)
        return sorted(str(name) for name in found)

    @callback
    def _service_called(self, event) -> None:
        """Someone else told the recorder to delete by its own number of days. Too late to stop, but not to say."""
        data = event.data.get("service_data") or {}
        if not self.armed or event.data.get("domain") != "recorder" or event.data.get("service") not in ("purge", "purge_entities"):
            return
        if event.data["service"] == "purge_entities" or ("keep_days" in data and int(data["keep_days"]) < self.promised_days):
            self._purged_at = dt_util.utcnow()  # the notice goes away after a week
            self._issue("purged_by_other", True, service=event.data["service"], days=data.get("keep_days", 0), when=dt_util.now().strftime("%Y-%m-%d %H:%M"))

    async def _tick(self, _now=None) -> None:
        """Every few minutes, so a clock that jumps just before the recorder's nightly cleanup is noticed in time."""
        self._clock_ok()
        if self.untested and self._permit.open:  # the list ran out or was withdrawn: also what is still queued stops
            self._withdraw()
            await self.async_check_limit()
        if bool(self.clock_wait) != self._clock_paused:
            if self.clock_wait:
                self._withdraw()  # decided with the wrong time
            await self.async_check_limit()


UNTESTED = {
    "untested": "History Tiers hasn't been checked with Home Assistant {version} yet, so it deletes nothing on it. This clears by itself once "
                "the project's list of checked versions names it, or with an update of History Tiers. History keeps growing until then, and "
                "the disk warnings go on. Advanced has a switch to trim anyway.",
    "expired": "The list of Home Assistant versions History Tiers was checked on has run out: the project renews it while its checks "
               "pass, or this Home Assistant can't fetch it from GitHub. An update of History Tiers renews it too. Nothing is deleted until then; "
               "history keeps growing, and the disk warnings go on. Advanced has a switch to trim anyway.",
}


def _tested_list(raw: Any) -> dict[str, Any] | None:
    """{"versions": ["2026.12", ...], "valid_until": "2027-01-31"} as the project publishes it, or None."""
    if not isinstance(raw, dict) or not isinstance(raw.get("versions"), list) or not all(isinstance(v, str) for v in raw["versions"]):
        return None
    until = raw.get("valid_until")
    if not isinstance(until, str) or len(until) != 10 or dt_util.parse_date(until) is None:
        return None
    return {"versions": list(raw["versions"]), "valid_until": until, **({"fetched": raw["fetched"]} if isinstance(raw.get("fetched"), str) else {})}
