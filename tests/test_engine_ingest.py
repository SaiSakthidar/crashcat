import re

import pytest

from crashcat import grouping
from crashcat.engine import Engine, NotATextFile
from tests.helpers import INVALID, a, b


@pytest.fixture
def eng(tmp_path):
    e = Engine(tmp_path / "s.db")
    yield e
    e.close()


def headers(text):
    return len(re.findall(r"(?m)^=== report", text))


def test_summary_counts_invariant(eng, labelled_text):
    first = labelled_text.split("\n\n=== report")[0] + "\n\n"
    text = labelled_text + INVALID + INVALID.replace("r_bad", "r_bad2").replace("device: d\n", "") + first + first
    s = eng.ingest_text(text, "f1")
    assert s.added + s.duplicates + s.invalid == headers(text)
    assert (s.added, s.duplicates, s.invalid) == (500, 2, 2)
    assert s.invalid_reasons["unparseable time"] == 1
    assert ("r_bad", "unparseable time") in s.invalid_list


def test_same_issue_groups_and_different_apart(eng):
    s = eng.ingest_text(a("r1") + a("r2") + b("r3"), "f1")
    assert eng.issue_of("r1") == eng.issue_of("r2") != eng.issue_of("r3")
    assert sorted(s.new_issue_ids) == ["ISS-0001", "ISS-0002"]


def test_duplicate_across_files(eng):
    eng.ingest_text(a("r1"), "f1")
    s = eng.ingest_text(a("r1") + a("r2"), "f2")
    assert (s.added, s.duplicates) == (1, 1)


def test_invalid_does_not_reserve_id(eng):
    eng.ingest_text(INVALID, "f1")
    s = eng.ingest_text(a("r_bad"), "f2")
    assert s.added == 1 and s.duplicates == 0


def test_ids_sequential_and_stable_across_reopen(tmp_path):
    f1, f2 = a("r1") + b("r2"), b("r3") + a("r4") + b("r5", user="u9")
    one = Engine(tmp_path / "one.db")
    one.ingest_text(f1, "f1"); one.ingest_text(f2, "f2")
    e = Engine(tmp_path / "two.db"); e.ingest_text(f1, "f1"); e.close()
    two = Engine(tmp_path / "two.db"); two.ingest_text(f2, "f2")
    for rid in ("r1", "r2", "r3", "r4", "r5"):
        assert one.issue_of(rid) == two.issue_of(rid)
    assert {one.issue_of("r1"), one.issue_of("r2")} == {"ISS-0001", "ISS-0002"}
    one.close(); two.close()


def test_rollback_on_failure(eng, monkeypatch):
    eng.ingest_text(a("r1"), "f1")

    def boom(*args, **kw):
        raise RuntimeError("injected")
    monkeypatch.setattr(grouping, "assign", boom)
    with pytest.raises(RuntimeError):
        eng.ingest_text(b("r2") + b("r3"), "f2")
    monkeypatch.undo()
    assert eng.issue_of("r2") is None
    assert eng.current_seq() == 1
    s = eng.ingest_text(b("r2"), "f2")
    assert s.added == 1 and s.new_issue_ids == ["ISS-0002"]


def test_missing_path_and_directory_raise_oserror_state_unchanged(eng, tmp_path):
    with pytest.raises(OSError):
        eng.ingest(tmp_path / "nope.txt")
    with pytest.raises(OSError):
        eng.ingest(tmp_path)
    assert eng.current_seq() == 0


def test_empty_and_headerless_file_zero_summary(eng):
    s = eng.ingest_text("", "empty")
    assert (s.added, s.duplicates, s.invalid) == (0, 0, 0)
    s = eng.ingest_text("hello\nworld\n", "junk")
    assert (s.added, s.duplicates, s.invalid) == (0, 0, 0)


def test_binary_file_rejected_without_advancing(eng, tmp_path):
    p = tmp_path / "bin.dat"
    p.write_bytes(bytes(range(256)) * 100)
    with pytest.raises(NotATextFile):
        eng.ingest(p)
    assert eng.current_seq() == 0


def test_reset_clears_everything(eng):
    eng.ingest_text(a("r1") + b("r2"), "f1")
    eng.reset()
    assert eng.current_seq() == 0 and eng.issue_of("r1") is None
    s = eng.ingest_text(b("r9"), "f1")
    assert s.new_issue_ids == ["ISS-0001"]


def test_rename_event_recorded(eng):
    eng.ingest_text(a("r1") + a("r2"), "f1")
    renamed = a("r3", release="2.0.0").replace("MoodChart.drawAverage", "MoodGraph.drawMean")
    s = eng.ingest_text(renamed, "f2")
    assert eng.issue_of("r3") == eng.issue_of("r1")
    assert any("MoodGraph.drawMean" in ev and "2.0.0" in ev for ev in s.events)


def test_null_assertion_swap_between_releases_keeps_the_issue(tmp_path):
    """`x!!` (NPE) replaced by `requireNotNull(x)` (IAE "Required value was null.") in a release."""
    from tests.test_signature import _null_report
    e = Engine(tmp_path / "s.db")
    e.ingest_text(_null_report("r1", "java.lang.NullPointerException")
                  + _null_report("r2", "java.lang.NullPointerException"), "w1")
    s = e.ingest_text(_null_report("r3", "java.lang.IllegalArgumentException: Required value was null.",
                                   line_shift=8, release="2.0.0"), "w2")
    assert s.new_issue_ids == []
    (issue,) = e.issues()
    assert issue.status == "ongoing" and issue.releases == ["1.0.0", "2.0.0"]
