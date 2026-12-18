from pathlib import Path

from crashcat.__main__ import default_db, parse_args


def test_parse_files_and_db(tmp_path):
    a = parse_args(["--db", str(tmp_path / "x.db"), "w1.txt", "w2.txt"])
    assert a.db == tmp_path / "x.db" and a.files == [Path("w1.txt"), Path("w2.txt")]


def test_default_db_env(monkeypatch, tmp_path):
    monkeypatch.setenv("CRASHCAT_DB", str(tmp_path / "env.db"))
    assert default_db() == tmp_path / "env.db"
    monkeypatch.delenv("CRASHCAT_DB")
    assert default_db() == Path.home() / ".crashcat" / "state.db"


def test_reset_flag():
    assert parse_args(["--reset"]).reset is True
