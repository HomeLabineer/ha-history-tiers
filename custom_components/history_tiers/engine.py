"""Database side: counting and trimming, through the recorder's own connection and queue."""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
import functools
import json
import logging
import os
import shutil
import time
import weakref
from typing import Any, override

from sqlalchemy import exists, func, select, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import OperationalError

from homeassistant.components.recorder import Recorder, database_usage, purge
from homeassistant.components.recorder.db_schema import Base, EventData, Events, EventTypes, States, StatesMeta, Statistics, StatisticsShortTerm
from homeassistant.components.recorder.repack import repack_database
from homeassistant.components.recorder.tasks import RecorderTask, SynchronizeTask
from homeassistant.components.recorder.util import _is_retryable_error, periodic_db_cleanups
from homeassistant.helpers.recorder import session_scope

from .ledger import EVENTS, STATS
from .space import Size, repack_room

_LOGGER = logging.getLogger(__name__)
BATCH = 200
PAGE = 100


def _chunks(items: list[Any], size: int) -> Iterable[list[Any]]:
    return (items[i : i + size] for i in range(0, len(items), size))


LOCAL_HOSTS = {None, "", "localhost", "127.0.0.1", "core-mariadb"}


def on_this_disk(instance: Recorder) -> bool:
    """Is the database on the same disk as Home Assistant? SQLite always; MariaDB, MySQL or PostgreSQL when it runs on this machine."""
    url = make_url(instance.db_url)
    return url.get_backend_name() == "sqlite" or url.host in LOCAL_HOSTS


def _disk_folder(instance: Recorder, config_dir: str) -> str:
    url = make_url(instance.db_url)
    return (os.path.dirname(url.database or "") or config_dir) if url.get_backend_name() == "sqlite" else config_dir


def read_disk(instance: Recorder, config_dir: str) -> tuple[int | None, int | None]:
    """Total and free bytes of the database's disk, without asking the database: (None, None) when it is on a machine we can't see."""
    if not on_this_disk(instance):
        return None, None
    disk = shutil.disk_usage(_disk_folder(instance, config_dir))
    return disk.total, disk.free


def read_size(instance: Recorder, config_dir: str) -> Size:
    """Size of the database and its disk. Quick. A database that doesn't answer still leaves the disk to be seen: a full disk is told
    then above all."""
    try:
        with session_scope(session=instance.get_session(), read_only=True) as session:
            match instance.dialect_name:
                case "mysql":
                    _tables, total, free = database_usage._mysql_table_bytes(session)  # noqa: SLF001
                case "postgresql":
                    _tables, total, free = database_usage._postgresql_table_bytes(session)  # noqa: SLF001
                case _:
                    size = session.execute(text("PRAGMA page_size")).scalar_one()
                    total = session.execute(text("PRAGMA page_count")).scalar_one() * size
                    free = session.execute(text("PRAGMA freelist_count")).scalar_one() * size
                    # The log next to the database takes disk space, but it isn't history: a repack goes through it as a whole, and until it
                    # is emptied the history would look twice as big, and be cut for that
                    log = database_usage._sqlite_wal_bytes(session) or 0  # noqa: SLF001
                    total, free = total + log, free + log
    except Exception as err:  # noqa: BLE001 - whatever the database says, the disk can still be looked at
        _LOGGER.warning("The size of the database can't be read: %s", err)
        total, free, measured = 0, 0, False
    else:
        measured = True
    disk_total, disk_free = read_disk(instance, config_dir)
    return Size(int(total), int(free or 0), disk_total, disk_free, measured=measured)



def read_usage(instance: Recorder, week_ago: float, sizes: bool = True) -> dict[str, dict[str, Any]]:
    """Rows, bytes, rows in the last 7 days, oldest row, and the id that stays the same when an entity is renamed, per entity.

    sizes=False leaves out the bytes: Home Assistant's report about them takes minutes on a large database, the rows seconds."""
    try:
        found = [] if not sizes else database_usage.get_database_usage(instance)["entities"]
        if found and all(e["states_bytes"] is None for e in found):
            # SQLite without its dbstat table answers without byte figures: unknown, not nothing
            raise ValueError("this database doesn't give sizes per table")
        size = {e["entity_id"]: ((e["states_bytes"] or 0) + (e["attributes_bytes"] or 0), 0) for e in found} if sizes else None
    except Exception as err:  # noqa: BLE001 - what each entity takes is only for cuts for space; the ordinary trim and the warnings don't need it
        _LOGGER.warning("The database can't say what each entity takes, so the growth forecast uses the last sizes it had: %s", err)  #
        size = None
    with session_scope(session=instance.get_session(), read_only=True) as session:
        names = dict(session.execute(select(StatesMeta.metadata_id, StatesMeta.entity_id)).all())
        total = session.execute(
            select(States.metadata_id, func.count(), func.min(States.last_updated_ts)).group_by(States.metadata_id)
        ).all()
        recent = dict(
            session.execute(
                select(States.metadata_id, func.count()).where(States.last_updated_ts > week_ago).group_by(States.metadata_id)
            ).all()
        )
    return {
        names[mid]: {"id": mid, "rows": rows, "bytes": (size or {}).get(names[mid], (0, 0))[0], "week": recent.get(mid, 0), "oldest": oldest, **({"unpriced": True} if size is None else {})}
        for mid, rows, oldest in total
        if names.get(mid)
    }


def read_shared(instance: Recorder, week_ago: float) -> dict[str, list[Any]]:
    """What isn't of one entity: rows, rows in the last 7 days and the oldest, of events, 5-minute averages and hourly averages."""
    with session_scope(session=instance.get_session(), read_only=True) as session:
        return {
            name: [*session.execute(select(func.count(), func.min(at)).select_from(table)).one(), session.execute(select(func.count()).select_from(table).where(at > week_ago)).scalar() or 0]
            for name, table, at in (("events", Events, Events.time_fired_ts), ("stats", StatisticsShortTerm, StatisticsShortTerm.start_ts), ("hourly", Statistics, Statistics.start_ts))
        }


def read_names(instance: Recorder) -> dict[str, int]:
    """Which history is under which name now. Quick: one small table."""
    with session_scope(session=instance.get_session(), read_only=True) as session:
        return dict(session.execute(select(StatesMeta.entity_id, StatesMeta.metadata_id).where(StatesMeta.entity_id.is_not(None))).all())


def count_older(instance: Recorder, entity_ids: list[str], before: float) -> dict[str, int]:
    """Rows older than the cut-off, per entity."""
    result: dict[str, int] = {}
    with session_scope(session=instance.get_session(), read_only=True) as session:
        for chunk in _chunks(entity_ids, 500):
            result.update(
                session.execute(
                    select(StatesMeta.entity_id, func.count())
                    .join(States, States.metadata_id == StatesMeta.metadata_id)
                    .where(StatesMeta.entity_id.in_(chunk), States.last_updated_ts < before)
                    .group_by(StatesMeta.entity_id)
                ).all()
            )
    return result


_NO_LEGACY: weakref.WeakSet[Recorder] = weakref.WeakSet()


def _loose(instance: Recorder, session: Any) -> list[Any]:
    """In databases from before mid-2022 old states can hang on their event and would be deleted with it. Those events stay.

    Not the recorder's use_legacy_events_index: right after an old database is migrated it can be off while such states are still
    there. Looked up in the database instead; once there are none, none come back (new states never get an event), so that is kept.
    """
    if instance in _NO_LEGACY:
        return []
    if not purge._purging_legacy_format(session):  # noqa: SLF001
        _NO_LEGACY.add(instance)
        return []
    return [~exists().where(States.event_id == Events.event_id)]


def count_shared(instance: Recorder, events_before: float, stats_before: float) -> tuple[int, int]:
    """Events and 5-minute statistics older than their cut-offs."""
    with session_scope(session=instance.get_session(), read_only=True) as session:
        events = select(func.count()).select_from(Events).where(Events.time_fired_ts < events_before, *_loose(instance, session))
        stats = select(func.count()).select_from(StatisticsShortTerm).where(StatisticsShortTerm.start_ts < stats_before)
        return session.execute(events).scalar() or 0, session.execute(stats).scalar() or 0


def read_last_number(instance: Recorder, entity_id: str | None, event_type: str) -> int | None:
    """The last revision the database has, from the sensor's states and from events of its own type, None when there is none.

    In each, last written, not newest by time: after a clock that was wrong for a while, the newest by time can be an old one. Between
    the two, the higher one: the number only goes up, and either can stop coming, the sensor's when it is renamed, disabled or filtered
    out.

    In pages, each read to its end: MariaDB refuses a second query while an earlier one still has rows to give."""
    found = []
    with session_scope(session=instance.get_session(), read_only=True) as session:
        before = None
        while entity_id:  # "unavailable" rows after restarts may come first, any number of them
            query = select(States.state_id, States.state).join(StatesMeta, States.metadata_id == StatesMeta.metadata_id).where(StatesMeta.entity_id == entity_id)
            page = session.execute((query if before is None else query.where(States.state_id < before)).order_by(States.state_id.desc()).limit(PAGE)).all()
            if hit := next((value for _id, value in page if value and value.replace(".", "", 1).isdigit()), None):
                found.append(int(float(hit)))
            if hit or len(page) < PAGE:
                break
            before = page[-1][0]
        rows = session.execute(
            select(EventData.shared_data).select_from(Events).join(EventTypes, Events.event_type_id == EventTypes.event_type_id)
            .join(EventData, Events.data_id == EventData.data_id).where(EventTypes.event_type == event_type)
            .order_by(Events.event_id.desc()).limit(50)
        ).scalars().all()
        for data in rows:
            try:
                found.append(int(json.loads(data)["marker"]))
                break
            except (TypeError, ValueError, KeyError):
                continue
    return max(found, default=None)


def _batch(job: Callable[..., bool]) -> Callable[..., bool | None]:
    """One batch: again when the database was only busy, like Home Assistant's own retry. But that one says "finished" when the database
    refuses, and then nobody knows that nothing was deleted; here the error goes on to TrimTask.run."""

    @functools.wraps(job)
    def wrapper(instance: Recorder, *args: Any) -> bool | None:
        try:
            return job(instance, *args)
        except OperationalError as err:
            if not _is_retryable_error(instance, err):
                raise
            _LOGGER.info("The database is busy, trying again: %s", err)
            time.sleep(instance.db_retry_wait)
            return None  # not finished, and nothing was done

    return wrapper


def synchronize(instance: Recorder, future: Any) -> None:
    """The future is done once the recorder has carried out and committed everything that was asked before now.

    Not the recorder's async_get_commit_future: that says there is nothing to wait for once the queue is empty, also while the last
    task, a rename for example, is still being carried out."""
    instance.queue_task(SynchronizeTask(future))


@_batch
def _trim_events(instance: Recorder, before: datetime) -> bool:
    """Delete one batch of old events. True when finished."""
    with session_scope(session=instance.get_session()) as session:
        if not (loose := _loose(instance, session)):
            return not purge._purge_events_and_data_ids(  # noqa: SLF001
                instance, session, purge.DEFAULT_EVENTS_BATCHES_PER_PURGE, before
            )
        rows = session.execute(select(Events.event_id, Events.data_id).where(Events.time_fired_ts < before.timestamp(), *loose).limit(instance.max_bind_vars)).all()
        purge._purge_event_ids(session, {event_id for event_id, _data in rows})  # noqa: SLF001
        purge._purge_unused_data_ids(instance, session, {data for _event, data in rows if data})  # noqa: SLF001  data other events still use stays
        return len(rows) < instance.max_bind_vars


@_batch
def _trim_stats(instance: Recorder, before: datetime) -> bool:
    """Delete one batch of old 5-minute statistics. True when finished."""
    with session_scope(session=instance.get_session()) as session:
        ids, more = purge._select_short_term_statistics_to_purge(session, before, instance.max_bind_vars)  # noqa: SLF001
        if ids:
            purge._purge_short_term_statistics(session, ids)  # noqa: SLF001
    return not more


@_batch
def _trim_states(instance: Recorder, names: Iterable[str], ids: Mapping[str, int], before: datetime, allows: Callable[[str], bool]) -> bool:
    """Delete one batch of old states. True when finished.

    Home Assistant deletes by name, but what was decided is about the history that had the name. Renames are carried out in this same
    thread, so what a name means now can't change before the deletion."""
    with session_scope(session=instance.get_session(), read_only=True) as session:
        now = dict(session.execute(select(StatesMeta.entity_id, StatesMeta.metadata_id).where(StatesMeta.entity_id.in_(names))).all())
    same = {name for name in names if name in now and now[name] == ids.get(name)}
    delete = getattr(purge.purge_entity_data, "__wrapped__", purge.purge_entity_data)  # without its own retry, see _batch
    return delete(instance, lambda entity_id: entity_id in same and allows(entity_id), before)


class Permit:
    """What may be deleted right now. Queued deletions ask this again before every batch, so a longer time counts at once.

    days: what the gate says this moment, replaced as a whole by the event loop and only read by the recorder's thread.
    """

    def __init__(self, on_done: Callable[[Permit], None]) -> None:
        self.valid, self.open, self.days, self.failed = True, 0, {}, False  # failed: the database refused some of it
        self.step = time.monotonic()  # when it was last known to be under way: queued, or a batch that was carried out
        self.worked: float | None = None  # when a batch was last carried out
        self.tasks: dict[int, float | None] = {}  # per state task not finished yet: when it last carried out a batch, None before the first
        self._on_done = on_done

    def allows(self, name: str, days: int) -> bool:
        return self.valid and (now := self.days.get(name)) is not None and now <= days

    def idle(self, seconds: float) -> bool:
        """No batch was carried out lately. Queued alone isn't work: every night could queue something that never runs."""
        now = time.monotonic()
        if self.tasks:  # one that keeps hitting locks isn't carried by one that finished
            return any(at is None or now - at > seconds for at in self.tasks.values())  # queued alone isn't work
        return self.worked is None or now - self.worked > seconds

    def finished(self, task: object = None) -> None:
        self.tasks.pop(id(task), None)
        self.open -= 1
        if not self.open:
            self._on_done(self)


@dataclass(slots=True)
class TrimTask(RecorderTask):
    """Deletes what is older than so many days, a batch at a time, behind whatever else the recorder has to write."""

    names: frozenset[str]
    days: int
    before: datetime
    permit: Permit
    ids: Mapping[str, int]  # the history each name had when it was counted

    @override
    def run(self, instance: Recorder) -> None:
        try:
            done = self._step(instance)
        except OperationalError as err:
            _LOGGER.error("The database refused to delete, so the rest of this is left for another time: %s", err)
            self.permit.failed = True
            self.permit.finished(self)
            return
        except BaseException:
            self.permit.failed = True
            self.permit.finished(self)  # it won't come back, so it must not keep a space trim waiting for ever
            raise
        if done is not None:  # only busy isn't a step
            self.permit.step = self.permit.tasks[id(self)] = time.monotonic()
            if next(iter(self.names)) not in (EVENTS, STATS):
                self.permit.worked = self.permit.step  # a quick look at events with nothing to do isn't the states getting on
        if done:
            self.permit.finished(self)
        else:
            instance.queue_task(self)

    def _step(self, instance: Recorder) -> bool | None:
        name = next(iter(self.names))
        if name in (EVENTS, STATS):
            return not self.permit.allows(name, self.days) or (_trim_events if name == EVENTS else _trim_stats)(instance, self.before)
        return _trim_states(instance, self.names, self.ids, self.before, lambda name: self.permit.allows(name, self.days))


def queue_trim(instance: Recorder, by_days: Mapping[int, list[str]], now: datetime, permit: Permit, ids: Mapping[str, int]) -> None:
    """Hand the work to the recorder, which does it in small steps between its own writes."""
    tasks = []
    for days, names in sorted(by_days.items()):
        before = now - timedelta(days=days)
        tasks += [TrimTask(frozenset([name]), days, before, permit, {}) for name in names if name in (EVENTS, STATS)]
        tasks += [TrimTask(frozenset(chunk), days, before, permit, {n: ids[n] for n in chunk if n in ids}) for chunk in _chunks([n for n in names if n not in (EVENTS, STATS)], BATCH)]
    if not permit.open:
        permit.step = time.monotonic()
    permit.open += len(tasks)
    for task in tasks:
        permit.tasks[id(task)] = None  # events and averages too
        instance.queue_task(task)
