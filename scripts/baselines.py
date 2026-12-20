"""Compare simpler grouping strategies with crashcat on the labelled sample.

Every strategy is scored with the same pairwise precision / recall / F1 as crashcat.eval.
Usage: python scripts/baselines.py [tests/fixtures/labelled-sample.txt]
"""
from __future__ import annotations

import sys
from dataclasses import replace
from pathlib import Path

from crashcat.eval import evaluate, pair_scores
from crashcat.model import Report
from crashcat.normalise import frame_key, infer_app_package, is_app_frame, is_framework, prefix_counts
from crashcat.parser import parse_file
import crashcat.signature as signature
from crashcat.signature import extract_signature, root_segment
from crashcat.similarity import Params
from crashcat.templates import TemplateMiner


def top_app_frame(r: Report, pkg: str | None, with_line: bool) -> str:
    for seg in reversed(r.segments):  # root cause first
        for f in seg.frames:
            if is_app_frame(frame_key(f), pkg):
                return frame_key(f) + (f":{f.line}" if with_line else "")
    return ""


def main(path: str) -> None:
    reports = [r for r in parse_file(path) if isinstance(r, Report)]
    true = [r.label for r in reports]
    keys = {frame_key(f) for r in reports for s in r.segments for f in s.frames}
    pkg = infer_app_package(prefix_counts(k for k in keys if not is_framework(k)))
    miner = TemplateMiner()

    strategies = {
        "First line (type + message)": lambda r: (r.segments[0].type, r.segments[0].message),
        "Root type + top app frame, with line": lambda r: (root_segment(r).type, top_app_frame(r, pkg, True)),
        "Root type + top app frame": lambda r: (root_segment(r).type, top_app_frame(r, pkg, False)),
        "Exact signature only (no merge)": lambda r: extract_signature(r, pkg, miner).hash,
    }
    rows = []
    for name, key in strategies.items():
        pred = [key(r) for r in reports]
        s = pair_scores(true, pred)
        rows.append((name, len(set(pred)), s["pairwise_p"], s["pairwise_r"], s["pairwise_f1"]))

    def run(name: str, params: Params) -> None:
        e = evaluate(reports, params)
        rows.append((name, e.n_pred, e.pairwise_p, e.pairwise_r, e.pairwise_f1))

    run("crashcat, top frame only (k=1)", replace(Params(), k=1))
    saved = set(signature.LOCATION_AGNOSTIC)
    signature.LOCATION_AGNOSTIC.clear()
    try:
        run("crashcat without the race/resource rule", Params())
    finally:
        signature.LOCATION_AGNOSTIC.update(saved)
    run("crashcat", Params())

    print(f"{'Strategy':40} {'issues':>6} {'P':>6} {'R':>6} {'F1':>6}   (true issues: {len(set(true))})")
    for name, n, p, r, f in rows:
        print(f"{name:40} {n:>6} {p:6.3f} {r:6.3f} {f:6.3f}")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else str(Path(__file__).parent.parent / "tests/fixtures/labelled-sample.txt"))
