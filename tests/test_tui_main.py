import pytest
from textual.widgets import DataTable, Input

from crashcat.engine import Engine
from crashcat.tui.app import CrashcatApp
from tests.helpers import a, b


def text_of(widget) -> str:
    return str(widget.content)


@pytest.fixture
def files(tmp_path):
    f1, f2 = tmp_path / "week1.txt", tmp_path / "week2.txt"
    f1.write_text(a("r1", user="u1") + a("r2", user="u2"))
    f2.write_text(a("r3", user="u3") + b("r4", user="u4") + a("r1") + "=== report r_bad ===\ntime: x\n\n")
    return f1, f2


@pytest.fixture
def engine(tmp_path):
    e = Engine(tmp_path / "s.db")
    yield e
    e.close()


async def settle(app, pilot):
    await app.workers.wait_for_complete()
    await pilot.pause()


async def test_launch_with_files_shows_ranked_table(engine, files):
    app = CrashcatApp(engine, list(files))
    async with app.run_test(size=(140, 40)) as pilot:
        await settle(app, pilot)
        table = app.screen.query_one("#issues", DataTable)
        assert table.row_count == 2
        summary = text_of(app.screen.query_one("#summary"))
        assert "week2.txt" in summary and "2 added" in summary
        assert "1 duplicate" in summary and "1 invalid" in summary
        assert "file 2" in text_of(app.screen.query_one("#topbar"))


async def test_ingest_modal_bad_path_shows_error_state_unchanged(engine, files):
    app = CrashcatApp(engine, [files[0]])
    async with app.run_test(size=(140, 40)) as pilot:
        await settle(app, pilot)
        await pilot.press("i")
        await pilot.pause()
        app.screen.query_one("#path", Input).value = "/nope/nothing.txt"
        await pilot.press("enter")
        await settle(app, pilot)
        assert "not found" in text_of(app.screen.query_one("#status")).lower()
        assert app.screen.query_one("#issues", DataTable).row_count == 1
        assert engine.current_seq() == 1


async def test_ingest_same_file_twice_shows_already_ingested_notice(engine, files):
    app = CrashcatApp(engine, [files[0], files[0]])
    async with app.run_test(size=(140, 40)) as pilot:
        await settle(app, pilot)
        assert "already ingested" in text_of(app.screen.query_one("#status"))
        assert engine.current_seq() == 1


async def test_reset_confirm_clears_table(engine, files):
    app = CrashcatApp(engine, list(files))
    async with app.run_test(size=(140, 40)) as pilot:
        await settle(app, pilot)
        await pilot.press("R")
        await pilot.pause()
        await pilot.press("y")
        await settle(app, pilot)
        assert app.screen.query_one("#issues", DataTable).row_count == 0
        assert engine.current_seq() == 0


async def test_reset_cancel_keeps_state(engine, files):
    app = CrashcatApp(engine, list(files))
    async with app.run_test(size=(140, 40)) as pilot:
        await settle(app, pilot)
        await pilot.press("R")
        await pilot.pause()
        await pilot.press("n")
        await settle(app, pilot)
        assert engine.current_seq() == 2


async def test_small_terminal_80x24_renders(engine, files):
    app = CrashcatApp(engine, list(files))
    async with app.run_test(size=(80, 24)) as pilot:
        await settle(app, pilot)
        assert app.screen.query_one("#issues", DataTable).row_count == 2


async def test_filter(engine, files):
    app = CrashcatApp(engine, list(files))
    async with app.run_test(size=(140, 40)) as pilot:
        await settle(app, pilot)
        await pilot.press("slash")
        await pilot.press(*"Mood")
        await pilot.pause()
        assert app.screen.query_one("#issues", DataTable).row_count == 1


async def test_sort_cycles(engine, files):
    app = CrashcatApp(engine, list(files))
    async with app.run_test(size=(140, 40)) as pilot:
        await settle(app, pilot)
        await pilot.press("s")
        await pilot.pause()
        assert "users" in text_of(app.screen.query_one("#topbar"))


async def test_invalid_list_modal(engine, files):
    app = CrashcatApp(engine, list(files))
    async with app.run_test(size=(140, 40)) as pilot:
        await settle(app, pilot)
        await pilot.press("v")
        await pilot.pause()
        t = app.screen.query_one("#invalid", DataTable)
        assert t.row_count == 1
        await pilot.press("escape")
