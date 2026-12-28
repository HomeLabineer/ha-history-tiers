"""The rules: which entity is kept for how long. No Home Assistant or database access here."""

from __future__ import annotations

from dataclasses import dataclass
import re
from typing import Any

from .const import DEFAULT_SPACE, FOREVER_DAYS, LEVELS, NOISE_LEVEL
from .kinds import KINDS

ENTITY_RE = re.compile(r"^[a-z0-9_]+\.[a-z0-9_]+$")
TIME_RE = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")


class PolicyError(ValueError):
    """The policy can't be used."""


@dataclass(frozen=True, slots=True)
class Entity:
    """What the rules need to know about one entity."""

    entity_id: str
    integration: str | None = None
    device_id: str | None = None
    area_id: str | None = None
    kind: str = "other"

def _days(value: Any, what: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= 36500:
        raise PolicyError(f"{what}: enter a whole number of days from 1 to 36500")
    return value


KEYS = {"enabled", "time", "default_days", "events_days", "stats_days", "groups", "moved", "space", "trim_untested"}
GROUP_KEYS = {"id", "name", "days", "members"}


def _only(raw: dict[str, Any], known: set[str], where: str) -> None:
    """A typo must not quietly turn into a default, because defaults delete."""
    if extra := sorted(str(k) for k in raw if k not in known):
        raise PolicyError(f"Unknown setting in {where}: {', '.join(extra)}")


def length(days: int | None) -> float:
    """For comparing keep times: forever is longest."""
    return float("inf") if days is None else days


def _space(raw: dict[str, Any]) -> dict[str, Any]:
    out = {**DEFAULT_SPACE, **(raw or {})}
    if isinstance(out["percent"], bool) or not isinstance(out["percent"], (int, float)) or not 10 <= out["percent"] <= 99:
        raise PolicyError("Warn when the disk is this full: enter a number from 10 to 99")
    return {"percent": int(out["percent"]) if float(out["percent"]).is_integer() else out["percent"], "alert_to": str(out["alert_to"] or "")}


def validate(raw: dict[str, Any]) -> dict[str, Any]:
    """Return a clean copy, or raise PolicyError with a message for a person."""
    if not isinstance(raw, dict):
        raise PolicyError("The settings must be a mapping")
    _only(raw, KEYS, "the settings")
    if not isinstance(raw.get("space") or {}, dict):
        raise PolicyError("Disk space: can't read this choice")
    _only(raw.get("space") or {}, set(DEFAULT_SPACE), "space")
    if not isinstance(raw.get("groups") or [], list) or any(not isinstance(g, dict) for g in raw.get("groups") or []):
        raise PolicyError("Groups must be a list")
    if not TIME_RE.match(str(raw.get("time", "03:30"))):
        raise PolicyError("Time: use HH:MM, for example 03:30")
    default = _days(raw.get("default_days", FOREVER_DAYS), "Everything else")
    groups, ids, seen = [], set(), {}
    for group in raw.get("groups") or []:
        name = str(group.get("name") or "").strip()
        if not name:
            raise PolicyError("Every group needs a name")
        gid = str(group.get("id") or re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_"))
        if not gid or gid in ids:
            raise PolicyError(f"Two groups are called {name}")
        ids.add(gid)
        days = group.get("days")
        _only(group, GROUP_KEYS, name)
        members = []
        if not isinstance(group.get("members") or [], list):
            raise PolicyError(f"{name}: the rules must be a list")
        for member in group.get("members") or []:
            if not isinstance(member, dict):
                raise PolicyError(f"{name}: can't read the rule {member}")
            kind, value = member.get("type"), str(member.get("value") or "").strip()
            if not isinstance(kind, str) or kind not in LEVELS or not value:
                raise PolicyError(f"{name}: can't read the rule {member}")
            if kind == "entity" and not ENTITY_RE.match(value):
                raise PolicyError(f"{name}: {value} is not an entity ID")
            if kind == "kind" and value not in KINDS:
                raise PolicyError(f"{name}: there is no category {value}")
            if (kind, value) in seen:
                if seen[(kind, value)] == gid:
                    continue
                raise PolicyError(f"{value} is in two groups")
            seen[(kind, value)] = gid
            members.append({"type": kind, "value": value})
        groups.append({"id": gid, "name": name, "days": None if days is None else _days(days, name), "members": members})
    moved = raw.get("moved") or {}
    if not isinstance(moved, dict):
        raise PolicyError("Moved entities: use entity: category")
    for entity_id, kind in moved.items():
        if not ENTITY_RE.match(str(entity_id)) or not isinstance(kind, str) or kind not in KINDS:
            raise PolicyError(f"Can't move {entity_id} to {kind}")
    return {
        "moved": dict(moved), "space": _space(raw.get("space")),
        "enabled": raw.get("enabled") is True,
        "time": str(raw.get("time", "03:30")),
        "default_days": default,
        "events_days": _days(raw.get("events_days", default), "Events"),
        "stats_days": _days(raw.get("stats_days", default), "5-minute statistics"),
        "groups": groups,
        "trim_untested": raw.get("trim_untested") is True,
    }


def matches(member: dict[str, str], ent: Entity) -> bool:
    """Does this rule cover this entity?"""
    kind, value = member["type"], member["value"]
    if kind == "entity":
        return ent.entity_id == value
    return value == {
        "device": ent.device_id,
        "area": ent.area_id,
        "integration": ent.integration,
        "kind": ent.kind,
    }[kind]


def resolve(policy: dict[str, Any], ent: Entity) -> tuple[str | None, int | str | None, dict[str, str] | None]:
    """Return (group id, days, deciding rule). The most specific rule wins; on a tie the longest, then the group listed first.

    Group None = everything else; days None = forever."""
    best: tuple[tuple[int, float], str, int | str | None, dict[str, str]] | None = None
    for group in policy["groups"]:
        for member in group["members"]:
            if matches(member, ent):
                level = NOISE_LEVEL if member == {"type": "kind", "value": "noise"} else LEVELS[member["type"]]
                rank = (level, length(group["days"]))
                if best is None or rank > best[0]:
                    best = (rank, group["id"], group["days"], member)
    if best is None:
        return None, policy["default_days"], None
    return best[1], best[2], best[3]


def longest_needed(policy: dict[str, Any]) -> int:
    """The recorder limit these groups need. Anything lower and the recorder itself deletes what should stay."""
    days = [g["days"] for g in policy["groups"]]
    if any(d is None for d in days):
        return FOREVER_DAYS
    return max([policy["default_days"], policy["events_days"], policy["stats_days"], *days])

