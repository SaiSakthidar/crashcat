from datetime import datetime, timezone

import pytest

from crashcat.model import InvalidReport, Report
from crashcat.parser import parse_text
from tests.conftest import block_for_label

README_EXAMPLE = """=== report r_166d8905 ===
time: 2026-11-02T09:23:00Z
release: 4.1.0
user: u_93961
device: Pixel 8 (Android 15)
crashed: yes

java.lang.IllegalArgumentException: Cannot round NaN value.
    at kotlin.math.MathKt__MathJVMKt.roundToInt(MathJVM.kt:1166)
    at com.driftwood.journal.insights.MoodChart.drawAverage(MoodChart.kt:102)
    at com.driftwood.journal.insights.MoodChart.onDraw(MoodChart.kt:61)
    at android.view.Choreographer.doFrame(Choreographer.java:1207)
    at android.os.Looper.loop(Looper.java:289)
    at android.app.ActivityThread.main(ActivityThread.java:8162)
"""


def one(text):
    items = list(parse_text(text))
    assert len(items) == 1, items
    return items[0]


def replace_line(text, prefix, new):
    lines = text.splitlines(keepends=True)
    out = []
    for l in lines:
        if l.startswith(prefix):
            if new is not None:
                out.append(new + "\n")
        else:
            out.append(l)
    return "".join(out)


def test_valid_report_fields():
    r = one(README_EXAMPLE)
    assert isinstance(r, Report)
    assert r.id == "r_166d8905"
    assert r.crashed is True
    assert r.user == "u_93961"
    assert r.release == "4.1.0"
    assert r.device == "Pixel 8 (Android 15)"
    assert r.time == datetime(2026, 11, 2, 9, 23, tzinfo=timezone.utc)
    assert len(r.segments) == 1
    seg = r.segments[0]
    assert seg.type == "java.lang.IllegalArgumentException"
    assert seg.message == "Cannot round NaN value."
    assert len(seg.frames) == 6
    assert seg.frames[1].line == 102
    assert seg.frames[1].qualified == "com.driftwood.journal.insights.MoodChart.drawAverage"
    assert seg.frames[1].file == "MoodChart.kt"


def test_missing_user_is_anonymous():
    r = one(replace_line(README_EXAMPLE, "user:", None))
    assert isinstance(r, Report) and r.user is None


def test_empty_user_is_anonymous():
    r = one(replace_line(README_EXAMPLE, "user:", "user: "))
    assert isinstance(r, Report) and r.user is None


@pytest.mark.parametrize("prefix,new,reason", [
    ("time:", None, "time"),
    ("release:", None, "release"),
    ("device:", None, "device"),
    ("crashed:", None, "crashed"),
    ("release:", "release: ", "release"),
    ("time:", "time: yesterday", "time"),
    ("time:", "time: 2026-11-04T", "time"),
    ("crashed:", "crashed: maybe", "crashed"),
])
def test_invalid_field_cases(prefix, new, reason):
    r = one(replace_line(README_EXAMPLE, prefix, new))
    assert isinstance(r, InvalidReport)
    assert reason in r.reason
    assert r.id == "r_166d8905"


def test_empty_body_is_no_stack_trace():
    head = README_EXAMPLE.split("\n\n")[0] + "\n\n"
    r = one(head)
    assert isinstance(r, InvalidReport) and "no stack trace" in r.reason


def test_exception_without_frames_is_no_stack_trace():
    head = README_EXAMPLE.split("\n\n")[0] + "\n\njava.lang.RuntimeException: boom\n"
    r = one(head)
    assert isinstance(r, InvalidReport) and "no stack trace" in r.reason


@pytest.mark.parametrize("header", ["=== report ===", "=== report  ==="])
def test_bad_header(header):
    r = one(README_EXAMPLE.replace("=== report r_166d8905 ===", header))
    assert isinstance(r, InvalidReport) and "bad header" in r.reason and r.id is None


def test_crashed_true_false_accepted():
    r = one(replace_line(README_EXAMPLE, "crashed:", "crashed: true"))
    assert r.crashed is True
    r = one(replace_line(README_EXAMPLE, "crashed:", "crashed: No"))
    assert r.crashed is False


def test_time_offset_normalised_to_utc():
    r = one(replace_line(README_EXAMPLE, "time:", "time: 2026-11-02T14:53:00+05:30"))
    assert r.time == datetime(2026, 11, 2, 9, 23, tzinfo=timezone.utc)


def test_caused_by_chain(labelled_text):
    r = one(block_for_label(labelled_text, "issue-31"))
    assert len(r.segments) == 5
    assert r.segments[-1].type.endswith("SocketException")
    assert r.segments[0].type == "java.lang.RuntimeException"


def test_multiline_message(labelled_text):
    r = one(block_for_label(labelled_text, "issue-34"))
    assert '{"error":"internal"' in r.segments[0].message
    assert r.segments[0].message.startswith("HTTP 500 for GET")


def test_more_lines_space_indent_and_crlf():
    text = README_EXAMPLE.replace(
        "    at android.app.ActivityThread.main(ActivityThread.java:8162)\n",
        "    at android.app.ActivityThread.main(ActivityThread.java:8162)\n\t... 6 more\n",
    )
    lf = one(text)
    assert all(not f.raw.startswith("...") for f in lf.segments[0].frames)
    assert len(lf.segments[0].frames) == 6
    crlf = one(text.replace("\n", "\r\n"))
    assert crlf.segments == lf.segments
    assert crlf.time == lf.time


def test_native_method_frame():
    text = README_EXAMPLE.replace(
        "    at android.os.Looper.loop(Looper.java:289)\n",
        "    at java.lang.reflect.Method.invoke(Native Method)\n",
    )
    r = one(text)
    f = r.segments[0].frames[4]
    assert f.qualified == "java.lang.reflect.Method.invoke" and f.line is None


def test_no_headers_and_empty_text():
    assert list(parse_text("garbage\nmore garbage\n")) == []
    assert list(parse_text("")) == []


def test_issue_id_field_read_as_label(labelled_text):
    r = one(block_for_label(labelled_text, "issue-08"))
    assert r.label == "issue-08"


def test_labelled_fixture_all_parse(labelled_text):
    items = list(parse_text(labelled_text))
    assert len(items) == 500
    assert all(isinstance(i, Report) for i in items)


def test_binary_garbage_does_not_raise():
    junk = "=== report r_x ===\n" + "".join(chr(c) for c in range(1, 300)) + "\n"
    items = list(parse_text(junk))
    assert len(items) == 1 and isinstance(items[0], InvalidReport)
