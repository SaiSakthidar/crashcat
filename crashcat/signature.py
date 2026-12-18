"""Report -> Signature: the normalised identity used for grouping."""
from __future__ import annotations

import hashlib

from .model import ExceptionSegment, Report, Signature
from .normalise import GENERIC_TAIL, frame_class, frame_key, is_app_frame, mask_message
from .templates import TemplateMiner

WRAPPER_TYPES = {
    "java.lang.RuntimeException",
    "java.util.concurrent.ExecutionException",
    "java.lang.reflect.InvocationTargetException",
}

# Race conditions and resource exhaustion: the thread that loses the race (or
# allocates last) is the one that crashes, so callers say nothing about the bug.
# For these, the issue is identified by the class where the crash happens.
LOCATION_AGNOSTIC = {
    "java.util.ConcurrentModificationException",
    "android.database.sqlite.SQLiteDatabaseLockedException",
    "android.database.sqlite.SQLiteTableLockedException",
    "java.lang.OutOfMemoryError",
}


def root_segment(report: Report) -> ExceptionSegment:
    return report.segments[-1]


def _root_message(report: Report) -> str:
    for seg in reversed(report.segments):
        if seg.message.strip():
            return seg.message
    return ""


def extract_signature(report: Report, app_pkg: str | None, miner: TemplateMiner, k: int = 5) -> Signature:
    root = root_segment(report)
    template = miner.add(root.type, mask_message(_root_message(report)))

    keys: list[str] = []
    for seg in reversed(report.segments):  # root cause first, then outwards
        for f in seg.frames:
            key = frame_key(f)
            if is_app_frame(key, app_pkg) and key not in keys:
                keys.append(key)
    is_app = bool(keys)
    if not is_app:
        for seg in reversed(report.segments):
            for f in seg.frames:
                key = frame_key(f)
                if not key.startswith(GENERIC_TAIL) and key not in keys:
                    keys.append(key)
            if keys:
                break
    if is_app and root.type in LOCATION_AGNOSTIC:
        keys = [frame_class(keys[0])]
    key_frames = tuple(keys[:k])
    digest = hashlib.sha1("\x1f".join((root.type, template, *key_frames)).encode()).hexdigest()[:16]
    return Signature(root.type, template, key_frames, is_app, digest)
