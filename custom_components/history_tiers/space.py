"""Disk space: how full the disk and the database are, against the line a person chose. Alerts only: nothing is deleted for space.
No Home Assistant or database access here."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

GB = 1_000_000_000
WARN_DAYS = 14  # "soon" when the line is less than this many days away at the current growth
ALMOST_FULL = 95  # the disk this full is told as the most urgent, whatever line was chosen


@dataclass(frozen=True, slots=True)
class Size:
    """What was measured. Disk figures are None when the database is on a machine we can't see."""

    file: int  # what the database takes on disk
    reusable: int  # room inside the file that new rows will use first
    disk_total: int | None = None
    disk_free: int | None = None
    measured: bool = True  # False: the database didn't answer, so file and reusable are the last known figures, or 0

    @property
    def live(self) -> int:
        """What history takes."""
        return max(0, self.file - self.reusable)

    @property
    def seen(self) -> bool:
        return self.disk_total is not None and self.disk_free is not None


def repack_need(size: Size, engine: str | None) -> float:
    """A repack writes a second copy; SQLite needs the copy and a journal of the same size: 2.2 (SQLite) or 1.2 times the file free."""
    return size.file * (2.2 if engine == "sqlite" else 1.2)


def repack_room(size: Size, engine: str | None) -> bool:
    return size.disk_free is not None and size.disk_free > repack_need(size, engine)




def status(size: Size, space: dict[str, Any], growth: float) -> dict[str, Any]:
    """Level: ok, soon (the line is less than WARN_DAYS away), full (the disk is as full as the line), disk (the disk is almost full,
    whatever the line), unknown (the disk can't be seen: the database is on another machine). days: until the line at the current growth."""
    if not size.seen:
        return {"level": "unknown", "days": None}
    used, line, days = size.disk_total - size.disk_free, int(size.disk_total * space["percent"] / 100), None
    reached = used >= line
    if not reached and growth > 0:
        days = (line - used) / growth
    level = "full" if reached else "soon" if days is not None and days < WARN_DAYS else "ok"
    if size.disk_total and size.disk_free < size.disk_total * (100 - ALMOST_FULL) / 100:
        level = "disk"
    return {"level": level, "days": None if days is None else round(days, 1)}
