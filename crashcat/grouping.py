"""Assign signatures to issues by average-linkage similarity."""
from __future__ import annotations

from .model import Signature
from .similarity import FrameWeights, Params, score

MAX_MEMBERS = 50  # members compared per issue (highest report count first)


def assign(
    batch: list[tuple[Signature, int]],
    issues: dict[str, list[Signature]],
    w: FrameWeights,
    p: Params,
) -> dict[str, str]:
    """Map each batch signature hash to an existing issue key or "new:<n>".

    Deterministic: the batch is processed by descending report count, then hash,
    and ties between issues break on the issue key.
    `issues` members should be ordered by importance (most reports first).
    """
    pools: dict[str, list[Signature]] = {k: list(v[:MAX_MEMBERS]) for k, v in issues.items()}
    by_root: dict[str, list[str]] = {}
    for key, members in pools.items():
        for root in {m.root_type for m in members}:
            by_root.setdefault(root, []).append(key)

    result: dict[str, str] = {}
    n_new = 0
    for sig, _count in sorted(batch, key=lambda t: (-t[1], t[0].hash)):
        if sig.hash in result:
            continue
        best_key, best = None, -1.0
        for key in sorted(by_root.get(sig.root_type, [])):
            members = pools[key]
            avg = sum(score(sig, m, w, p).total for m in members) / len(members)
            if avg > best:
                best_key, best = key, avg
        if best_key is not None and best >= p.tau:
            result[sig.hash] = best_key
            if len(pools[best_key]) < MAX_MEMBERS:
                pools[best_key].append(sig)
        else:
            n_new += 1
            key = f"new:{n_new}"
            result[sig.hash] = key
            pools[key] = [sig]
            by_root.setdefault(sig.root_type, []).append(key)
    return result
