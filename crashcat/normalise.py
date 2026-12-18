"""Normalisation of frames and messages so equivalent reports compare equal."""
from __future__ import annotations

import re
from collections import Counter
from typing import Iterable

from .model import Frame

FRAMEWORK_PREFIXES: tuple[str, ...] = (
    "java.", "javax.", "kotlin.", "kotlinx.", "android.", "androidx.", "com.android.",
    "dalvik.", "libcore.", "sun.", "com.google.", "okhttp3.", "okio.", "retrofit2.",
    "com.squareup.", "io.reactivex.", "org.", "com.facebook.",
)

# Framework frames that say nothing about where a crash comes from.
GENERIC_TAIL: tuple[str, ...] = (
    "android.os.Looper.", "android.os.Handler.", "android.app.ActivityThread.main",
    "com.android.internal.os.", "java.lang.reflect.Method.invoke", "java.lang.Thread.run",
    "kotlinx.coroutines.", "kotlin.coroutines.", "java.util.concurrent.ThreadPoolExecutor",
    "android.view.Choreographer", "dalvik.system.",
)

_LAMBDA = re.compile(r"\$(?:\d+|lambda-?\d*|\$Lambda\$?\w*)(?=[$.]|$)")
_DOUBLE_DOLLAR = re.compile(r"\$\$")


def frame_key(frame: Frame) -> str:
    """Line-free, lambda-number-free identity of a frame."""
    q = frame.qualified
    prev = None
    while prev != q:  # strip repeated suffixes like $1$1
        prev = q
        q = _LAMBDA.sub("", q)
    return _DOUBLE_DOLLAR.sub("$", q)


def frame_class(key: str) -> str:
    return key.rsplit(".", 1)[0] if "." in key else key


def is_framework(key: str) -> bool:
    return key.startswith(FRAMEWORK_PREFIXES)


def prefix_counts(keys: Iterable[str]) -> Counter:
    """Counts of 2- and 3-segment package prefixes over non-framework frames.

    The special key "" holds the total number of non-framework frames.
    """
    c: Counter = Counter()
    for k in keys:
        if is_framework(k):
            continue
        parts = k.split(".")
        c[""] += 1
        for depth in (2, 3):
            if len(parts) > depth + 1:  # need at least class + method after prefix
                c[".".join(parts[:depth])] += 1
    return c


def infer_app_package(counts: Counter) -> str | None:
    """Most common 3-, then 2-segment prefix covering >= 50% of non-framework frames."""
    total = counts.get("", 0)
    if not total:
        return None
    for depth in (3, 2):
        cands = [(n, p) for p, n in counts.items() if p and p.count(".") == depth - 1]
        if cands:
            n, p = max(cands, key=lambda t: (t[0], t[1]))
            if n * 2 >= total:
                return p
    return None


def is_app_frame(key: str, app_pkg: str | None) -> bool:
    if app_pkg:
        return key == app_pkg or key.startswith(app_pkg + ".")
    return not is_framework(key)


# --- message masking -------------------------------------------------------

_PROTECT = re.compile(r"\bHTTP \d{3}\b|\b[A-Z][A-Z0-9_]{2,}\b")
_MASKS: list[tuple[re.Pattern, str]] = [
    (re.compile(r"\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b"), "<uuid>"),
    (re.compile(r"\b(https?://[^\s?#'\"]+)(?:[?#][^\s'\"]*)?"), r"\1"),
    (re.compile(r"(?<![\w:/])/(?:[\w.\-]+/)+[\w.\-]+"), "<path>"),
    (re.compile(r"@[0-9a-fA-F]{5,}\b"), "@<hex>"),
    (re.compile(r"'[^'\n]*'"), "'<str>'"),
    (re.compile(r"\"[^\"\n]*\""), '"<str>"'),
    (re.compile(r"\b\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?(?:Z|[+-]\d{2}:?\d{2})?"), "<ts>"),
    (re.compile(r"\b0x[0-9a-fA-F]+\b"), "<hex>"),
    (re.compile(r"\b(?=[0-9a-f]*\d)(?=[0-9a-f]*[a-f])[0-9a-f]{8,}\b"), "<hex>"),
    (re.compile(r"(?<![\w<])-?\d+(?:\.\d+)?(?![\w>])"), "<num>"),
]


def mask_message(msg: str) -> str:
    """Replace variable values with placeholders; keep meaningful tokens.

    Only the first line is used: continuation lines are payloads (JSON bodies,
    dumps) whose content varies per report.
    """
    line = re.sub("[\uE000-\uF8FF]", "", msg.split("\n", 1)[0].strip())
    protected: list[str] = []

    def stash(m: re.Match) -> str:
        protected.append(m.group(0))
        return chr(0xE000 + len(protected) - 1)  # private-use char: no digits to mask

    out = _PROTECT.sub(stash, line)
    for pat, rep in _MASKS:
        out = pat.sub(rep, out)
    return re.sub("[\uE000-\uF8FF]", lambda m: protected[ord(m.group(0)) - 0xE000], out)
