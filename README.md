# crashcat

A terminal app that groups weekly crash reports into issues, tracks each issue across files with
a stable ID and a status (`new`, `ongoing`, `back`, `quiet`), and ranks issues by how many people
they hurt right now. Built with [Textual](https://textual.textualize.io).

<p align="center">
  <img src="docs/img/issues.png" alt="The issue list after ingesting week 2: a file summary with 6,275 reports added, 71 duplicates and 19 invalid, two rename events, and 40 issues ranked by users affected this week" width="100%">
</p>

| | |
|---|---|
| Grouping accuracy | Pairwise F1 **1.000** on the 500 labelled reports (37 of 37 issues) |
| Other apps | F1 at least 0.99 with the package renamed to `com.acme`, `org.…` or `app.dw` |
| Code that moves | Shifted line numbers keep their issue 100% of the time; renamed crash sites 94.7% when a caller frame gives context |
| Speed | About 1 second per weekly file of 6,300 reports |

Why it works this way, with the evidence: [DESIGN.md](DESIGN.md).

## Install and run

Needs Python 3.10 or newer and a terminal of at least 80×24. Developed and tested on Ubuntu 24.04
LTS (Linux x86_64); it also runs on macOS and Windows.

```sh
git clone <this-repo-url> crashcat && cd crashcat
python3 -m venv .venv && . .venv/bin/activate     # Windows: .venv\Scripts\activate
pip install .
scripts/fetch_data.sh                             # sample data into ./data (or unzip it there yourself)
```

Process the weekly files in order:

```sh
crashcat --reset data/reports-week1.txt
```

Then, inside the app, press `i` and enter `data/reports-week2.txt`, then weeks 3 and 4. After
each file you see the summary (added, duplicates, invalid) and every issue's new status. To
ingest several files in one go, pass them in order: `crashcat --reset data/reports-week{1,2,3,4}.txt`.

State is saved in `~/.crashcat/state.db`, so running `crashcat` again continues where you left
off. `--reset` or `R` in the app clears it. Any file in the same report format works; the app's
package is detected from the data. Use `--db PATH` to keep separate states.

## Keys

| Screen | Key | Action |
|---|---|---|
| Issue list | `Enter` | Open the selected issue |
| | `i` · `f` · `v` | Ingest a file · list ingested files · invalid reports in the last file |
| | `/` · `s` | Filter by title or ID · cycle sort (impact, users, reports, last seen) |
| | `R` · `?` · `q` | Reset · help · quit |
| Issue detail | `r` | All reports of the issue (`Enter` shows one raw) |
| Reports | `Space` then `e` | Mark two reports and explain whether they match |
| Anywhere | `Esc` | Back |

**This wk** is distinct users hit in the latest file and drives the ranking. **Users** and
**Reports** are cumulative.

<details>
<summary>Screenshots of the issue detail and explain views</summary>

<img src="docs/img/detail.png" alt="Detail view of ISS-0006 with its rank reason, cumulative stats, per-file counts, the DraftRepository rename in its identity history, and an example stack trace" width="100%">

<img src="docs/img/explain.png" alt="Explain view: a DraftStore report and a DraftRepository report score 0.808 against a threshold of 0.75, so they are the same issue" width="100%">

</details>

## How it works

The Textual UI talks only to the engine. The engine runs the grouping pipeline on ingest, in one
SQLite transaction per file, and computes statuses and rankings when the UI asks.

```mermaid
flowchart TB
    user(["Developer at the terminal"])

    subgraph ui["Textual UI · crashcat/tui"]
        direction LR
        list["Issue list<br/>ranked, filterable"]
        detail["Issue detail<br/>stats, history, trace"]
        reports["Reports<br/>every report, raw text"]
        explain["Explain<br/>why two reports match"]
        list ~~~ detail ~~~ reports ~~~ explain
    end

    subgraph engine["Engine · crashcat/engine.py"]
        direction LR
        ingest["ingest(file)"]
        queries["issues() · issue(id)<br/>reports(id) · explain(a, b)"]
    end

    subgraph pipeline["Grouping pipeline"]
        direction LR
        parser["parser"] --> normalise["normalise"] --> templates["templates"] --> signature["signature"] --> grouping["grouping<br/>+ similarity"]
    end

    subgraph views["Computed on query"]
        direction LR
        lifecycle["lifecycle<br/>status, stats"] --> ranking["ranking<br/>impact score"] --> titles["titles"]
    end

    db[("SQLite · ~/.crashcat/state.db<br/>files · reports · issues<br/>signatures · events")]

    user --> ui
    ui -- "worker thread" --> ingest
    ui --> queries
    ingest --> pipeline
    pipeline -- "one transaction per file" --> db
    queries --> views
    views --> db
```

Each report is checked, deduplicated and reduced to a signature that ignores what changes between
releases (line numbers, `$1` lambda suffixes, IDs and numbers in messages). Most reports join an
issue by exact signature; only new trace shapes reach the similarity check.

```mermaid
flowchart LR
    raw["Raw block<br/>=== report r_166d8905 ==="] --> valid{"Valid?<br/>header, time, release,<br/>device, crashed, trace"}
    valid -- no --> invalid["Counted as invalid<br/>with a reason"]
    valid -- yes --> dup{"ID seen<br/>before?"}
    dup -- yes --> duplicate["Counted as<br/>duplicate"]
    dup -- no --> sig["Signature<br/>root cause type<br/>+ message template<br/>+ up to 5 app frames"]
    sig --> known{"Signature<br/>already owned?"}
    known -- yes --> same["Joins that issue"]
    known -- no --> score{"Best average score<br/>against an issue ≥ 0.75?"}
    score -- yes --> join["Joins it, and the issue<br/>records the new frame"]
    score -- no --> new["Opens a new issue<br/>ISS-00NN"]
```

## Tests

```sh
pip install '.[dev]'
pytest                                                                    # 190 tests, about 20 s
python -m crashcat.eval tests/fixtures/labelled-sample.txt --half test    # grouping accuracy
```

The tests cover messy input, near-miss issue pairs, mutated real reports (shifted lines, renames,
wrappers), other package names, the status example from the assignment, restarts, and every UI
screen at 80×24.

## Assumptions

- A valid report has the header ID, `time` (ISO-8601, converted to UTC), `release`, `device`,
  `crashed` (yes/no or true/false) and a JVM stack trace. `user` is optional; reports without one
  count towards reports, not users. Unknown header fields are ignored.
- Only a valid report can be a duplicate, so an invalid report doesn't reserve its ID.
- Ingesting the same file again counts as a new file of duplicates, so statuses advance. Binary
  files are rejected.
- Only JVM traces (Java, Kotlin, Android) are supported.
- Reports never move between issues once assigned, which keeps IDs stable.

## How AI tools were used

I built this with Claude Code as a pair programmer. Claude profiled the dataset, and we worked out
the design together (`docs/superpowers/specs/`). The code was written test first from a task plan
(`docs/superpowers/plans/`). Every grouping change was measured with the evaluation script before
it was kept, and a separate review pass at the end found crash paths that were fixed test first.
I chose the scope (Textual-only interface, JVM-only traces) and approved the design.
