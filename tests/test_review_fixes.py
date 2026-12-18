"""Regression tests for findings of the final whole-branch review."""
import random
import re
from datetime import datetime, timezone
from pathlib import Path

import pytest

from crashcat.engine import Engine, NotATextFile
from crashcat.eval import evaluate
from crashcat.lifecycle import version_key
from crashcat.model import InvalidReport, Report
from crashcat.normalise import mask_message
from crashcat.parser import parse_text
from tests.helpers import a, b

FIX = Path(__file__).parent / "fixtures" / "labelled-sample.txt"


# --- C2: app package inference generalises to other package layouts --------------------

@pytest.mark.parametrize("pkg", ["com.acme", "org.driftwood.journal", "app.dw", "com.google.driftwood"])
def test_grouping_accuracy_under_other_package_names(pkg):
    text = FIX.read_text(encoding="utf-8").replace("com.driftwood.journal", pkg)
    reports = [r for r in parse_text(text) if isinstance(r, Report)]
    assert evaluate(reports).pairwise_f1 >= 0.99


# --- I2: binary files are rejected and do not advance the week ----------------------------

def test_binary_file_rejected_state_unchanged(tmp_path):
    e = Engine(tmp_path / "s.db")
    e.ingest_text(a("r1"), "w1")
    p = tmp_path / "x.bin"
    p.write_bytes(random.Random(1).randbytes(20000))
    with pytest.raises(NotATextFile):
        e.ingest(p)
    assert e.current_seq() == 1
    assert {i.status for i in e.issues()} == {"new"}


# --- M6: identical content is processed as a new file (all duplicates) --------------------

def test_identical_content_counts_as_new_file_of_duplicates(tmp_path):
    e = Engine(tmp_path / "s.db")
    p = tmp_path / "w1.txt"
    p.write_text(a("r1") + a("r2"))
    e.ingest(p)
    s = e.ingest(p)
    assert (s.file_seq, s.added, s.duplicates) == (2, 0, 2)
    assert e.issues()[0].status == "quiet"


def test_two_empty_files_both_count(tmp_path):
    e = Engine(tmp_path / "s.db")
    e.ingest_text("", "w1")
    e.ingest_text("", "w2")
    assert e.current_seq() == 2


# --- I3: unknown header fields are ignored, not header terminators ------------------------

def test_unknown_header_field_between_required_fields():
    text = a("r1").replace("release: 1.0.0\n", "os: Android 15\napp version: 4.1.0\nrelease: 1.0.0\n")
    (r,) = parse_text(text)
    assert isinstance(r, Report) and r.release == "1.0.0"


# --- I4: timestamp variants parse the same on every Python version -------------------------

@pytest.mark.parametrize("raw,expected", [
    ("2026-11-02T14:53:00+0530", datetime(2026, 11, 2, 9, 23, tzinfo=timezone.utc)),
    ("2026-11-02T09:23:00.5Z", datetime(2026, 11, 2, 9, 23, 0, 500000, tzinfo=timezone.utc)),
    ("2026-11-02T09:23:00.1234Z", datetime(2026, 11, 2, 9, 23, 0, 123400, tzinfo=timezone.utc)),
    ("2026-11-02T09:23:00.123456789Z", datetime(2026, 11, 2, 9, 23, 0, 123456, tzinfo=timezone.utc)),
])
def test_time_variants(raw, expected):
    (r,) = parse_text(a("r1").replace("time: 2026-11-02T09:00:00Z", f"time: {raw}"))
    assert isinstance(r, Report) and r.time == expected


# --- I5: a UTF-8 BOM does not hide the first report -----------------------------------------

def test_bom_first_report_counted(tmp_path):
    p = tmp_path / "bom.txt"
    p.write_bytes(b"\xef\xbb\xbf" + (a("r1") + a("r2")).encode())
    s = Engine(tmp_path / "s.db").ingest(p)
    assert s.added == 2


# --- M2/M3: pathological content never aborts the file ---------------------------------------

def test_huge_message_line_is_bounded():
    msg = " ".join(["SQLITE_BUSY"] * 20000)
    out = mask_message(msg)
    assert len(out) <= 2100 and "\ue000" not in out


def test_one_bad_report_does_not_abort_file(tmp_path, monkeypatch):
    import crashcat.engine as eng_mod
    real = eng_mod.extract_signature

    def flaky(report, *args, **kw):
        if report.id == "r2":
            raise ValueError("boom")
        return real(report, *args, **kw)
    monkeypatch.setattr(eng_mod, "extract_signature", flaky)
    s = Engine(tmp_path / "s.db").ingest_text(a("r1") + a("r2") + b("r3"), "w1")
    assert (s.added, s.invalid) == (2, 1)
    assert s.invalid_reasons["internal error: ValueError"] == 1


# --- M7: pre-release / non-numeric versions sort below the release they precede ------------

def test_version_key_prerelease_and_text():
    assert sorted(["4.3.1", "4.3.0-beta", "dev", "4.3.0", "4.10"], key=version_key) == \
        ["dev", "4.3.0-beta", "4.3.0", "4.3.1", "4.10"]
