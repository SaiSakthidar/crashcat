"""Human-readable issue titles."""
from __future__ import annotations

import re
import statistics

from .model import Signature
from .similarity import FrameWeights

MAX_MSG = 90
_PACKAGE = re.compile(r"\b(?:[a-z_][\w]*\.)+(?=[A-Z])")
_UUID = re.compile(r"\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b")
_URL_QUERY = re.compile(r"(https?://[^\s?#]+)[?#]\S*")


def readable_message(original: str) -> str:
    """First line of a real message with only noisy ids removed (keeps names developers recognise)."""
    line = original.split("\n", 1)[0].strip()
    line = _URL_QUERY.sub(r"\1", _UUID.sub("<id>", line))
    return _PACKAGE.sub("", line)  # java.lang.String -> String


def short(key: str) -> str:
    """'com.x.pkg.Class.method' -> 'Class.method'; a bare class key keeps only the class."""
    parts = key.split(".")
    if len(parts) >= 2 and parts[-1][:1].isupper():  # class-only key (e.g. race signature)
        return parts[-1]
    return ".".join(parts[-2:]) if len(parts) >= 2 else key


def make_title(sig: Signature, w: FrameWeights, message: str | None = None) -> str:
    exc = sig.root_type.rsplit(".", 1)[-1]
    frames = list(sig.key_frames)
    if frames:
        idfs = [w.idf(f) for f in frames]
        median = statistics.median(idfs)
        i = 0
        while i < len(frames) - 1 and idfs[i] < median:
            i += 1  # skip shared helper frames at the top
        where = short(frames[i])
        if i > 0:
            where += f" (via {short(frames[0])})"
    else:
        where = "unknown location"
    title = f"{exc} in {where}"
    msg = readable_message(message) if message and message.strip() else sig.template.strip()
    if msg:
        if len(msg) > MAX_MSG:
            msg = msg[:MAX_MSG - 1] + "…"
        title += f": {msg}"
    return title
