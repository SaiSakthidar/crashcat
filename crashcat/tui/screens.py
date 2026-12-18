"""Screens of the crashcat app."""
from __future__ import annotations

from pathlib import Path

from rich.text import Text
from textual import work
from textual.app import ComposeResult
from textual.binding import Binding
from textual.screen import Screen
from textual.widgets import DataTable, Footer, Input, LoadingIndicator, Static

from ..engine import AlreadyIngested, Engine, FileSummary
from ..ranking import RankedIssue
from .modals import ConfirmResetModal, IngestModal, InvalidListModal
from .widgets import plural, releases_label, sparkline, status_badge

SORTS = ["impact", "users", "reports", "last seen"]
TITLE_WIDTH = 64


class IssuesScreen(Screen):
    BINDINGS = [
        Binding("i", "ingest", "Ingest"),
        Binding("slash", "filter", "Filter"),
        Binding("s", "sort", "Sort"),
        Binding("v", "invalid", "Invalid"),
        Binding("R", "reset", "Reset"),
        Binding("escape", "clear_filter", "Clear filter", show=False),
        Binding("question_mark", "app.help", "Help"),
        Binding("q", "app.quit", "Quit"),
    ]

    def __init__(self, engine: Engine) -> None:
        super().__init__()
        self.engine = engine
        self.sort_index = 0
        self.busy = False
        self._issues: list[RankedIssue] = []

    # --- layout -------------------------------------------------------------
    def compose(self) -> ComposeResult:
        yield Static(id="topbar")
        yield Static(id="summary")
        yield Input(placeholder="filter by title or ID…", id="filter")
        yield DataTable(id="issues", cursor_type="row", zebra_stripes=True)
        yield LoadingIndicator(id="loading")
        yield Static(id="status")
        yield Footer()

    def on_mount(self) -> None:
        table = self.query_one("#issues", DataTable)
        table.add_columns("#", "ID", "Status", "Title", "This wk", "Users", "Reports", "Trend", "Releases", "Last seen")
        self.refresh_all()
        table.focus()
        files = self.engine.files()
        if files:
            self.show_summary_row(files[-1])

    # --- rendering ----------------------------------------------------------
    def refresh_all(self) -> None:
        self._issues = self.engine.issues()
        self.render_topbar()
        self.render_table()

    def render_topbar(self) -> None:
        files = self.engine.files()
        where = f"file {len(files)} · {files[-1].name}" if files else "no files yet — press [b]i[/] to ingest"
        app_pkg = self.engine.app_package() or "—"
        self.query_one("#topbar", Static).update(Text.from_markup(
            f"[b #ff6b35]crashcat[/]  {where}  [dim]· app[/] {app_pkg}  "
            f"[dim]· {len(self._issues)} issues · sort:[/] {SORTS[self.sort_index]}"))

    def _sorted(self) -> list[RankedIssue]:
        key = SORTS[self.sort_index]
        if key == "impact":
            return list(self._issues)
        if key == "users":
            return sorted(self._issues, key=lambda r: (-r.users, r.id))
        if key == "reports":
            return sorted(self._issues, key=lambda r: (-r.reports, r.id))
        return sorted(self._issues, key=lambda r: (r.last_seen, r.id), reverse=True)

    def render_table(self) -> None:
        table = self.query_one("#issues", DataTable)
        needle = self.query_one("#filter", Input).value.strip().lower()
        table.clear()
        for rank, r in enumerate(self._sorted(), 1):
            if needle and needle not in r.title.lower() and needle not in r.id.lower():
                continue
            title = r.title if len(r.title) <= TITLE_WIDTH else r.title[:TITLE_WIDTH - 1] + "…"
            cell = Text(title)
            if r.regression:
                cell.append("  ⚠ regression", style="bold #f87171")
            if r.likely_fixed:
                cell.append("  ✓ likely fixed", style="#60a5fa")
            week_users = r.latest_users_crash + r.latest_users_caught
            table.add_row(str(rank), Text(r.id, style="bold"), status_badge(r.status), cell,
                          Text(f"{week_users:,}", style="bold #ff6b35" if week_users else "dim"), f"{r.users:,}", f"{r.reports:,}", sparkline([n for _, n, _ in r.per_file]),
                          releases_label(r.releases), f"{r.last_seen:%Y-%m-%d %H:%M}", key=r.id)

    def show_summary(self, s: FileSummary) -> None:
        self._summary_text(s.file_seq, s.name, s.added, s.duplicates, s.invalid, len(s.new_issue_ids), s.events)

    def show_summary_row(self, f) -> None:
        self._summary_text(f.seq, f.name, f.added, f.duplicates, f.invalid, None, [])

    def _summary_text(self, seq, name, added, dups, invalid, new, events) -> None:
        t = Text.from_markup(f"[b]File {seq}[/] · {name} — ")
        t.append(f"{added:,} added", style="bold #4ade80")
        t.append(" · ")
        t.append(plural(dups, "duplicate"), style="#fbbf24")
        t.append(" · ")
        t.append(f"{invalid:,} invalid", style="#f87171")
        if new is not None:
            t.append(f" · {plural(new, 'new issue')}")
        for ev in events[:3]:
            t.append(f"\n  ↪ {ev}", style="#e879f9")
        self.query_one("#summary", Static).update(t)

    def set_status(self, message: str, error: bool = False) -> None:
        self.query_one("#status", Static).update(Text(message, style="bold #f87171" if error else "dim"))
        if error:
            self.notify(message, severity="error")

    # --- ingest -------------------------------------------------------------
    def ingest_paths(self, paths: list[Path]) -> None:
        self.busy = True
        self.query_one("#loading").display = True
        self._ingest_worker(paths)

    @work(thread=True, exclusive=True)
    def _ingest_worker(self, paths: list[Path]) -> None:
        for p in paths:
            self.app.call_from_thread(self.set_status, f"Ingesting {p}…")
            try:
                summary = self.engine.ingest(p)
            except AlreadyIngested as e:
                self.app.call_from_thread(self.set_status, f"Skipped: {e}", True)
                continue
            except FileNotFoundError:
                self.app.call_from_thread(self.set_status, f"File not found: {p}", True)
                continue
            except IsADirectoryError:
                self.app.call_from_thread(self.set_status, f"That is a directory, not a file: {p}", True)
                continue
            except OSError as e:
                self.app.call_from_thread(self.set_status, f"Cannot read {p}: {e.strerror or e}", True)
                continue
            self.app.call_from_thread(self._after_ingest, summary)
        self.app.call_from_thread(self._done)

    def _after_ingest(self, summary: FileSummary) -> None:
        self.refresh_all()
        self.show_summary(summary)
        self.set_status(f"Ingested {summary.name}")

    def _done(self) -> None:
        self.busy = False
        self.query_one("#loading").display = False

    # --- actions ------------------------------------------------------------
    def action_ingest(self) -> None:
        if self.busy:
            return

        def done(path: str | None) -> None:
            if path:
                self.ingest_paths([Path(path).expanduser()])
        self.app.push_screen(IngestModal(), done)

    def action_reset(self) -> None:
        if self.busy:
            return

        def done(confirmed: bool | None) -> None:
            if confirmed:
                self.engine.reset()
                self.refresh_all()
                self.query_one("#summary", Static).update("")
                self.set_status("State cleared. Ingest a file to start again.")
        self.app.push_screen(ConfirmResetModal(), done)

    def action_filter(self) -> None:
        f = self.query_one("#filter", Input)
        f.display = True
        f.focus()

    def action_clear_filter(self) -> None:
        f = self.query_one("#filter", Input)
        f.value = ""
        f.display = False
        self.query_one("#issues").focus()

    def on_input_changed(self, event: Input.Changed) -> None:
        if event.input.id == "filter":
            self.render_table()

    def on_input_submitted(self, event: Input.Submitted) -> None:
        if event.input.id == "filter":
            self.query_one("#issues").focus()

    def action_sort(self) -> None:
        self.sort_index = (self.sort_index + 1) % len(SORTS)
        self.render_topbar()
        self.render_table()

    def action_invalid(self) -> None:
        files = self.engine.files()
        if not files:
            self.set_status("No file ingested yet.")
            return
        self.app.push_screen(InvalidListModal(files[-1].name, self.engine.invalid(files[-1].seq)))
