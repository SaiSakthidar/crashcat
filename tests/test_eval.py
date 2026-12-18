from crashcat.eval import evaluate, pair_scores, split_halves
from crashcat.parser import parse_text


def test_perfect_partition_scores_one():
    r = pair_scores(true=["a", "a", "b", "b", "c"], pred=[1, 1, 2, 2, 3])
    assert r["pairwise_p"] == r["pairwise_r"] == r["pairwise_f1"] == r["bcubed_f1"] == 1.0


def test_over_merge_lowers_precision_only():
    r = pair_scores(true=["a", "a", "b", "b"], pred=[1, 1, 1, 1])
    assert r["pairwise_r"] == 1.0 and r["pairwise_p"] == 2 / 6


def test_split_halves_stratified_and_deterministic(labelled_text):
    reports = list(parse_text(labelled_text))
    t1, s1 = split_halves(reports, seed=7)
    t2, s2 = split_halves(reports, seed=7)
    assert [r.id for r in t1] == [r.id for r in t2]
    assert len(t1) + len(s1) == 500 and not ({r.id for r in t1} & {r.id for r in s1})
    labels_multi = {r.label for r in reports if sum(x.label == r.label for x in reports) >= 2}
    assert labels_multi <= {r.label for r in t1} and labels_multi <= {r.label for r in s1}


def test_evaluate_runs_on_fixture(labelled_text):
    res = evaluate(list(parse_text(labelled_text)))
    assert 0.0 <= res.pairwise_f1 <= 1.0 and res.n_true == 37
