"""Tolerant parser: raw text -> Report | InvalidReport.

Never raises on content. Every header-delimited block yields exactly one item.
"""
from __future__ import annotations

import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator

from .model import ExceptionSegment, Frame, InvalidReport, Report

_HEADER = re.compile(r"(?m)^=== report(?: (.*?))? ===[ \t]*$")
_FIELD = re.compile(r"^([A-Za-z_][\w ]*?)\s*:\s?(.*)$")
_FRAME = re.compile(r"^\s+at\s+([^\s(]+)(?:\((.*?)\))?\s*$")
_MORE = re.compile(r"^\s+\.\.\. \d+ more\s*$")
_EXC = re.compile(r"^(?:Caused by: )?([A-Za-z_$][\w$]*(?:\.[\w$]+)+|[A-Z][\w$]*(?:Exception|Error|Throwable))(?::\s?(.*))?$")
_ISO = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(:\d{2}(\.\d+)?)?(Z|[+-]\d{2}:?\d{2})?$")
_HEADER_KEYS = {"time", "release", "user", "device", "crashed", "issue_id"}
_TRUE = {"yes", "true", "y", "1"}
_FALSE = {"no", "false", "n", "0"}


def parse_file(path: str | Path) -> Iterator[Report | InvalidReport]:
    data = Path(path).read_bytes()
    yield from parse_text(data.decode("utf-8", errors="replace"))


def parse_text(text: str) -> Iterator[Report | InvalidReport]:
    text = text.lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n")
    headers = list(_HEADER.finditer(text))
    for i, m in enumerate(headers):
        end = headers[i + 1].start() if i + 1 < len(headers) else len(text)
        raw = text[m.start():end].rstrip("\n") + "\n"
        rid = (m.group(1) or "").strip() or None
        try:
            yield _parse_block(rid, raw, text[m.end():end])
        except Exception as e:  # defensive: content must never crash us
            yield InvalidReport(rid, f"parse error: {type(e).__name__}", raw)


def _parse_block(rid: str | None, raw: str, body: str) -> Report | InvalidReport:
    if rid is None or " " in rid:
        return InvalidReport(None, "bad header", raw)
    lines = body.split("\n")
    fields: dict[str, str] = {}
    idx = 0
    while idx < len(lines):
        line = lines[idx]
        if not line.strip():
            if fields:
                idx += 1
                break
            idx += 1
            continue
        fm = _FIELD.match(line)
        if fm and not _EXC.match(line):
            key = fm.group(1).strip().lower()
            if key in _HEADER_KEYS:
                fields[key] = fm.group(2).strip()
            idx += 1  # unknown metadata fields are ignored
            continue
        break  # first non-field line: the trace starts here

    def bad(reason: str) -> InvalidReport:
        return InvalidReport(rid, reason, raw)

    for key in ("time", "release", "device", "crashed"):
        if key not in fields:
            return bad(f"missing {key}")
        if not fields[key]:
            return bad(f"empty {key}")
    when = _parse_time(fields["time"])
    if when is None:
        return bad("unparseable time")
    crashed_s = fields["crashed"].lower()
    if crashed_s not in _TRUE | _FALSE:
        return bad("invalid crashed value")
    segments = _parse_trace(lines[idx:])
    if not segments or not any(s.frames for s in segments):
        return bad("no stack trace")
    return Report(
        id=rid,
        time=when,
        release=fields["release"],
        user=fields.get("user") or None,
        device=fields["device"],
        crashed=crashed_s in _TRUE,
        segments=tuple(segments),
        raw=raw,
        label=fields.get("issue_id") or None,
    )


def _parse_time(s: str) -> datetime | None:
    s = s.strip()
    if not _ISO.match(s):
        return None
    # Normalise forms older Pythons reject: "+0530" offsets, 1-9 fractional digits.
    s = s.replace("Z", "+00:00")
    s = re.sub(r"([+-]\d{2})(\d{2})$", r"\1:\2", s)
    s = re.sub(r"\.(\d+)", lambda m: "." + (m.group(1) + "000000")[:6], s)
    try:
        dt = datetime.fromisoformat(s)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _parse_trace(lines: list[str]) -> list[ExceptionSegment]:
    segments: list[ExceptionSegment] = []
    cur_type: str | None = None
    cur_msg: list[str] = []
    cur_frames: list[Frame] = []
    in_frames = False
    skipping = False  # inside a Suppressed: block

    def flush():
        if cur_type is not None:
            segments.append(ExceptionSegment(cur_type, "\n".join(cur_msg).strip(), tuple(cur_frames)))

    for line in lines:
        if not line.strip() or _MORE.match(line):
            continue
        stripped = line.strip()
        if stripped.startswith("Suppressed:"):
            skipping = True
            continue
        fm = _FRAME.match(line)
        if fm:
            if skipping or cur_type is None:
                continue
            in_frames = True
            cur_frames.append(_make_frame(fm))
            continue
        is_cause = line.startswith("Caused by:")
        em = _EXC.match(line) if (is_cause or not line[:1].isspace()) else None
        if em and (is_cause or cur_type is None or in_frames):
            skipping = False
            flush()
            cur_type, cur_msg, cur_frames, in_frames = em.group(1), [em.group(2) or ""], [], False
            continue
        if cur_type is not None and not in_frames and not skipping:
            cur_msg.append(line)  # continuation of a multi-line message
    flush()
    return segments


def _make_frame(m: re.Match) -> Frame:
    qualified, loc = m.group(1), m.group(2)
    file = line = None
    if loc:
        if ":" in loc:
            f, _, n = loc.rpartition(":")
            file = f or None
            line = int(n) if n.isdigit() else None
        elif loc not in ("Native Method", "Unknown Source"):
            file = loc
    return Frame(raw=m.group(0).strip()[3:].strip(), qualified=qualified, file=file, line=line)
