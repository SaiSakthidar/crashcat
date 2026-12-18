from crashcat.tui.widgets import plural, releases_label, sparkline, status_badge


def test_releases_label():
    assert releases_label(["4.1.0"]) == "4.1.0"
    assert releases_label(["4.1.0", "4.2.0"]) == "4.1.0, 4.2.0"
    assert releases_label(["4.1.0", "4.2.0", "4.3.0"]) == "4.1.0 → 4.3.0"


def test_sparkline_scales_and_blanks_zero():
    assert sparkline([0, 5, 10]).plain == " ▅█"
    assert sparkline([]).plain == ""


def test_plural_and_badge():
    assert plural(1, "duplicate") == "1 duplicate" and plural(2, "duplicate") == "2 duplicates"
    assert status_badge("back").plain == "↻ back"
