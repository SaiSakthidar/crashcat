"""The crashcat Textual application."""
from __future__ import annotations

from pathlib import Path

from textual.app import App
from textual.binding import Binding
from textual.theme import Theme

from ..engine import Engine
from .screens import IssuesScreen

THEME = Theme(
    name="crashcat",
    primary="#ff6b35",
    secondary="#60a5fa",
    accent="#ff6b35",
    warning="#fbbf24",
    error="#f87171",
    success="#4ade80",
    foreground="#e5e7eb",
    background="#0d1017",
    surface="#141923",
    panel="#1c2230",
    dark=True,
)


class CrashcatApp(App):
    CSS_PATH = "crashcat.tcss"
    TITLE = "crashcat"
    BINDINGS = [Binding("ctrl+c", "quit", "Quit", show=False)]

    def __init__(self, engine: Engine, files: list[Path] | None = None) -> None:
        super().__init__()
        self.engine = engine
        self._files = [Path(f) for f in files or []]

    def on_mount(self) -> None:
        self.register_theme(THEME)
        self.theme = "crashcat"
        screen = IssuesScreen(self.engine)
        self.push_screen(screen)
        if self._files:
            screen.call_after_refresh(screen.ingest_paths, self._files)

    def action_help(self) -> None:
        from .screens import HelpScreen  # added with the detail screens
        self.push_screen(HelpScreen())
