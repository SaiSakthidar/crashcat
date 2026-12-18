import re

from crashcat.parser import parse_text
from crashcat.signature import extract_signature, root_segment
from crashcat.templates import TemplateMiner
from tests.conftest import block_for_label

APP = "com.driftwood.journal"


def rep(text):
    (r,) = list(parse_text(text))
    return r


def sig(text, k=5):
    return extract_signature(rep(text), APP, TemplateMiner(), k=k)


def test_root_is_deepest_cause(labelled_text):
    r = rep(block_for_label(labelled_text, "issue-31"))
    assert root_segment(r).type.endswith("SocketException")
    assert sig(block_for_label(labelled_text, "issue-31")).root_type.endswith("SocketException")


def test_key_frames_root_first_then_wrappers(labelled_text):
    s = sig(block_for_label(labelled_text, "issue-31"))
    assert s.is_app
    assert any(k.endswith("SyncApi.pushEntries") for k in s.key_frames)
    assert any(k.endswith("SyncWorker.doWork") for k in s.key_frames)


def test_framework_fallback_drops_generic_tail(labelled_text):
    s = sig(block_for_label(labelled_text, "issue-25"))
    assert s.is_app is False
    assert s.key_frames
    for k in s.key_frames:
        assert "Looper" not in k and "ZygoteInit" not in k and "ActivityThread.main" not in k


def test_template_uses_wrapper_message_when_root_empty():
    text = """=== report r_1 ===
time: 2026-11-02T09:23:00Z
release: 1
device: d
crashed: yes

java.lang.RuntimeException: Unable to start activity Foo
\tat com.driftwood.journal.A.b(A.kt:1)
Caused by: java.lang.NullPointerException
\tat com.driftwood.journal.C.d(C.kt:2)
"""
    s = sig(text)
    assert s.root_type == "java.lang.NullPointerException"
    assert s.template == "Unable to start activity Foo"
    assert s.key_frames[0] == "com.driftwood.journal.C.d"


def test_signature_hash_stable_and_line_insensitive(labelled_text):
    text = block_for_label(labelled_text, "issue-09")
    shifted = re.sub(r":(\d+)\)", lambda m: f":{int(m.group(1)) + 10})", text)
    assert sig(text).hash == sig(shifted).hash
    assert len(sig(text).hash) == 16


def test_k_limit(labelled_text):
    s = sig(block_for_label(labelled_text, "issue-28"))  # long framework-only trace
    assert len(s.key_frames) <= 5
    s = sig(block_for_label(labelled_text, "issue-31"), k=2)
    app = [f for f in s.key_frames if f.startswith(APP)]
    assert len(app) == 2  # k caps app frames; the root's own framework frames follow
    assert len(s.key_frames) <= 2 + 3


def test_frames_deduplicated_preserving_order(labelled_text):
    s = sig(block_for_label(labelled_text, "issue-31"))
    assert len(s.key_frames) == len(set(s.key_frames))


def test_top_frame_first_for_simple_trace(labelled_text):
    s = sig(block_for_label(labelled_text, "issue-09"))
    assert s.key_frames[:2] == (
        "com.driftwood.journal.ui.BaseFragment.getBinding",
        "com.driftwood.journal.profile.ProfileFragment.onDestroyView",
    )


def _trace(exc, frames):
    body = "\n".join(f"\tat {f}(X.kt:1)" for f in frames)
    return (f"=== report r_1 ===\ntime: 2026-11-02T09:23:00Z\nrelease: 1\ndevice: d\ncrashed: yes\n\n"
            f"{exc}: m\n{body}\n")


def test_race_condition_signature_uses_crash_site_class_only():
    editor = _trace("android.database.sqlite.SQLiteDatabaseLockedException",
                    ["com.driftwood.journal.data.EntryDao_Impl.insert", "com.driftwood.journal.data.EntryRepository.save",
                     "com.driftwood.journal.editor.EditorViewModel.onSave"])
    sync = _trace("android.database.sqlite.SQLiteDatabaseLockedException",
                  ["com.driftwood.journal.data.EntryDao_Impl.update", "com.driftwood.journal.data.EntryRepository.save",
                   "com.driftwood.journal.sync.SyncWorker.applyRemote"])
    assert sig(editor).key_frames == sig(sync).key_frames == ("com.driftwood.journal.data.EntryDao_Impl",)


def test_out_of_memory_uses_crash_site_class_only():
    a = _trace("java.lang.OutOfMemoryError", ["com.driftwood.journal.image.ImageLoader.readAll",
                                              "com.driftwood.journal.image.ImageLoader.decode"])
    b = _trace("java.lang.OutOfMemoryError", ["com.driftwood.journal.image.ImageLoader.scale",
                                              "com.driftwood.journal.feed.Thumb.bind"])
    assert sig(a).key_frames == sig(b).key_frames == ("com.driftwood.journal.image.ImageLoader",)


def test_logic_errors_keep_caller_frames():
    t = _trace("java.lang.IllegalStateException", ["com.driftwood.journal.a.A.x", "com.driftwood.journal.b.B.y"])
    assert len(sig(t).key_frames) == 2


def test_wrapper_message_restating_cause_is_ignored():
    text = """=== report r_1 ===
time: 2026-11-02T09:23:00Z
release: 1
device: d
crashed: yes

java.lang.RuntimeException: java.lang.NullPointerException
\tat com.driftwood.journal.core.Dispatcher.run(Dispatcher.kt:12)
Caused by: java.lang.NullPointerException
\tat com.driftwood.journal.C.d(C.kt:2)
"""
    assert sig(text).template == ""


def test_framework_root_keeps_its_frames_when_wrapped_by_app_code(labelled_text):
    plain = sig(block_for_label(labelled_text, "issue-28"))
    block = block_for_label(labelled_text, "issue-28")
    head, _, trace = block.partition("\n\n")
    wrapped = (f"{head}\n\njava.lang.RuntimeException: wrapped\n"
               f"\tat com.driftwood.journal.core.Dispatcher.run(Dispatcher.kt:12)\nCaused by: {trace}")
    w = sig(wrapped)
    assert w.key_frames[0] == "com.driftwood.journal.core.Dispatcher.run"
    assert set(plain.key_frames[:3]) <= set(w.key_frames)
