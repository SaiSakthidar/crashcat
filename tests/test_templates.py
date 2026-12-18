from crashcat.templates import TemplateMiner

T = "java.lang.IllegalStateException"


def test_variable_word_collapses():
    m = TemplateMiner()
    m.add(T, "Draft abc already committed")
    assert m.add(T, "Draft def already committed") == "Draft <*> already committed"
    assert m.match(T, "Draft xyz already committed") == "Draft <*> already committed"


def test_protected_tokens_never_wildcard():
    m = TemplateMiner()
    a = m.add(T, "HTTP 401 for GET https://h/v2/me")
    b = m.add(T, "HTTP 500 for GET https://h/v2/me")
    assert a != b
    assert "401" in a and "500" in b


def test_different_types_isolated():
    m = TemplateMiner()
    m.add(T, "Draft abc already committed")
    assert m.add("java.lang.Other", "Draft def already committed") == "Draft def already committed"


def test_different_token_counts_isolated():
    m = TemplateMiner()
    m.add(T, "a b c")
    assert m.add(T, "a b c d") == "a b c d"


def test_roundtrip_json():
    m = TemplateMiner()
    m.add(T, "Draft abc already committed")
    m.add(T, "Draft def already committed")
    m2 = TemplateMiner.from_json(m.to_json())
    assert m2.match(T, "Draft q already committed") == "Draft <*> already committed"


def test_similarity_threshold():
    m = TemplateMiner()
    m.add(T, "lateinit property binding has not been initialized")
    assert m.add(T, "lateinit property adapter has not been initialized") == \
        "lateinit property <*> has not been initialized"
    m.add(T, "Cannot round NaN value.")
    assert m.add(T, "Invalid mood rating.") == "Invalid mood rating."


def test_match_unknown_returns_input():
    assert TemplateMiner().match(T, "never seen") == "never seen"


def test_empty_message():
    m = TemplateMiner()
    assert m.add(T, "") == ""
