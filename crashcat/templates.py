"""Drain-style message template mining.

Messages are bucketed by (exception type, token count). A message joins the most
similar template in its bucket when at least SIM_THRESHOLD of its tokens match,
and positions that differ become "<*>". Protected tokens (HTTP status codes,
ALL_CAPS error codes) are never turned into wildcards, so "HTTP 401" and
"HTTP 500" stay distinct templates.
"""
from __future__ import annotations

import json
import re

PROTECTED = re.compile(r"^(HTTP|\d{3}|[A-Z][A-Z0-9_]{2,})$")
WILDCARD = "<*>"
SIM_THRESHOLD = 0.6


class TemplateMiner:
    def __init__(self) -> None:
        # (type, token_count) -> list of templates (each a list of tokens)
        self._buckets: dict[tuple[str, int], list[list[str]]] = {}

    def add(self, root_type: str, masked: str) -> str:
        tokens = masked.split()
        bucket = self._buckets.setdefault((root_type, len(tokens)), [])
        idx = self._best(bucket, tokens)
        if idx is None:
            bucket.append(list(tokens))
            return masked if tokens else ""
        tpl = bucket[idx]
        for i, (a, b) in enumerate(zip(tpl, tokens)):
            if a != b:
                tpl[i] = WILDCARD
        return " ".join(tpl)

    def match(self, root_type: str, masked: str) -> str:
        tokens = masked.split()
        bucket = self._buckets.get((root_type, len(tokens)), [])
        idx = self._best(bucket, tokens)
        return masked if idx is None else " ".join(bucket[idx])

    @staticmethod
    def _best(bucket: list[list[str]], tokens: list[str]) -> int | None:
        if not tokens:
            return 0 if bucket else None
        best, best_sim = None, -1.0
        for i, tpl in enumerate(bucket):
            same = 0
            conflict = False
            for a, b in zip(tpl, tokens):
                if a == b or a == WILDCARD:
                    same += 1
                elif PROTECTED.match(a) or PROTECTED.match(b):
                    conflict = True
                    break
            if conflict:
                continue
            sim = same / len(tokens)
            if sim >= SIM_THRESHOLD and sim > best_sim:
                best, best_sim = i, sim
        return best

    def to_json(self) -> str:
        return json.dumps([[t, n, tpls] for (t, n), tpls in self._buckets.items()])

    @classmethod
    def from_json(cls, s: str) -> "TemplateMiner":
        m = cls()
        for t, n, tpls in json.loads(s):
            m._buckets[(t, n)] = tpls
        return m
