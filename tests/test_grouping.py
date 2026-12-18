import random

from crashcat.grouping import assign
from crashcat.model import Signature
from crashcat.similarity import FrameWeights, Params


def S(frames, tpl="m", root="E"):
    return Signature(root, tpl, tuple(frames), True, "|".join(frames) + tpl + root)


def partition(result):
    groups = {}
    for h, key in result.items():
        groups.setdefault(key, set()).add(h)
    return {frozenset(v) for v in groups.values()}


P = Params(tau=0.6, w_frame=1.0, w_msg=0.0, decay=1.0, partial_class=0.0)
W = FrameWeights.from_signatures([])


def test_joins_existing_issue_when_similar():
    existing = {"ISS-0001": [S(["a.A.x", "a.B.y"])]}
    s = S(["a.A.x", "a.B.y", "a.C.z"])
    assert assign([(s, 3)], existing, W, P) == {s.hash: "ISS-0001"}


def test_creates_new_issue_when_dissimilar():
    existing = {"ISS-0001": [S(["a.A.x"])]}
    s = S(["b.Q.q"])
    assert assign([(s, 1)], existing, W, P) == {s.hash: "new:1"}


def test_different_root_type_never_joins():
    existing = {"ISS-0001": [S(["a.A.x"], root="E1")]}
    s = S(["a.A.x"], root="E2")
    assert assign([(s, 1)], existing, W, P)[s.hash] == "new:1"


def test_assign_average_linkage_no_chaining():
    # A~B high, B~C high, A~C zero; with average linkage C must not join {A,B}.
    a = S(["f.F.1", "f.F.2", "f.F.3", "f.F.4"])
    b = S(["f.F.1", "f.F.2", "f.F.3", "f.F.4", "g.G.1", "g.G.2"])
    c = S(["g.G.1", "g.G.2"])  # c~b alone would pass tau; c~a is 0
    res = assign([(a, 10), (b, 5), (c, 1)], {}, W, P)
    assert res[a.hash] == res[b.hash]
    assert res[c.hash] != res[a.hash]


def test_assign_order_independent():
    sigs = [S([f"p.C{i % 4}.m", f"p.D{i % 3}.n", f"p.E{i}.o"]) for i in range(24)]
    batch = [(s, (i * 7) % 5 + 1) for i, s in enumerate(sigs)]
    base = partition(assign(batch, {}, W, P))
    for seed in range(5):
        shuffled = batch[:]
        random.Random(seed).shuffle(shuffled)
        assert partition(assign(shuffled, {}, W, P)) == base


def test_assign_new_issues_within_batch():
    a = S(["a.A.x", "a.B.y"])
    b = S(["a.A.x", "a.B.y", "a.C.z"])
    c = S(["z.Z.z"])
    res = assign([(a, 5), (b, 2), (c, 1)], {}, W, P)
    assert res[a.hash] == res[b.hash] == "new:1"
    assert res[c.hash] == "new:2"
