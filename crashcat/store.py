"""SQLite persistence. All engine state lives here so it survives restarts."""
from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from .model import Signature

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS files (
    seq INTEGER PRIMARY KEY, name TEXT NOT NULL, sha256 TEXT NOT NULL UNIQUE,
    ingested_at TEXT NOT NULL, added INTEGER, duplicates INTEGER, invalid INTEGER);
CREATE TABLE IF NOT EXISTS seen_ids (id TEXT PRIMARY KEY);
CREATE TABLE IF NOT EXISTS reports (
    id TEXT PRIMARY KEY, file_seq INTEGER NOT NULL, issue_id TEXT NOT NULL,
    time TEXT NOT NULL, release TEXT NOT NULL, user TEXT, device TEXT NOT NULL,
    crashed INTEGER NOT NULL, sig_hash TEXT NOT NULL, raw TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS reports_issue ON reports(issue_id);
CREATE INDEX IF NOT EXISTS reports_file ON reports(file_seq);
CREATE TABLE IF NOT EXISTS invalid_reports (
    file_seq INTEGER NOT NULL, id TEXT, reason TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS issues (
    id TEXT PRIMARY KEY, num INTEGER NOT NULL UNIQUE, created_seq INTEGER NOT NULL, title TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS issue_signatures (
    sig_hash TEXT PRIMARY KEY, issue_id TEXT NOT NULL, root_type TEXT NOT NULL,
    template TEXT NOT NULL, key_frames TEXT NOT NULL, is_app INTEGER NOT NULL,
    report_count INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS sigs_issue ON issue_signatures(issue_id);
CREATE TABLE IF NOT EXISTS events (
    issue_id TEXT NOT NULL, file_seq INTEGER NOT NULL, text TEXT NOT NULL);
"""


class Store:
    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        if str(path) != ":memory:":
            self.path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(str(path), isolation_level=None, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.executescript(SCHEMA)

    def close(self) -> None:
        self.conn.close()

    @contextmanager
    def tx(self) -> Iterator[sqlite3.Connection]:
        self.conn.execute("BEGIN IMMEDIATE")
        try:
            yield self.conn
        except BaseException:
            self.conn.execute("ROLLBACK")
            raise
        else:
            self.conn.execute("COMMIT")

    def reset(self) -> None:
        tables = [r[0] for r in self.conn.execute("SELECT name FROM sqlite_master WHERE type='table'")]
        with self.tx() as c:
            for t in tables:
                c.execute(f"DROP TABLE IF EXISTS {t}")
        self.conn.executescript(SCHEMA)

    # --- meta ---------------------------------------------------------------
    def get_meta(self, key: str, default: str | None = None) -> str | None:
        row = self.conn.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
        return row[0] if row else default

    def set_meta(self, key: str, value: str) -> None:
        self.conn.execute("INSERT INTO meta(key,value) VALUES(?,?) "
                          "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, value))

    # --- reads --------------------------------------------------------------
    def current_seq(self) -> int:
        return self.conn.execute("SELECT COALESCE(MAX(seq),0) FROM files").fetchone()[0]

    def has_file(self, sha: str) -> bool:
        return self.conn.execute("SELECT 1 FROM files WHERE sha256=?", (sha,)).fetchone() is not None

    def seen_ids(self) -> set[str]:
        return {r[0] for r in self.conn.execute("SELECT id FROM seen_ids")}

    def issue_signatures(self) -> dict[str, list[Signature]]:
        out: dict[str, list[Signature]] = {}
        for r in self.conn.execute(
                "SELECT * FROM issue_signatures ORDER BY issue_id, report_count DESC, sig_hash"):
            out.setdefault(r["issue_id"], []).append(row_to_sig(r))
        return out

    def sig_owner(self) -> dict[str, str]:
        return {r[0]: r[1] for r in self.conn.execute("SELECT sig_hash, issue_id FROM issue_signatures")}

    def issue_of(self, report_id: str) -> str | None:
        row = self.conn.execute("SELECT issue_id FROM reports WHERE id=?", (report_id,)).fetchone()
        return row[0] if row else None


def row_to_sig(r: sqlite3.Row) -> Signature:
    return Signature(r["root_type"], r["template"], tuple(json.loads(r["key_frames"])),
                     bool(r["is_app"]), r["sig_hash"])
