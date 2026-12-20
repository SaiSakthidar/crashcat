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


# Kotlin's null assertions are one bug class whatever form the code uses: `x!!` throws a bare
# NullPointerException (KotlinNullPointerException before Kotlin 1.4), while requireNotNull(x)
# and checkNotNull(x) throw IllegalArgument/IllegalStateException("Required value was null.").
# Swapping one for another between releases must not open a new issue.
NPE = "java.lang.NullPointerException"
NULL_ASSERTION_MESSAGE = "Required value was null."


def canonical_root(exc_type: str, message: str) -> tuple[str, str]:
    """Map equivalent null assertions onto the bare NullPointerException that `!!` throws."""
    if exc_type == "kotlin.KotlinNullPointerException":
        return NPE, message
    if exc_type in ("java.lang.IllegalArgumentException", "java.lang.IllegalStateException") \
            and message.strip() == NULL_ASSERTION_MESSAGE:
        return NPE, ""
    return exc_type, message


def root_segment(report: Report) -> ExceptionSegment:
    return report.segments[-1]


ROOT_FRAMEWORK_FRAMES = 3  # root's own frames kept when the root has no app frames


def _root_message(report: Report) -> str:
    """Root cause message; else the nearest wrapper message that is not just the cause restated."""
    segs = report.segments
    for i in range(len(segs) - 1, -1, -1):
        msg = segs[i].message.strip()
        if not msg:
            continue
        if i < len(segs) - 1 and any(msg.startswith(d.type) for d in segs[i + 1:]):
            continue  # RuntimeException(cause) sets message = cause.toString()
        return segs[i].message
    return ""


def extract_signature(report: Report, app_pkg: str | None, miner: TemplateMiner, k: int = 5) -> Signature:
    root = root_segment(report)
    root_type, message = canonical_root(root.type, _root_message(report))
    template = miner.add(root_type, mask_message(message))

    keys: list[str] = []
    for seg in reversed(report.segments):  # root cause first, then outwards
        for f in seg.frames:
            key = frame_key(f)
            if is_app_frame(key, app_pkg) and key not in keys:
                keys.append(key)
    keys = keys[:k]
    is_app = bool(keys)
    root_has_app = any(is_app_frame(frame_key(f), app_pkg) for f in root.frames)
    if not root_has_app:
        # The root's own frames identify a framework-level crash, wrapped or not.
        own = [fk for fk in (frame_key(f) for f in root.frames)
               if not fk.startswith(GENERIC_TAIL) and not is_app_frame(fk, app_pkg)]
        limit = ROOT_FRAMEWORK_FRAMES if is_app else k
        keys += [fk for fk in dict.fromkeys(own)][:limit]
    if is_app and root_type in LOCATION_AGNOSTIC:
        keys = [frame_class(keys[0])]
    key_frames = tuple(keys)
    digest = hashlib.sha1("\x1f".join((root_type, template, *key_frames)).encode()).hexdigest()[:16]
    return Signature(root_type, template, key_frames, is_app, digest)
