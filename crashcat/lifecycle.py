"""Issue status per file and cumulative issue statistics."""
from __future__ import annotations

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


def version_key(v: str) -> tuple:
    """Sort releases numerically; non-numeric parts sort after numeric ones."""
    return tuple((0, int(p), "") if p.isdigit() else (1, 0, p) for p in v.split("."))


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
