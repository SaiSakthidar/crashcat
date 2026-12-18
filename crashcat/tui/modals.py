"""Modal dialogs: ingest a file, confirm reset, view raw text, list invalid reports."""
from __future__ import annotations

import glob
import os

from rich.text import Text
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.suggester import Suggester
from textual.widgets import DataTable, Input, Label, Static


class PathSuggester(Suggester):
    """Completes file system paths as you type."""

    def __init__(self) -> None:
        super().__init__(use_cache=False, case_sensitive=True)

    async def get_suggestion(self, value: str) -> str | None:
        if not value:
            return None
        matches = sorted(glob.glob(os.path.expanduser(value) + "*"))
        if not matches:
            return None
        m = matches[0]
        if os.path.isdir(m):
            m += os.sep
        return value + m[len(os.path.expanduser(value)):]


class IngestModal(ModalScreen[str | None]):
    BINDINGS = [Binding("escape", "cancel", "Cancel")]

    def compose(self) -> ComposeResult:
        with Vertical(id="dialog"):
            yield Label("Ingest a weekly report file", classes="dialog-title")
            yield Input(placeholder="path/to/reports-week1.txt", id="path", suggester=PathSuggester())
            yield Label("[dim]→ accepts suggestion · Enter ingest · Esc cancel[/]", markup=True)

    def on_input_submitted(self, event: Input.Submitted) -> None:
        self.dismiss(event.value.strip() or None)

    def action_cancel(self) -> None:
        self.dismiss(None)


class ConfirmResetModal(ModalScreen[bool]):
    BINDINGS = [Binding("y", "yes", "Yes"), Binding("n,escape", "no", "No")]

    def compose(self) -> ComposeResult:
        with Vertical(id="dialog"):
            yield Label("Reset everything?", classes="dialog-title")
            yield Label("All issues, reports and history are deleted. Issue IDs restart at ISS-0001.")
            yield Label("[b]y[/] reset · [b]n[/] cancel", markup=True)

    def action_yes(self) -> None:
        self.dismiss(True)

    def action_no(self) -> None:
        self.dismiss(False)


class RawTextModal(ModalScreen[None]):
    BINDINGS = [Binding("escape,q", "close", "Close")]

    def __init__(self, title: str, text: str) -> None:
        super().__init__()
        self._title, self._text = title, text

    def compose(self) -> ComposeResult:
        with Vertical(id="dialog", classes="wide"):
            yield Label(Text(self._title), classes="dialog-title")
            with VerticalScroll():
                yield Static(self._text, markup=False, id="raw")

    def action_close(self) -> None:
        self.dismiss(None)


class InvalidListModal(ModalScreen[None]):
    BINDINGS = [Binding("escape,q", "close", "Close")]

    def __init__(self, file_name: str, rows: list[tuple[str | None, str]]) -> None:
        super().__init__()
        self._file, self._rows = file_name, rows

    def compose(self) -> ComposeResult:
        with Vertical(id="dialog", classes="wide"):
            yield Label(Text(f"Invalid reports in {self._file} ({len(self._rows)})"), classes="dialog-title")
            yield DataTable(id="invalid", cursor_type="row", zebra_stripes=True)

    def on_mount(self) -> None:
        t = self.query_one(DataTable)
        t.add_columns("Report ID", "Reason")
        for rid, reason in self._rows:
            t.add_row(Text(rid or "—"), Text(reason))

    def action_close(self) -> None:
        self.dismiss(None)
