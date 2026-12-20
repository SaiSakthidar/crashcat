"""Screens of the crashcat app."""
from __future__ import annotations

from pathlib import Path

from rich.markup import escape
from rich.text import Text
from textual import work
from textual.app import ComposeResult
from textual.binding import Binding
from textual.screen import Screen
from textual.containers import VerticalScroll
from textual.widgets import DataTable, Footer, Input, LoadingIndicator, Static

from ..engine import Engine, FileSummary, NotATextFile
from ..ranking import RankedIssue
from .modals import ConfirmResetModal, FilesModal, IngestModal, InvalidListModal, RawTextModal
from .widgets import cell, plural, releases_label, sparkline, status_badge

SORTS = ["impact", "users", "reports", "last seen"]
TITLE_WIDTH = 64


class IssuesScreen(Screen):
    BINDINGS = [
        Binding("i", "ingest", "Ingest"),
        Binding("slash", "filter", "Filter"),
        Binding("s", "sort", "Sort"),
        Binding("v", "invalid", "Invalid"),
        Binding("f", "files", "Files"),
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
        where = f"file {len(files)} · {escape(files[-1].name)}" if files else "no files yet — press [b]i[/] to ingest"
        app_pkg = escape(self.engine.app_package() or "—")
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
            title_cell = Text(title)
            if r.regression:
                title_cell.append("  ⚠ regression", style="bold #f87171")
            if r.likely_fixed:
                title_cell.append("  ✓ likely fixed", style="#60a5fa")
            week_users = r.latest_users_crash + r.latest_users_caught
            table.add_row(str(rank), Text(r.id, style="bold"), status_badge(r.status), title_cell,
                          Text(f"{week_users:,}", style="bold #ff6b35" if week_users else "dim"), f"{r.users:,}", f"{r.reports:,}", sparkline([n for _, n, _ in r.per_file]),
                          cell(releases_label(r.releases)), cell(f"{r.last_seen:%Y-%m-%d %H:%M}"), key=r.id)

    def show_summary(self, s: FileSummary) -> None:
        self._summary_text(s.file_seq, s.name, s.added, s.duplicates, s.invalid, len(s.new_issue_ids), s.events)

    def show_summary_row(self, f) -> None:
        self._summary_text(f.seq, f.name, f.added, f.duplicates, f.invalid, None, [])

    def _summary_text(self, seq, name, added, dups, invalid, new, events) -> None:
        t = Text.assemble((f"File {seq}", "bold"), f" · {name} — ")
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
            self.notify(message, severity="error", markup=False)

    # --- ingest -------------------------------------------------------------
    def ingest_paths(self, paths: list[Path]) -> None:
        self.busy = True
        self.query_one("#loading").display = True
        self._ingest_worker(paths)

    @work(thread=True, exclusive=True)
    def _ingest_worker(self, paths: list[Path]) -> None:
        try:
            for p in paths:
                self._ingest_one(p)
        finally:
            self.app.call_from_thread(self._done)

    def _ingest_one(self, p: Path) -> None:
        self.app.call_from_thread(self.set_status, f"Ingesting {p}…")
        try:
            summary = self.engine.ingest(p)
        except FileNotFoundError:
            message = f"File not found: {p}"
        except IsADirectoryError:
            message = f"That is a directory, not a file: {p}"
        except OSError as e:
            message = f"Cannot read {p}: {e.strerror or e}"
        except NotATextFile as e:
            message = str(e)
        except Exception as e:  # never let a bad file or a locked database close the app
            message = f"Could not ingest {p.name}: {type(e).__name__}: {e}"
        else:
            self.app.call_from_thread(self._after_ingest, summary)
            return
        self.app.call_from_thread(self.set_status, message, True)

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
                try:
                    self.engine.reset()
                except Exception as e:
                    self.set_status(f"Reset failed: {type(e).__name__}: {e}", True)
                    return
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

    def on_data_table_row_selected(self, event: DataTable.RowSelected) -> None:
        if event.data_table.id == "issues":
            self.app.push_screen(IssueDetailScreen(self.engine, event.row_key.value))

    def action_invalid(self) -> None:
        files = self.engine.files()
        if not files:
            self.set_status("No file ingested yet.")
            return
        self.app.push_screen(InvalidListModal(files[-1].name, self.engine.invalid(files[-1].seq)))

    def action_files(self) -> None:
        files = self.engine.files()
        if not files:
            self.set_status("No file ingested yet.")
            return
        self.app.push_screen(FilesModal(files))


# --- issue detail -----------------------------------------------------------

def highlight_trace(trace: str, app_pkg: str | None) -> Text:
    out = Text()
    for line in trace.splitlines():
        stripped = line.strip()
        if stripped.startswith("at "):
            is_app = bool(app_pkg) and stripped[3:].startswith(app_pkg)
            out.append(line + "\n", style="bold #ff6b35" if is_app else "#6b7280")
        elif stripped.startswith("..."):
            out.append(line + "\n", style="#4b5563")
        else:
            out.append(line + "\n", style="bold #f87171")
    return out


class IssueDetailScreen(Screen):
    BINDINGS = [
        Binding("r", "reports", "All reports"),
        Binding("escape,backspace", "back", "Back"),
        Binding("question_mark", "app.help", "Help"),
        Binding("q", "app.quit", "Quit"),
    ]

    def __init__(self, engine: Engine, issue_id: str) -> None:
        super().__init__()
        self.engine, self.issue_id = engine, issue_id

    def compose(self) -> ComposeResult:
        with VerticalScroll(id="detail"):
            yield Static(id="detail-header")
            yield Static(id="why")
            yield Static(id="stats")
            yield Static(id="events")
            yield Static("Example stack trace", classes="section")
            yield Static(id="trace")
        yield Footer()

    def on_mount(self) -> None:
        d = self.engine.issue(self.issue_id)
        head = Text()
        head.append(f"{d.id}  ", style="bold")
        head.append_text(status_badge(d.status))
        if d.regression:
            head.append("  ⚠ regression", style="bold #f87171")
        if d.likely_fixed:
            head.append("  ✓ likely fixed in newest release", style="#60a5fa")
        head.append(f"\n{d.title}", style="bold #ff6b35")
        self.query_one("#detail-header", Static).update(head)
        self.query_one("#why", Static).update(Text(f"Why ranked here: {d.why}", style="italic"))
        crash_pct = round(100 * d.crashes / d.reports) if d.reports else 0
        names = {f.seq: f.name for f in self.engine.files()}
        rows = [
            ("Reports", f"{d.reports:,}  ({crash_pct}% crashed, rest caught)"),
            ("Users", f"{d.users:,}  (reports without a user ID count only as reports)"),
            ("First seen", f"{d.first_seen:%Y-%m-%d %H:%M:%S} UTC"),
            ("Last seen", f"{d.last_seen:%Y-%m-%d %H:%M:%S} UTC"),
            ("Releases", ", ".join(d.releases)),
            ("Per file", "  ·  ".join(f"#{seq} {names.get(seq, '?')}: {n:,}" for seq, n, _ in d.per_file)),
            ("Signatures", f"{len(d.signatures)} distinct trace shapes grouped"),
        ]
        stats = Text()
        for label, value in rows:
            stats.append(f"{label:<11}", style="bold #60a5fa")
            stats.append(f"{value}\n")
        self.query_one("#stats", Static).update(stats)
        ev = Text()
        if d.events:
            ev.append("Identity history\n", style="bold #e879f9")
            for e in d.events:
                ev.append(f"  ↪ {e}\n", style="#e879f9")
        self.query_one("#events", Static).update(ev)
        self.query_one("#trace", Static).update(highlight_trace(d.example_trace, self.engine.app_package()))

    def action_reports(self) -> None:
        self.app.push_screen(ReportsScreen(self.engine, self.issue_id))

    def action_back(self) -> None:
        self.app.pop_screen()


# --- reports of an issue ----------------------------------------------------

PAGE = 200


class ReportsScreen(Screen):
    BINDINGS = [
        Binding("space", "mark", "Mark"),
        Binding("e", "explain", "Explain 2 marked"),
        Binding("escape,backspace", "back", "Back"),
        Binding("q", "app.quit", "Quit"),
    ]

    def __init__(self, engine: Engine, issue_id: str) -> None:
        super().__init__()
        self.engine, self.issue_id = engine, issue_id
        self.loaded = 0
        self.total = 0
        self.marked: list[str] = []

    def compose(self) -> ComposeResult:
        yield Static(id="reports-header")
        yield DataTable(id="reports", cursor_type="row", zebra_stripes=True)
        yield Static(id="status")
        yield Footer()

    def on_mount(self) -> None:
        t = self.query_one("#reports", DataTable)
        t.add_column(" ", key="mark")
        t.add_columns("Report", "Time (UTC)", "Release", "User", "Device", "Crashed")
        self.total = self.engine.report_count(self.issue_id)
        self.load_more()
        t.focus()

    def load_more(self) -> None:
        t = self.query_one("#reports", DataTable)
        for r in self.engine.reports(self.issue_id, offset=self.loaded, limit=PAGE):
            t.add_row(" ", cell(r.id), cell(f"{r.time:%Y-%m-%d %H:%M:%S}"), cell(r.release),
                      cell(r.user) if r.user else Text("anonymous", style="dim"), cell(r.device), Text("yes", style="#f87171") if r.crashed else Text("caught", style="#fbbf24"),
                      key=r.id)
            self.loaded += 1
        self.query_one("#reports-header", Static).update(Text.from_markup(
            f"[b #ff6b35]{escape(self.issue_id)}[/] · {self.total:,} reports · showing {self.loaded:,}"
            "  [dim]· Enter view raw · Space mark · e explain[/]"))

    def on_data_table_row_highlighted(self, event: DataTable.RowHighlighted) -> None:
        if event.cursor_row >= self.loaded - 5 and self.loaded < self.total:
            self.load_more()

    def on_data_table_row_selected(self, event: DataTable.RowSelected) -> None:
        rid = event.row_key.value
        self.app.push_screen(RawTextModal(f"Report {rid}", self.engine.raw_report(rid) or ""))

    def action_mark(self) -> None:
        t = self.query_one("#reports", DataTable)
        if not t.row_count:
            return
        rid = t.coordinate_to_cell_key((t.cursor_row, 0)).row_key.value
        if rid in self.marked:
            self.marked.remove(rid)
            t.update_cell(rid, "mark", " ")
        else:
            if len(self.marked) == 2:
                old = self.marked.pop(0)
                t.update_cell(old, "mark", " ")
            self.marked.append(rid)
            t.update_cell(rid, "mark", Text("●", style="bold #ff6b35"))

    def action_explain(self) -> None:
        if len(self.marked) != 2:
            self.query_one("#status", Static).update(
                Text("Mark two reports with Space, then press e. (Tip: compare with a report of another issue via its ID.)", style="dim"))
            return
        self.app.push_screen(ExplainScreen(self.engine, *self.marked))

    def action_back(self) -> None:
        self.app.pop_screen()


# --- explain ----------------------------------------------------------------

class ExplainScreen(Screen):
    BINDINGS = [Binding("escape,backspace", "back", "Back"), Binding("q", "app.quit", "Quit")]

    def __init__(self, engine: Engine, report_a: str, report_b: str) -> None:
        super().__init__()
        self.engine, self.a, self.b = engine, report_a, report_b

    def compose(self) -> ComposeResult:
        yield Static(id="explain-summary")
        yield DataTable(id="contributions", cursor_type="row", zebra_stripes=True)
        yield Footer()

    def on_mount(self) -> None:
        x = self.engine.explain(self.a, self.b)
        tau = self.engine.params.tau
        ia, ib = self.engine.issue_of(self.a), self.engine.issue_of(self.b)
        verdict = "same issue" if x.gate and x.total >= tau else "different issues"
        t = Text()
        t.append(f"Explain {self.a} vs {self.b}\n", style="bold #ff6b35")
        if not x.gate:
            t.append("Different root exception types → never grouped.\n", style="#f87171")
        t.append(f"FrameSim {x.frame_sim:.3f} × {self.engine.params.w_frame}  +  "
                 f"MsgSim {x.msg_sim:.3f} × {self.engine.params.w_msg}  =  total {x.total:.3f}   vs τ {tau}\n")
        t.append(f"Verdict on their own: {verdict}", style="bold #4ade80" if verdict == "same issue" else "bold #f87171")
        t.append(f"   ·   currently in {ia} and {ib}", style="dim")
        t.append("\n(Issues compare a new signature with the average of all their members, so grouping can differ"
                 " from this pairwise verdict.)", style="dim")
        self.query_one("#explain-summary", Static).update(t)
        table = self.query_one("#contributions", DataTable)
        table.add_columns(cell(f"Frame in {self.a}"), cell(f"Best match in {self.b}"), "Match", "Weight")
        total_w = sum(w for *_, w in x.contributions) or 1.0
        for fa, fb, match, w in x.contributions:
            kind = ("exact", "#4ade80") if match == 1.0 else (("partial", "#fbbf24") if match > 0 else ("none", "#f87171"))
            table.add_row(cell(fa), cell(fb) if match > 0 else Text("— no match", style="dim"),
                          Text(f"{kind[0]} {match:.1f}", style=kind[1]), f"{100 * w / total_w:.0f}%")

    def action_back(self) -> None:
        self.app.pop_screen()


# --- help -------------------------------------------------------------------

HELP = """[b #ff6b35]crashcat[/] groups crash reports into issues, tracks them across weekly files and ranks them.

[b]Issue list[/]
  i  ingest a file        /  filter         s  cycle sort (impact, users, reports, last seen)
  v  invalid reports      f  ingested files  R  reset all state   Enter  open issue   q  quit

[b]Issue detail[/]   r  all reports    Esc  back
[b]Reports[/]        Enter  raw report   Space  mark   e  explain two marked reports   Esc  back

[b]Status[/]
  [bold #4ade80]✚ new[/]      reports in this file, none earlier
  [bold #fbbf24]● ongoing[/]  reports in this file and the previous one
  [bold #e879f9]↻ back[/]     reports in this file and an earlier one, not the previous
  [#6b7280]○ quiet[/]    no reports in this file

[b]Ranking[/]  distinct users this week (caught errors × 0.3, anonymous reports × 0.5),
  × week-on-week trend, halved when the issue looks fixed in the newest release.
"""


class HelpScreen(Screen):
    BINDINGS = [Binding("escape,q,question_mark", "back", "Back")]

    def compose(self) -> ComposeResult:
        yield Static(Text.from_markup(HELP), id="help")
        yield Footer()

    def action_back(self) -> None:
        self.app.pop_screen()
