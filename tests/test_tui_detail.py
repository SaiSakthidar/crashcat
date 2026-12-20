import pytest
from textual.widgets import DataTable

from crashcat.engine import Engine
from crashcat.tui.app import CrashcatApp
from crashcat.tui.modals import RawTextModal
from crashcat.tui.screens import ExplainScreen, HelpScreen, IssueDetailScreen, IssuesScreen, ReportsScreen
from tests.helpers import a, b


def text_of(screen, sel) -> str:
    return str(screen.query_one(sel).content)


@pytest.fixture
def files(tmp_path):
    f1, f2 = tmp_path / "week1.txt", tmp_path / "week2.txt"
    f1.write_text(a("r1", user="u1") + a("r2", user="u2") + b("r9", user="u9"))
    renamed = a("r3", user="u3", release="2.0.0").replace("MoodChart.drawAverage", "MoodGraph.drawMean")
    f2.write_text(renamed + a("r4", user="u4", release="2.0.0"))
    return f1, f2


@pytest.fixture
def engine(tmp_path):
    e = Engine(tmp_path / "s.db")
    yield e
    e.close()


async def open_app(engine, files, pilot_size=(140, 45)):
    app = CrashcatApp(engine, list(files))
    return app


async def settle(app, pilot):
    await app.workers.wait_for_complete()
    await pilot.pause()


async def test_detail_shows_required_fields(engine, files):
    app = CrashcatApp(engine, list(files))
    async with app.run_test(size=(140, 45)) as pilot:
        await settle(app, pilot)
        await pilot.press("enter")
        await pilot.pause()
        s = app.screen
        assert isinstance(s, IssueDetailScreen)
        head = text_of(s, "#detail-header")
        assert "ISS-0001" in head and "ongoing" in head and "MoodChart.drawAverage" in head
        stats = text_of(s, "#stats")
        for word in ("Reports", "Users", "First seen", "Last seen", "Releases", "1.0.0", "2.0.0"):
            assert word in stats
        assert "users this week" in text_of(s, "#why")
        assert "IllegalArgumentException: Cannot round NaN value." in text_of(s, "#trace")


async def test_events_shown(engine, files):
    app = CrashcatApp(engine, list(files))
    async with app.run_test(size=(140, 45)) as pilot:
        await settle(app, pilot)
        await pilot.press("enter")
        await pilot.pause()
        assert "picked up MoodGraph.drawMean" in text_of(app.screen, "#events")


async def test_reports_list_and_raw_report(engine, files):
    app = CrashcatApp(engine, list(files))
    async with app.run_test(size=(140, 45)) as pilot:
        await settle(app, pilot)
        await pilot.press("enter", "r")
        await pilot.pause()
        assert isinstance(app.screen, ReportsScreen)
        assert app.screen.query_one("#reports", DataTable).row_count == 4
        await pilot.press("enter")
        await pilot.pause()
        assert isinstance(app.screen, RawTextModal)
        assert "=== report" in text_of(app.screen, "#raw")


async def test_explain_two_reports(engine, files):
    app = CrashcatApp(engine, list(files))
    async with app.run_test(size=(140, 45)) as pilot:
        await settle(app, pilot)
        await pilot.press("enter", "r")
        await pilot.pause()
        await pilot.press("space", "down", "space", "e")
        await pilot.pause()
        s = app.screen
        assert isinstance(s, ExplainScreen)
        body = text_of(s, "#explain-summary")
        for word in ("FrameSim", "MsgSim", "total", "τ"):
            assert word in body
        assert "same issue" in body


async def test_explain_needs_two_marked(engine, files):
    app = CrashcatApp(engine, list(files))
    async with app.run_test(size=(140, 45)) as pilot:
        await settle(app, pilot)
        await pilot.press("enter", "r", "e")
        await pilot.pause()
        assert isinstance(app.screen, ReportsScreen)


async def test_escape_navigates_back(engine, files):
    app = CrashcatApp(engine, list(files))
    async with app.run_test(size=(140, 45)) as pilot:
        await settle(app, pilot)
        await pilot.press("enter", "r")
        await pilot.pause()
        await pilot.press("escape")
        await pilot.pause()
        assert isinstance(app.screen, IssueDetailScreen)
        await pilot.press("escape")
        await pilot.pause()
        assert isinstance(app.screen, IssuesScreen)


async def test_help_screen(engine, files):
    app = CrashcatApp(engine, list(files))
    async with app.run_test(size=(140, 45)) as pilot:
        await settle(app, pilot)
        await pilot.press("question_mark")
        await pilot.pause()
        assert isinstance(app.screen, HelpScreen)


async def test_detail_small_terminal(engine, files):
    app = CrashcatApp(engine, list(files))
    async with app.run_test(size=(80, 24)) as pilot:
        await settle(app, pilot)
        await pilot.press("enter")
        await pilot.pause()
        assert isinstance(app.screen, IssueDetailScreen)


async def test_detail_per_file_counts_name_each_file(engine, files):
    app = CrashcatApp(engine, list(files))
    async with app.run_test(size=(140, 45)) as pilot:
        await settle(app, pilot)
        await pilot.press("enter")
        await pilot.pause()
        stats = text_of(app.screen, "#stats")
        assert "week1.txt: 2" in stats and "week2.txt: " in stats
