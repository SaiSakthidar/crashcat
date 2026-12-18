"""Shared data types used by every layer of crashcat."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True)
class Frame:
    raw: str            # text after "at "
    qualified: str      # "pkg.Class$Inner.method" exactly as written
    file: str | None
    line: int | None


@dataclass(frozen=True)
class ExceptionSegment:
    type: str           # fully qualified exception type
    message: str        # may be multi-line, may be ""
    frames: tuple[Frame, ...]


@dataclass(frozen=True)
class Report:
    id: str
    time: datetime      # tz-aware, UTC
    release: str
    user: str | None
    device: str
    crashed: bool
    segments: tuple[ExceptionSegment, ...]  # [0] outermost, [-1] root cause
    raw: str
    label: str | None = None


@dataclass(frozen=True)
class InvalidReport:
    id: str | None
    reason: str
    raw: str


@dataclass(frozen=True)
class Signature:
    root_type: str
    template: str
    key_frames: tuple[str, ...]
    is_app: bool
    hash: str
