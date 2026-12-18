from collections import Counter

import pytest

from crashcat.model import Frame
from crashcat.normalise import (
    frame_class, frame_key, infer_app_package, is_app_frame, is_framework,
    mask_message, prefix_counts,
)
from crashcat.parser import parse_text


def F(q):
    return Frame(raw=q, qualified=q, file=None, line=None)


def test_frame_key_strips_lambda_numbers():
    a = frame_key(F("com.x.EditorViewModel$onTextChanged$1.invokeSuspend"))
    b = frame_key(F("com.x.EditorViewModel$onTextChanged$2.invokeSuspend"))
    assert a == b == "com.x.EditorViewModel$onTextChanged.invokeSuspend"
    assert frame_key(F("com.x.Foo$lambda-3.invoke")) == "com.x.Foo.invoke"
    assert frame_key(F("com.x.TagListKt$TagList$1$1.invoke")) == "com.x.TagListKt$TagList.invoke"


def test_frame_key_generated_adapter():
    assert frame_key(F("com.x.BackupEntry$$JsonAdapter.fromJson")) == "com.x.BackupEntry$JsonAdapter.fromJson"


def test_frame_class():
    assert frame_class("com.x.data.EntryDao_Impl.insert") == "com.x.data.EntryDao_Impl"
    assert frame_class("noDots") == "noDots"


def test_is_framework():
    assert is_framework("android.os.Looper.loop")
    assert is_framework("okhttp3.internal.http.RealInterceptorChain.proceed")
    assert not is_framework("com.acme.shop.Cart.add")


def test_infer_app_package_driftwood(labelled_text):
    keys = [frame_key(f) for r in parse_text(labelled_text) for s in r.segments for f in s.frames]
    assert infer_app_package(prefix_counts(keys)) == "com.driftwood.journal"


def test_infer_app_package_other_app():
    keys = (["com.acme.shop.cart.Cart.add"] * 30 + ["com.acme.shop.ui.Main.onCreate"] * 20
            + ["android.os.Looper.loop"] * 100 + ["java.lang.Thread.run"] * 50)
    assert infer_app_package(prefix_counts(keys)) == "com.acme.shop"


def test_infer_app_package_none():
    keys = ["android.os.Looper.loop"] * 10 + ["java.lang.Thread.run"] * 5
    assert infer_app_package(prefix_counts(keys)) is None
    assert is_app_frame("com.random.lib.Thing.go", None)
    assert not is_app_frame("android.os.Looper.loop", None)


def test_is_app_frame_with_package():
    assert is_app_frame("com.acme.shop.Cart.add", "com.acme.shop")
    assert not is_app_frame("com.other.lib.X.y", "com.acme.shop")


@pytest.mark.parametrize("raw,expected", [
    ("Draft a3984d75-3d62-9ab7-5bca-e2ce2e68f1fc already committed", "Draft <uuid> already committed"),
    ("HTTP 500 for GET https://api.x.app/v2/entries?since=1&cursor=a", "HTTP 500 for GET https://api.x.app/v2/entries"),
    ("/data/user/0/com.x/files/a.jpg: open failed: ENOENT (No such file or directory)",
     "<path>: open failed: ENOENT (No such file or directory)"),
    ("adapter:com.x.FeedAdapter@9f82c9b", "adapter:com.x.FeedAdapter@<hex>"),
    ("Text '09/11/2023' could not be parsed at index 0", "Text '<str>' could not be parsed at index <num>"),
    ("Failed to allocate a 36725862 byte allocation", "Failed to allocate a <num> byte allocation"),
    ("database is locked (code 5 SQLITE_BUSY)", "database is locked (code <num> SQLITE_BUSY)"),
    ("HTTP 401 for GET https://api.driftwood.app/v2/me", "HTTP 401 for GET https://api.driftwood.app/v2/me"),
    ("begin 6, end 4, length 38", "begin <num>, end <num>, length <num>"),
    ("Text '2026-11-15T13:03:20' could not be parsed", "Text '<str>' could not be parsed"),
    ("at 2026-11-15T13:03:20Z failed", "at <ts> failed"),
    ("request_id 0xdeadbeef01", "request_id <hex>"),
])
def test_mask_message(raw, expected):
    assert mask_message(raw) == expected


def test_mask_multiline_uses_first_line_only():
    assert mask_message('HTTP 500 for GET https://a.b/c?x=1\n{"error":"internal"}') == "HTTP 500 for GET https://a.b/c"
