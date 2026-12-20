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


async def test_ingest_same_file_twice_counts_duplicates(engine, files):
    app = CrashcatApp(engine, [files[0], files[0]])
    async with app.run_test(size=(140, 40)) as pilot:
        await settle(app, pilot)
        assert "2 duplicates" in text_of(app.screen.query_one("#summary"))
        assert engine.current_seq() == 2


async def test_binary_file_shows_error_state_unchanged(engine, files, tmp_path):
    junk = tmp_path / "photo.jpg"
    junk.write_bytes(bytes(range(256)) * 50)
    app = CrashcatApp(engine, [files[0], junk])
    async with app.run_test(size=(140, 40)) as pilot:
        await settle(app, pilot)
        assert "not a text report file" in text_of(app.screen.query_one("#status"))
        assert engine.current_seq() == 1


async def test_unexpected_ingest_error_keeps_app_running(engine, files, monkeypatch):
    import sqlite3

    def locked(path):
        raise sqlite3.OperationalError("database is locked")
    monkeypatch.setattr(engine, "ingest", locked)
    app = CrashcatApp(engine, [files[0]])
    async with app.run_test(size=(140, 40)) as pilot:
        await settle(app, pilot)
        assert app.is_running
        assert "database is locked" in text_of(app.screen.query_one("#status"))
        assert app.screen.busy is False


async def test_reset_error_is_reported_not_fatal(engine, files, monkeypatch):
    import sqlite3
    app = CrashcatApp(engine, [files[0]])
    async with app.run_test(size=(140, 40)) as pilot:
        await settle(app, pilot)

        def locked():
            raise sqlite3.OperationalError("database is locked")
        monkeypatch.setattr(engine, "reset", locked)
        await pilot.press("R")
        await pilot.pause()
        await pilot.press("y")
        await settle(app, pilot)
        assert app.is_running
        assert "database is locked" in text_of(app.screen.query_one("#status"))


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



async def test_markup_like_values_render_literally_on_every_screen(engine, tmp_path):
    from crashcat.tui.modals import InvalidListModal, RawTextModal
    from crashcat.tui.screens import ExplainScreen, IssueDetailScreen, ReportsScreen
    hostile = tmp_path / "w[red]1.txt"
    hostile.write_text(
        a("r[/x]1", user="u[/i]1", release="4.1.0[/x]", device="Pixel [/b] 8")
        + a("r2", device="Pixel 8 [arm64]", release="4.1.0[/x]")
        + "=== report r[/b]bad ===\ntime: x\n\n")
    app = CrashcatApp(engine, [hostile])
    async with app.run_test(size=(80, 24)) as pilot:
        await settle(app, pilot)
        assert app.is_running
        assert "w[red]1.txt" in text_of(app.screen.query_one("#summary"))
        await pilot.press("v")
        await pilot.pause()
        assert isinstance(app.screen, InvalidListModal)
        await pilot.press("escape", "enter")
        await pilot.pause()
        assert isinstance(app.screen, IssueDetailScreen)
        assert "4.1.0[/x]" in str(app.screen.query_one("#stats").content)
        await pilot.press("r")
        await pilot.pause()
        assert isinstance(app.screen, ReportsScreen)
        table = app.screen.query_one("#reports", DataTable)
        cells = [str(table.get_cell_at((i, 5))) for i in range(table.row_count)]
        assert "Pixel 8 [arm64]" in cells and "Pixel [/b] 8" in cells
        await pilot.press("space", "down", "space", "e")
        await pilot.pause()
        assert isinstance(app.screen, ExplainScreen)
        await pilot.press("escape", "enter")
        await pilot.pause()
        assert isinstance(app.screen, RawTextModal)
        await pilot.press("escape", "escape", "escape", "question_mark")
        await pilot.pause()
        assert app.is_running


async def test_files_view_lists_every_ingested_file_in_order(engine, files):
    from crashcat.tui.modals import FilesModal
    app = CrashcatApp(engine, [files[0], files[1], files[1]])
    async with app.run_test(size=(80, 24)) as pilot:
        await settle(app, pilot)
        await pilot.press("f")
        await pilot.pause()
        assert isinstance(app.screen, FilesModal)
        t = app.screen.query_one("#files", DataTable)
        rows = [[str(c) for c in t.get_row_at(i)] for i in range(t.row_count)]
        assert [r[0] for r in rows] == ["1", "2", "3"]
        assert [r[1] for r in rows] == ["week1.txt", "week2.txt", "week2.txt"]
        assert rows[2][3:6] == ["0", "3", "1"]  # repeated file: nothing added, all duplicates
        await pilot.press("escape")
        await pilot.pause()
        assert not isinstance(app.screen, FilesModal)


async def test_files_view_with_no_files_says_so(engine):
    app = CrashcatApp(engine, [])
    async with app.run_test(size=(80, 24)) as pilot:
        await settle(app, pilot)
        await pilot.press("f")
        await pilot.pause()
        assert "No file ingested yet" in text_of(app.screen.query_one("#status"))
