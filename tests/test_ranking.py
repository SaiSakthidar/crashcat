import math
from datetime import datetime, timezone

from crashcat.lifecycle import IssueStats
from crashcat.ranking import rank

T0 = datetime(2026, 11, 1, tzinfo=timezone.utc)


def st(iid, status="ongoing", uc=10, ucaught=0, anon=0, prev_users=10, reports=10, last=T0, releases=("2.0",)):
    cur = uc + ucaught
    return IssueStats(id=iid, title=iid, status=status, reports=reports, users=cur, crashes=uc,
                      first_seen=T0, last_seen=last, releases=list(releases),
                      per_file=[(1, prev_users, prev_users), (2, cur, cur)],
                      latest_users_crash=uc, latest_users_caught=ucaught, latest_anon_reports=anon,
                      seqs={1, 2})


def test_score_formula():
    (r,) = rank([st("A", uc=100, ucaught=50, anon=10, prev_users=50)], "2.0", 1.0, {"A"})
    assert math.isclose(r.score, 120 * math.sqrt(2.0), rel_tol=1e-6)


def test_quiet_sorted_last_by_last_seen():
    later = datetime(2026, 11, 9, tzinfo=timezone.utc)
    out = rank([st("Q1", status="quiet", uc=0, last=T0), st("A", uc=1),
                st("Q2", status="quiet", uc=0, last=later)], "2.0", 1.0, {"A"})
    assert [r.id for r in out] == ["A", "Q2", "Q1"]
    assert out[1].score == 0


def test_likely_fixed_penalty():
    base = rank([st("A", uc=10)], "2.0", 0.5, {"A"})[0].score
    fixed = rank([st("A", uc=10, releases=("1.0",))], "2.0", 0.5, set())[0]
    assert fixed.likely_fixed and math.isclose(fixed.score, base / 2)


def test_likely_fixed_needs_newest_release_share():
    r = rank([st("A", uc=10)], "2.0", 0.2, set())[0]
    assert not r.likely_fixed


def test_regression_flag():
    r = rank([st("A", status="back")], "2.0", 0.5, {"A"})[0]
    assert r.regression
    r = rank([st("A", status="ongoing")], "2.0", 0.5, {"A"})[0]
    assert not r.regression


def test_tie_break_by_reports_then_id():
    out = rank([st("B", reports=5), st("C", reports=9), st("A", reports=5)], "2.0", 1.0, {"A", "B", "C"})
    assert [r.id for r in out] == ["C", "A", "B"]


def test_why_line_format():
    (r,) = rank([st("A", uc=100, ucaught=50, prev_users=50)], "2.0", 1.0, {"A"})
    assert r.why == "150 users this week · 67% crashes · ↑196% w/w"
    (r,) = rank([st("A", status="new", uc=3, prev_users=0)], "2.0", 1.0, {"A"})
    assert r.why == "3 users this week · 100% crashes · new this week"
    (r,) = rank([st("A", uc=10, prev_users=10)], "2.0", 1.0, {"A"})
    assert r.why.endswith("→ flat w/w")
    (r,) = rank([st("A", status="quiet", uc=0)], "2.0", 1.0, set())
    assert r.why.startswith("quiet this week")


def test_why_singular_user():
    (r,) = rank([st("A", status="new", uc=1, prev_users=0)], "2.0", 1.0, {"A"})
    assert r.why.startswith("1 user this week")
