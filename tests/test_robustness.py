"""Claims about grouping robustness, measured on the labelled sample."""
import json
import random
import time
from collections import defaultdict
from pathlib import Path

import pytest

from crashcat.engine import Engine
from tests import mutate
from tests.conftest import DATA


@pytest.fixture(scope="module")
def base(tmp_path_factory, labelled_text_module):
    eng = Engine(tmp_path_factory.mktemp("r") / "s.db")
    eng.ingest_text(labelled_text_module, "labelled")
    yield eng
    eng.close()


@pytest.fixture(scope="module")
def labelled_text_module():
    return (Path(__file__).parent / "fixtures" / "labelled-sample.txt").read_text(encoding="utf-8")


def sample(text, n=120, seed=3):
    bs = mutate.blocks(text)
    return random.Random(seed).sample(bs, n)


def join_rate(eng, originals, mutated_text, name, prefix):
    s = eng.ingest_text(mutated_text, name)
    assert s.added == len(originals), "mutated reports must be new (unique ids)"
    misses = []
    for b in originals:
        orig, new = eng.issue_of(mutate.rid(b)), eng.issue_of(prefix + mutate.rid(b))
        if orig != new:
            misses.append((mutate.label(b), mutate.rid(b), orig, new))
    return 1 - len(misses) / len(originals), misses


def run(base, labelled_text_module, fn, name, prefix):
    bs = sample(labelled_text_module)
    changed = sum(fn(b) != b for b in bs)
    assert changed >= 0.8 * len(bs), "mutation must actually change the reports"
    text = "".join(mutate.new_id(fn(b), prefix) for b in bs)
    return join_rate(base, bs, text, name, prefix)


def test_mutation_line_shift(base, labelled_text_module):
    rate, misses = run(base, labelled_text_module, mutate.shift_lines, "shift", "ms_")
    assert rate == 1.0, misses


def test_mutation_new_values(base, labelled_text_module):
    rate, misses = run(base, labelled_text_module, mutate.new_values, "values", "mv_")
    assert rate >= 0.98, misses


def test_mutation_wrap_in_runtime_exception(base, labelled_text_module):
    rate, misses = run(base, labelled_text_module, mutate.wrap_runtime, "wrap", "mw_")
    assert rate >= 0.98, misses


def n_key_frames(eng, report_id):
    row = eng.store.conn.execute("SELECT s.key_frames FROM reports r JOIN issue_signatures s"
                                 " ON s.sig_hash = r.sig_hash WHERE r.id=?", (report_id,)).fetchone()
    return len(json.loads(row[0]))


def test_mutation_rename_top_frame(base, labelled_text_module):
    """Renamed crash site keeps its issue when callers give evidence (>= 2 key frames).

    A signature whose only key frame is renamed has no remaining structural evidence;
    it starts a new issue by design (documented limitation in DESIGN.md).
    """
    rate, misses = run(base, labelled_text_module, mutate.rename_top_frame, "rename", "mr_")
    bs = sample(labelled_text_module)
    multi = [b for b in bs if n_key_frames(base, mutate.rid(b)) >= 2]
    multi_misses = [m for m in misses if n_key_frames(base, m[1]) >= 2]
    multi_rate = 1 - len(multi_misses) / len(multi)
    print(f"rename join rate: all {rate:.3f}, with caller context {multi_rate:.3f} ({len(multi)} reports)")
    assert multi_rate >= 0.90, multi_misses  # regression floor; measured 0.947 on 2026-12-18


def test_near_miss_pairs_stay_apart(base, labelled_text_module):
    by_label = defaultdict(set)
    for b in mutate.blocks(labelled_text_module):
        by_label[mutate.label(b)].add(base.issue_of(mutate.rid(b)))
    for x, y in [("issue-09", "issue-10"), ("issue-20", "issue-34"), ("issue-17", "issue-35")]:
        assert not (by_label[x] & by_label[y]), (x, y)


def test_known_merges(base, labelled_text_module):
    by_label = defaultdict(set)
    for b in mutate.blocks(labelled_text_module):
        by_label[mutate.label(b)].add(base.issue_of(mutate.rid(b)))
    for lab in ("issue-14", "issue-29", "issue-37", "issue-31"):
        assert len(by_label[lab]) == 1, (lab, by_label[lab])


def partition(eng, ids):
    groups = defaultdict(set)
    for i in ids:
        groups[eng.issue_of(i)].add(i)
    return {frozenset(g) for g in groups.values()}


def test_shuffled_file_same_partition(tmp_path, labelled_text_module):
    bs = mutate.blocks(labelled_text_module)
    ids = [mutate.rid(b) for b in bs]
    parts = []
    for seed in (1, 2):
        shuffled = bs[:]
        random.Random(seed).shuffle(shuffled)
        e = Engine(tmp_path / f"{seed}.db")
        e.ingest_text("".join(shuffled), "x")
        parts.append(partition(e, ids))
        e.close()
    assert parts[0] == parts[1]


@pytest.mark.skipif(not (DATA / "reports-week4.txt").exists(), reason="sample data not downloaded")
def test_week_files_end_to_end(tmp_path):
    e = Engine(tmp_path / "w.db")
    start = time.time()
    for w in range(1, 5):
        text = (DATA / f"reports-week{w}.txt").read_text(encoding="utf-8")
        s = e.ingest(DATA / f"reports-week{w}.txt")
        assert s.added + s.duplicates + s.invalid == text.count("\n=== report") + text.startswith("=== report")
    assert time.time() - start < 60
    c = e.store.conn
    owners = {r[0] for r in c.execute(
        "SELECT DISTINCT issue_id FROM reports WHERE raw LIKE '%DraftStore.autosave%' OR raw LIKE '%DraftRepository.persistDraft%'")}
    assert len(owners) == 1
    (iid,) = owners
    assert any("DraftRepository.persistDraft" in ev for ev in e.issue(iid).events)
    # extract-method refactor in 4.3.0: bindAuthor pulled out of bindEntry, same bug
    refactor = {r[0] for r in c.execute(
        "SELECT DISTINCT issue_id FROM reports WHERE raw LIKE '%Author.getName()%on a null object%'")}
    assert len(refactor) == 1
    statuses = {i.status for i in e.issues()}
    assert "quiet" in statuses and "ongoing" in statuses
    e.close()
