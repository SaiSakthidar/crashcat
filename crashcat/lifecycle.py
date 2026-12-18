"""Issue status per file and cumulative issue statistics."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal

Status = Literal["new", "ongoing", "back", "quiet"]


def status(seqs: set[int], current: int) -> Status:
    """Status of an issue after file `current`, given the files it appeared in."""
    if current in seqs:
        if not any(s < current for s in seqs):
            return "new"
        return "ongoing" if current - 1 in seqs else "back"
    return "quiet"


_VERSION = re.compile(r"^(\d+(?:\.\d+)*)(.*)$")


def version_key(v: str) -> tuple:
    """Numeric release order; '4.3.0-beta' < '4.3.0'; text-only versions ('dev') sort first."""
    m = _VERSION.match(v.strip())
    if not m:
        return (0, (), 0, v)
    nums = tuple(int(x) for x in m.group(1).split("."))
    suffix = m.group(2)
    return (1, nums, 0 if suffix else 1, suffix)


@dataclass
class IssueStats:
    id: str
    title: str
    status: Status
    reports: int
    users: int
    crashes: int
    first_seen: datetime
    last_seen: datetime
    releases: list[str]
    per_file: list[tuple[int, int, int]]  # (file seq, reports, distinct users) for 1..current
    latest_users_crash: int
    latest_users_caught: int
    latest_anon_reports: int
    seqs: set[int] = field(default_factory=set)
