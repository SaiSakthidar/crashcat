"""Grouping accuracy against a labelled sample.

Runs the real Engine on a temporary database, so the numbers measure the code
that ships. Usage:

    python -m crashcat.eval tests/fixtures/labelled-sample.txt [--half tune|test|all] [--sweep]
"""
from __future__ import annotations

import argparse
import random
import tempfile
from collections import Counter, defaultdict
from dataclasses import dataclass, field, replace
from pathlib import Path

from .engine import Engine
from .model import Report
from .parser import parse_file
from .similarity import Params


@dataclass
class EvalResult:
    pairwise_p: float
    pairwise_r: float
    pairwise_f1: float
    bcubed_f1: float
    n_pred: int
    n_true: int
    splits: list = field(default_factory=list)   # (label, {issue: count})
    merges: list = field(default_factory=list)   # (issue, {label: count})


def _c2(n: int) -> int:
    return n * (n - 1) // 2


def pair_scores(true: list, pred: list) -> dict:
    cont = Counter(zip(true, pred))
    tc, pc = Counter(true), Counter(pred)
    tp = sum(_c2(n) for n in cont.values())
    pp, tt = sum(_c2(n) for n in pc.values()), sum(_c2(n) for n in tc.values())
    p = tp / pp if pp else 1.0
    r = tp / tt if tt else 1.0
    f1 = 2 * p * r / (p + r) if p + r else 0.0
    n = len(true)
    bp = sum(cont[(t, q)] / pc[q] for t, q in zip(true, pred)) / n if n else 1.0
    br = sum(cont[(t, q)] / tc[t] for t, q in zip(true, pred)) / n if n else 1.0
    bf = 2 * bp * br / (bp + br) if bp + br else 0.0
    return {"pairwise_p": p, "pairwise_r": r, "pairwise_f1": f1, "bcubed_f1": bf}


def split_halves(reports: list[Report], seed: int = 7) -> tuple[list[Report], list[Report]]:
    by_label: dict[str, list[Report]] = defaultdict(list)
    for r in reports:
        by_label[r.label or ""].append(r)
    rng = random.Random(seed)
    tune, test = [], []
    for label in sorted(by_label):
        group = sorted(by_label[label], key=lambda r: r.id)
        rng.shuffle(group)
        for i, r in enumerate(group):
            (tune if i % 2 == 0 else test).append(r)
    order = {r.id: i for i, r in enumerate(reports)}
    return sorted(tune, key=lambda r: order[r.id]), sorted(test, key=lambda r: order[r.id])


def evaluate(reports: list[Report], params: Params | None = None) -> EvalResult:
    with tempfile.TemporaryDirectory() as d:
        eng = Engine(Path(d) / "eval.db", params)
        eng.ingest_text("".join(r.raw + "\n" for r in reports), "eval")
        pred = [eng.issue_of(r.id) for r in reports]
        eng.close()
    true = [r.label for r in reports]
    s = pair_scores(true, pred)
    by_label: dict = defaultdict(Counter)
    by_issue: dict = defaultdict(Counter)
    for t, q in zip(true, pred):
        by_label[t][q] += 1
        by_issue[q][t] += 1
    splits = sorted((t, dict(c)) for t, c in by_label.items() if len(c) > 1)
    merges = sorted((q, dict(c)) for q, c in by_issue.items() if len(c) > 1)
    return EvalResult(**s, n_pred=len(by_issue), n_true=len(by_label), splits=splits, merges=merges)


def _fmt(res: EvalResult) -> str:
    return (f"pairwise P={res.pairwise_p:.3f} R={res.pairwise_r:.3f} F1={res.pairwise_f1:.3f} | "
            f"B-cubed F1={res.bcubed_f1:.3f} | issues predicted={res.n_pred} true={res.n_true}")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("path")
    ap.add_argument("--half", choices=["tune", "test", "all"], default="all")
    ap.add_argument("--sweep", action="store_true", help="sweep tau from 0.30 to 0.80")
    ap.add_argument("--seed", type=int, default=7)
    args = ap.parse_args(argv)
    from .model import Report as _R
    reports = [r for r in parse_file(args.path) if isinstance(r, _R) and r.label]
    if args.half != "all":
        tune, test = split_halves(reports, args.seed)
        reports = tune if args.half == "tune" else test
    print(f"{len(reports)} labelled reports ({args.half})")
    if args.sweep:
        print("tau   P      R      F1     B3-F1  issues")
        for i in range(11):
            tau = round(0.30 + 0.05 * i, 2)
            r = evaluate(reports, replace(Params(), tau=tau))
            print(f"{tau:.2f}  {r.pairwise_p:.3f}  {r.pairwise_r:.3f}  {r.pairwise_f1:.3f}  {r.bcubed_f1:.3f}  {r.n_pred}")
        return 0
    res = evaluate(reports)
    print(_fmt(res))
    for label, c in res.splits:
        print(f"  SPLIT {label}: {c}")
    for issue, c in res.merges:
        print(f"  MERGE {issue}: {c}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
