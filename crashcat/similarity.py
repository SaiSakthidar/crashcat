"""Similarity between signatures, with IDF-weighted frames.

FrameSim rewards shared frames, weighted so that frames appearing in many
distinct signatures (shared helpers such as a base-class getter or an error
factory) count less than the specific callers that identify a bug. A frame in
the same class but a different method earns partial credit.
"""
from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import dataclass, field
from typing import Iterable

from .model import Signature
from .normalise import frame_class

_HTTP = re.compile(r"\bHTTP (\d{3})\b")


@dataclass(frozen=True)
class Params:
    # Defaults tuned on the tune half of the labelled sample; see docs/eval/.
    k: int = 5
    tau: float = 0.75
    w_frame: float = 0.7
    w_msg: float = 0.3
    partial_class: float = 0.5
    decay: float = 1.0
    idf_power: float = 2.0  # >1 penalises shared helper frames more sharply
    rename_credit: float = 0.5  # differing frame whose caller (next frame) matches
    http_mismatch_penalty: float = 0.5


@dataclass
class ScoreBreakdown:
    gate: bool
    frame_sim: float
    msg_sim: float
    total: float
    # (frame in a, best match in b, match score 0..1, frame weight)
    contributions: list[tuple[str, str | None, float, float]] = field(default_factory=list)


class FrameWeights:
    def __init__(self, df: Counter, n: int) -> None:
        self._df = df
        self._n = n

    @classmethod
    def from_signatures(cls, sigs: Iterable[Signature]) -> "FrameWeights":
        df: Counter = Counter()
        seen: set[str] = set()
        for s in sigs:
            if s.hash in seen:
                continue
            seen.add(s.hash)
            df.update(set(s.key_frames))
        return cls(df, len(seen))

    def idf(self, key: str) -> float:
        return math.log((1 + self._n) / (1 + self._df.get(key, 0))) + 1.0


def _match(a: str, b: str, p: Params) -> float:
    if a == b:
        return 1.0
    if frame_class(a) == frame_class(b):
        return p.partial_class
    return 0.0


def _directional(a: Signature, b: Signature, w: FrameWeights, p: Params):
    num = den = 0.0
    contrib = []
    af, bf = a.key_frames, b.key_frames
    for i, fa in enumerate(af):
        weight = (w.idf(fa) ** p.idf_power) * (p.decay ** i)
        best, best_key = 0.0, None
        for j, fb in enumerate(bf):
            m = _match(fa, fb, p)
            # Renamed/moved code: the frame differs but is called from the same place.
            if m < p.rename_credit and i + 1 < len(af) and j + 1 < len(bf) and af[i + 1] == bf[j + 1] \
                    and fa not in bf and fb not in af:
                m = p.rename_credit
            if m > best:
                best, best_key = m, fb
        num += weight * best
        den += weight
        contrib.append((fa, best_key, best, weight))
    return (num / den if den else 0.0), contrib


def frame_sim(a: Signature, b: Signature, w: FrameWeights, p: Params):
    if not a.key_frames and not b.key_frames:
        return 1.0, []
    ab, contrib = _directional(a, b, w, p)
    ba, _ = _directional(b, a, w, p)
    return (ab + ba) / 2, contrib


def msg_sim(a: str, b: str, p: Params) -> float:
    ta, tb = set(a.split()), set(b.split())
    if not ta and not tb:
        sim = 1.0
    else:
        sim = len(ta & tb) / len(ta | tb)
    ha, hb = _HTTP.findall(a), _HTTP.findall(b)
    if ha and hb and ha != hb:
        sim *= p.http_mismatch_penalty
    return sim


def score(a: Signature, b: Signature, w: FrameWeights, p: Params) -> ScoreBreakdown:
    if a.root_type != b.root_type:
        return ScoreBreakdown(False, 0.0, 0.0, 0.0)
    fs, contrib = frame_sim(a, b, w, p)
    ms = msg_sim(a.template, b.template, p)
    return ScoreBreakdown(True, fs, ms, p.w_frame * fs + p.w_msg * ms, contrib)
