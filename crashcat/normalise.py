"""Normalisation of frames and messages so equivalent reports compare equal."""
from __future__ import annotations

import re
from collections import Counter
from typing import Iterable

from .model import Frame

# Platform and widely used library packages. Kept specific (not "org." or "com.google.")
# so apps that live under those namespaces are still recognised as app code.
FRAMEWORK_PREFIXES: tuple[str, ...] = (
    "java.", "javax.", "jdk.", "j$.", "sun.", "kotlin.", "kotlinx.", "android.", "androidx.",
    "com.android.", "dalvik.", "libcore.", "okhttp3.", "okio.", "retrofit2.", "com.squareup.",
    "io.reactivex.", "com.google.android.", "com.google.firebase.", "com.google.gson.",
    "com.google.common.", "com.google.protobuf.", "com.google.crypto.", "com.google.mlkit.",
    "com.facebook.react.", "com.facebook.soloader.", "com.facebook.imagepipeline.",
    "org.json.", "org.apache.", "org.chromium.", "org.jetbrains.", "org.intellij.",
    "org.xmlpull.", "org.w3c.", "org.xml.", "org.koin.", "org.greenrobot.", "org.reactivestreams.",
    "io.ktor.", "io.sentry.", "com.bumptech.glide.", "dagger.", "hilt_aggregated_deps.",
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
    """Package-prefix counts over *distinct* non-framework frame keys.

    Distinct keys, not occurrences: a crash-looping subpackage must not outvote the rest
    of the app. The special key "" holds the number of distinct non-framework keys.
    """
    c: Counter = Counter()
    for k in set(keys):
        if is_framework(k):
            continue
        parts = k.split(".")
        c[""] += 1
        for depth in range(2, len(parts) - 1):  # leave at least Class.method
            c[".".join(parts[:depth])] += 1
    return c


def infer_app_package(counts: Counter) -> str | None:
    """The app's package: the 2-segment prefix covering >= 50% of distinct app keys,
    extended one segment at a time while a child still covers >= 90% of its parent."""
    total = counts.get("", 0)
    if not total:
        return None
    best = _top_child(counts, None, 2)
    if best is None or counts[best] * 2 < total:
        return None
    while True:
        child = _top_child(counts, best, best.count(".") + 2)
        if child is None or counts[child] < 0.9 * counts[best]:
            return best
        best = child


def _top_child(counts: Counter, parent: str | None, depth: int) -> str | None:
    cands = [(n, p) for p, n in counts.items()
             if p and p.count(".") == depth - 1 and (parent is None or p.startswith(parent + "."))]
    return max(cands)[1] if cands else None


def is_app_frame(key: str, app_pkg: str | None) -> bool:
    if app_pkg:
        return key == app_pkg or key.startswith(app_pkg + ".")
    return not is_framework(key)


# --- message masking -------------------------------------------------------

MAX_MESSAGE = 2000  # bound the work (and placeholder count) for pathological lines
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
    line = re.sub("[\uE000-\uF8FF]", "", msg.split("\n", 1)[0].strip()[:MAX_MESSAGE])
    protected: list[str] = []

    def stash(m: re.Match) -> str:
        protected.append(m.group(0))
        return chr(0xE000 + len(protected) - 1)  # private-use char: no digits to mask

    out = _PROTECT.sub(stash, line)
    for pat, rep in _MASKS:
        out = pat.sub(rep, out)
    return re.sub("[\uE000-\uF8FF]", lambda m: protected[ord(m.group(0)) - 0xE000], out)
