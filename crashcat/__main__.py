"""crashcat entry point: `crashcat [--db PATH] [--reset] [FILE ...]`."""
from __future__ import annotations

import argparse
import os
from pathlib import Path


def default_db() -> Path:
    env = os.environ.get("CRASHCAT_DB")
    return Path(env) if env else Path.home() / ".crashcat" / "state.db"


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    ap = argparse.ArgumentParser(
        prog="crashcat",
        description="Group crash reports into issues, track them across weekly files, rank by impact.")
    ap.add_argument("files", nargs="*", type=Path, help="weekly report files to ingest, in order")
    ap.add_argument("--db", type=Path, default=None, help="state database (default: $CRASHCAT_DB or ~/.crashcat/state.db)")
    ap.add_argument("--reset", action="store_true", help="clear all state before starting")
    args = ap.parse_args(argv)
    args.db = args.db or default_db()
    return args


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    from .engine import Engine
    from .tui.app import CrashcatApp

    engine = Engine(args.db)
    try:
        if args.reset:
            engine.reset()
        CrashcatApp(engine, args.files).run()
    finally:
        engine.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
