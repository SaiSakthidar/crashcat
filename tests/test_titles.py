from crashcat.model import Signature
from crashcat.parser import parse_text
from crashcat.signature import extract_signature
from crashcat.similarity import FrameWeights
from crashcat.templates import TemplateMiner
from crashcat.titles import MAX_MSG, make_title


def fixture_sigs(text):
    miner = TemplateMiner()
    return [(r.label, extract_signature(r, "com.driftwood.journal", miner)) for r in parse_text(text)]


def test_title_basic():
    s = Signature("java.lang.IllegalArgumentException", "Cannot round NaN value.",
                  ("com.x.insights.MoodChart.drawAverage", "com.x.insights.MoodChart.onDraw"), True, "h")
    assert make_title(s, FrameWeights.from_signatures([s])) == \
        "IllegalArgumentException in MoodChart.drawAverage: Cannot round NaN value."


def test_title_skips_helper_frame(labelled_text):
    sigs = fixture_sigs(labelled_text)
    w = FrameWeights.from_signatures(s for _, s in sigs)
    s09 = next(s for l, s in sigs if l == "issue-09")
    t = make_title(s09, w)
    assert "ProfileFragment.onDestroyView" in t and "via BaseFragment.getBinding" in t


def test_title_truncates_long_message():
    s = Signature("E", "x" * 200, ("a.B.c",), True, "h")
    t = make_title(s, FrameWeights.from_signatures([s]))
    assert t.endswith("…") and len(t.split(": ", 1)[1]) == MAX_MSG


def test_title_without_message_or_frames():
    s = Signature("java.lang.NullPointerException", "", (), True, "h")
    assert make_title(s, FrameWeights.from_signatures([s])) == "NullPointerException in unknown location"


def test_title_prefers_readable_original_message():
    s = Signature("java.lang.NullPointerException", "Attempt to invoke virtual method '<str>' on a null object reference",
                  ("com.x.feed.FeedAdapter.bindEntry",), True, "h")
    msg = "Attempt to invoke virtual method 'java.lang.String Author.getName()' on a null object reference"
    t = make_title(s, FrameWeights.from_signatures([s]), message=msg)
    assert "Author.getName()" in t and "<str>" not in t


def test_title_masks_ids_in_original_message():
    s = Signature("java.lang.IllegalStateException", "Draft <uuid> already committed", ("a.B.c",), True, "h")
    t = make_title(s, FrameWeights.from_signatures([s]),
                   message="Draft a3984d75-3d62-9ab7-5bca-e2ce2e68f1fc already committed\nmore")
    assert t.endswith("Draft <id> already committed")
