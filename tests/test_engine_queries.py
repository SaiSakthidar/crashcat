import pytest

from crashcat.engine import Engine
from tests.helpers import a, b


@pytest.fixture
def eng(tmp_path):
    e = Engine(tmp_path / "s.db")
    e.ingest_text(a("r1", user="u1", time="2026-11-02T01:00:00Z") + a("r2", user="u2", time="2026-11-02T03:00:00Z")
                  + b("r3", user="u3") + "=== report r_bad ===\ntime: x\n\n", "w1")
    yield e
    e.close()


def test_issues_ranked_by_users(eng):
    out = eng.issues()
    assert out[0].users == 2 and "MoodChart.drawAverage" in out[0].title


def test_issue_detail(eng):
    iid = eng.issue_of("r1")
    d = eng.issue(iid)
    assert d.id == iid and d.reports == 2
    assert d.example_trace.startswith("java.lang.IllegalArgumentException: Cannot round NaN value.")
    assert "=== report" not in d.example_trace
    assert d.signatures and d.events == []


def test_unknown_issue_raises_keyerror(eng):
    with pytest.raises(KeyError):
        eng.issue("ISS-9999")


def test_reports_paginated_newest_first_and_raw_report(eng):
    iid = eng.issue_of("r1")
    rows = eng.reports(iid)
    assert [r.id for r in rows] == ["r2", "r1"]
    assert [r.id for r in eng.reports(iid, offset=1, limit=1)] == ["r1"]
    assert rows[0].crashed is True and rows[0].user == "u2"
    assert eng.raw_report("r1").startswith("=== report r1 ===")
    assert eng.raw_report("nope") is None


def test_invalid_list_for_file(eng):
    assert eng.invalid(1) == [("r_bad", "missing release")]


def test_explain_returns_breakdown_for_two_reports(eng):
    same = eng.explain("r1", "r2")
    diff = eng.explain("r1", "r3")
    assert same.gate and same.total == pytest.approx(1.0)
    assert not diff.gate
    with pytest.raises(KeyError):
        eng.explain("r1", "nope")


def test_files_listing(eng):
    (f,) = eng.files()
    assert (f.seq, f.name, f.added, f.duplicates, f.invalid) == (1, "w1", 3, 0, 1)


def test_title_uses_original_message_of_first_report(eng):
    assert eng.issues()[0].title.endswith(": Cannot round NaN value.")


def test_files_records_name_counts_and_time(tmp_path):
    from crashcat.engine import Engine
    from tests.helpers import a
    e = Engine(tmp_path / "s.db")
    e.ingest_text(a("r1") + a("r1"), "w1.txt")
    (f,) = e.files()
    assert (f.seq, f.name, f.added, f.duplicates, f.invalid) == (1, "w1.txt", 1, 1, 0)
    assert f.ingested_at.startswith("20")
