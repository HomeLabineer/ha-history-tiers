"""What every entity was promised, and the one gate every deletion goes through.

Nothing here knows Home Assistant or the database, so it can be tested with huge numbers of made-up histories (tests/fuzz_ledger.py).

A promise is how long history is kept. It only gets shorter when a person decides that for this entity. Everything else (moves, renames, edited YAML, new labels after an update) can only make them longer.

A promise is made about a name, but it is about history, and history keeps its own id in the database whatever happens to its name. So
every promise is also kept for the ids that are under that name. When the database shows an id under any name, that name gets
its promise. No rename has to be seen, guessed or followed for that (each way of following names missed one).
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass
import math
from typing import Any

FOREVER = math.inf
NEVER = 36500  # the recorder limit that forever needs
EVENTS, STATS = "!events", "!stats"  # kept like entities; the ! can't be in an entity id


def _number(value: Any) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool) and 0 <= value < math.inf


@dataclass(frozen=True, slots=True)
class Keep:
    """Days to keep; forever is infinite."""

    days: float

    @classmethod
    def of(cls, days: int | None) -> Keep:
        return cls(FOREVER if days is None else days)

    def covers(self, other: Keep) -> bool:
        return self.days >= other.days

    def union(self, other: Keep) -> Keep:
        return Keep(max(self.days, other.days))

    def dump(self) -> list[Any]:
        return [None if self.days == FOREVER else int(self.days)]


class Ledger:
    """The promises. Names without an entry were never promised anything."""

    def __init__(self, promises: Mapping[str, Keep] | None = None, history: Mapping[int, Keep] | None = None, names: Mapping[str, Collection[int]] | None = None) -> None:
        self.promises: dict[str, Keep] = dict(promises or {})
        self.history: dict[int, Keep] = dict(history or {})  # the same promises, per id of the history
        self.names: dict[str, frozenset[int]] = {name: frozenset(ids) for name, ids in (names or {}).items()}  # which ids are under a name; more than one only while the recorder still has renames to carry out
        self.gen = 0  # goes up whenever something is learnt: a count that began before must not prune it

    @classmethod
    def load(cls, data: Mapping[str, list[Any]], history: Mapping[str, list[Any]] | None = None, names: Mapping[str, list[int]] | None = None) -> Ledger:
        """Refuses anything that isn't a promise as dump() writes it: a wrong value that loads would fail later, when it counts."""
        names = {} if names is None else names
        if not isinstance(names, Mapping) or not all(isinstance(n, str) and isinstance(ids, list) and all(isinstance(i, int) and not isinstance(i, bool) for i in ids) for n, ids in names.items()):
            raise ValueError("Which history belongs to which name can't be read in the settings file")
        kept = cls._read({} if history is None else history)
        if not all(i.isdigit() for i in kept):
            raise ValueError("The promises per history in the settings file can't be read")
        return cls(cls._read(data), {int(i): keep for i, keep in kept.items()}, names)

    @staticmethod
    def _read(data: Any) -> dict[str, Keep]:
        if not isinstance(data, Mapping):
            raise ValueError("The promises in the settings file can't be read")
        promises = {}
        for name, entry in data.items():
            if not isinstance(name, str) or not isinstance(entry, list | tuple) or len(entry) != 1:
                raise ValueError(f"The promise for {name!r} in the settings file can't be read")
            days = entry[0]
            if not (days is None or _number(days)):
                raise ValueError(f"The promise for {name} in the settings file can't be read: {entry!r}")
            promises[name] = Keep.of(days)
        return promises

    def dump(self) -> dict[str, list[Any]]:
        return {name: keep.dump() for name, keep in self.promises.items()}

    def dump_history(self) -> dict[str, list[Any]]:
        return {str(i): keep.dump() for i, keep in self.history.items()}

    def dump_names(self) -> dict[str, list[int]]:
        return {name: sorted(ids) for name, ids in self.names.items()}

    def copy(self) -> Ledger:
        return Ledger(self.promises, self.history, self.names)

    def adopt(self, found: Mapping[str, int], gone: Collection[str]) -> None:
        """This stopped without knowing which history some promises were about, and those entities are gone now. Their history can be any
        that nobody knows, so all of that is kept as long as the longest of them. A person can accept less."""
        if lost := [self.promises[name] for name in gone if name in self.promises]:
            longest = Keep(max(keep.days for keep in lost))
            for name, i in found.items():
                if i not in self.history and name not in self.promises:  # with a promise of its own it isn't a stranger
                    self.promises[name] = longest

    def _grow(self) -> None:
        """What is promised about a name is promised about the history under it."""
        for name, ids in self.names.items():
            if name in self.promises:
                for i in ids:
                    self.history[i] = self.promises[name].union(self.history.get(i, self.promises[name]))

    def _decided(self, names: Iterable[str]) -> None:
        """A person decided about these names: that goes for their history too, if it is clear which that is. Otherwise it can only grow."""
        times = Counter(i for ids in self.names.values() for i in ids)
        for name in names:
            for i in self.names.get(name, ()):
                if times[i] == 1 and name in self.promises:
                    self.history[i] = self.promises[name]
        self._grow()

    def seen(self, found: Mapping[str, int], exact: bool) -> None:
        """What the database has under which name now. exact: it has carried out every rename so far, so nothing is anywhere else."""
        before = (dict(self.promises), dict(self.history), dict(self.names))
        try:
            self._seen(found, exact)
        finally:
            if (self.promises, self.history, self.names) != before:
                self.gen += 1

    def _seen(self, found: Mapping[str, int], exact: bool) -> None:
        for name, i in found.items():
            if i in self.history:
                self.promises[name] = self.effective(name, self.history[i])
        if exact:
            there = {*found.values()}
            self.names = {name: frozenset((i,)) for name, i in found.items()}
            self.history = {i: keep for i, keep in self.history.items() if i in there}
        else:
            self.names |= {name: self.names.get(name, frozenset()) | {i} for name, i in found.items()}
        self._grow()

    def effective(self, name: str, now: Keep) -> Keep:
        """What counts: the settings of today or the promise, whichever is longer."""
        return now.union(self.promises[name]) if name in self.promises else now

    def gate(self, name: str, now: Keep) -> int | None:
        """The only place that says what may be deleted: everything older than this many days. None = nothing at all."""
        keep = self.effective(name, now)
        return None if keep.days == FOREVER else math.ceil(keep.days)

    def held(self, now: Mapping[str, Keep]) -> dict[str, Keep]:
        """Names that would be kept shorter than promised, if it were only for the settings of today."""
        return {name: self.promises[name] for name, keep in now.items() if name in self.promises and not keep.covers(self.promises[name])}

    def lengthen(self, now: Mapping[str, Keep]) -> None:
        """Nobody decided anything, so promises can only grow."""
        before = (dict(self.promises), dict(self.history))
        for name, keep in now.items():
            self.promises[name] = self.effective(name, keep)
        self._grow()
        if (self.promises, self.history) != before:
            self.gen += 1

    def save(self, before: Mapping[str, Keep], after: Mapping[str, Keep], picked: Collection[str] = ()) -> None:
        """A person saved new settings after a preview.

        picked: names for which this very save added or changed a rule of their own. That is a decision about that entity. Otherwise a
        shorter time only counts if the settings got shorter and the entity wasn't already held.
        """
        for name, new in after.items():
            if (promised := self.promises.get(name)) is None or name in picked:
                self.promises[name] = new
                continue
            old = before.get(name)
            free = old is not None and old.covers(promised)
            self.promises[name] = Keep(new.days if new.days >= promised.days or free else promised.days)
        self._decided(after)

    def accept(self, names: Iterable[str], now: Mapping[str, Keep]) -> None:
        """A person accepted these from the list they were shown."""
        names = list(names)
        for name in names:
            self.promises[name] = now[name]
        self._decided(names)

    def rename(self, renames: Mapping[str, str]) -> None:
        """All at once, because names can be swapped or passed on. The old name keeps its promise too: if the database could not merge
        two histories, rows are still there under it.

        History moves along to a free name and stays where it is when the new name has history of its own: that is what the recorder does.
        If it turns out otherwise, the history still has its promise, and the next look at the database says where it is."""
        was, names = dict(self.promises), dict(self.names)
        for old, new in renames.items():
            if old in was:
                self.promises[new] = was[old].union(was[new]) if new in was else was[old]
            if old in names and (new not in names or new in renames):
                self.names[new] = names[old]
                if old not in renames.values():
                    del self.names[old]
        self._grow()

    def forget(self, exists: Iterable[str]) -> None:
        """Drop names that have no rows and no entity any more."""
        exists = {*exists, EVENTS, STATS}
        self.promises = {name: keep for name, keep in self.promises.items() if name in exists}
        self.names = {name: ids for name, ids in self.names.items() if name in exists}

    def needed(self) -> int:
        """The recorder limit all promises need."""
        longest = max((keep.days for keep in self.promises.values()), default=0)
        return NEVER if longest == FOREVER else math.ceil(longest)
