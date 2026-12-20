# crashcat

A terminal app that turns a week of crash reports into a short, ranked list of issues.

`crashcat` reads weekly crash report files and groups thousands of reports into the few dozen
bugs behind them. Each issue keeps the same ID from week to week and gets a status after every
file (`new`, `ongoing`, `back` or `quiet`). Issues are ranked by how many people they hurt
right now. It runs full screen in your terminal and is built with
[Textual](https://textual.textualize.io).

<p align="center">
  <img src="docs/img/issues.png" alt="The issue list after ingesting week 2: a file summary with 6,275 reports added, 71 duplicates and 19 invalid, two rename events, and 40 issues ranked by users affected this week" width="100%">
</p>

| | |
|---|---|
| Grouping accuracy | Pairwise F1 **1.000** on the 500 labelled reports (37 of 37 issues) |
| Robustness | F1 at least 0.99 with the app's package renamed to `com.acme`, `org.…` or `app.dw` |
| Code that moves | Shifted line numbers keep their issue 100% of the time; renamed crash sites 94.7% when a caller frame gives context |
| Speed | About 1 second per weekly file of 6,300 reports |
| Tests | 186, passing on Python 3.10 and 3.14 |

The reasoning behind these choices is in [DESIGN.md](DESIGN.md). The measurements are logged in
[docs/eval/2026-12-18-tuning.md](docs/eval/2026-12-18-tuning.md).

## Quick start

```sh
git clone <this-repo-url> crashcat && cd crashcat
python3 -m venv .venv && . .venv/bin/activate     # Windows: .venv\Scripts\activate
pip install .
scripts/fetch_data.sh                             # downloads the sample data into ./data
crashcat --reset data/reports-week1.txt
```

Then press `i` inside the app and ingest `data/reports-week2.txt`, then weeks 3 and 4.

## How it works

### Architecture

The app has three layers. The Textual UI only talks to the engine. The engine runs the grouping
pipeline when a file is ingested and answers queries afterwards. All state lives in one SQLite
file, so nothing is lost when you quit.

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

### What happens to one report

Every report goes through the same steps. Most reports never reach the similarity check: four
weeks of about 24,400 reports produce only 52 distinct signatures, and a signature that already belongs
to an issue joins it directly.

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

The signature ignores what changes between releases: line numbers, lambda suffixes such as `$1`,
and values inside messages (IDs, paths, numbers). The similarity score weighs frames by how rare
they are, so a shared helper like `BaseFragment.getBinding` counts for little and the caller
that identifies the bug counts for a lot. [DESIGN.md](DESIGN.md) explains each rule and the
evidence for it.

### Issue status after each file

```mermaid
stateDiagram-v2
    direction LR
    [*] --> new: first reports
    new --> ongoing: reports in the next file
    new --> quiet: none in the next file
    ongoing --> ongoing: reports again
    ongoing --> quiet: none this file
    quiet --> back: reports return
    quiet --> quiet: still none
    back --> ongoing: reports in the next file
    back --> quiet: none this file
```

Counts, users, releases and first/last timestamps are cumulative across all files. The status
always reflects the latest file.

## What you see

**Issue detail.** Press `Enter` on an issue. The detail view shows why the issue is ranked where it
is, its cumulative numbers, reports in each file by name, an identity history and an example stack trace
with the app's own frames highlighted. This issue absorbed a real rename in release 4.3.0:
`DraftStore.autosave` became `DraftRepository.persistDraft`.

<p align="center">
  <img src="docs/img/detail.png" alt="Detail view of ISS-0006: 262 users this week, 500 reports, 469 users, releases 4.1.0 to 4.3.0, an identity history entry saying it picked up DraftRepository.persistDraft first seen in 4.3.0, and the example stack trace" width="100%">
</p>

**Explain.** In an issue's report list, mark two reports with `Space` and press `e`. The app shows
the score it computed for them, frame by frame. Here the renamed frame earns partial credit,
and the unchanged caller below it earns full credit.

<p align="center">
  <img src="docs/img/explain.png" alt="Explain view comparing a DraftStore report with a DraftRepository report: FrameSim 0.725, MsgSim 1.000, total 0.808 against a threshold of 0.75, verdict same issue" width="100%">
</p>

## Install

You need Python 3.10 or newer (tested with 3.10, 3.12 and 3.14) and a terminal at least 80×24.
Any modern terminal works: Linux, macOS or Windows Terminal. The project was developed and
tested on Ubuntu 24.04 LTS (Linux x86_64).

```sh
git clone <this-repo-url> crashcat && cd crashcat
python3 -m venv .venv
. .venv/bin/activate            # Windows: .venv\Scripts\activate
pip install .
```

This installs a single runtime dependency (`textual`) and the `crashcat` command.

To get the sample data, run `scripts/fetch_data.sh`, which downloads the assignment ZIP into
`./data`. You can also unzip `sample-data.zip` yourself and put the `.txt` files in `./data`.

## Run on the weekly files, in order

### One file at a time

This is the best way to watch statuses change between weeks.

```sh
crashcat --reset data/reports-week1.txt    # clean state, then week 1
```

Inside the app, press `i`, type `data/reports-week2.txt` (`→` accepts the path suggestion) and
press `Enter`. Repeat for weeks 3 and 4. After each file the app shows the file summary
(reports added, duplicates, invalid) and the ranked issue list with each issue's new status.
Press `v` to see the invalid reports and why each was rejected, and `f` to see every file ingested so far.

State is saved, so you can quit and pick up where you left off:

```sh
crashcat data/reports-week2.txt            # no --reset: continues after week 1
```

### All files at once

The files are ingested in the order given.

```sh
crashcat --reset data/reports-week1.txt data/reports-week2.txt data/reports-week3.txt data/reports-week4.txt
```

### Reset and other datasets

Press `R` in the app (it asks first) or start with `--reset`. Issue IDs restart at `ISS-0001`.

Any file in the same report format works, and nothing is specific to the sample app: the app's
package is detected from the data. `crashcat --reset their-week1.txt` starts fresh on another
dataset.

State lives in `~/.crashcat/state.db`. Use `--db PATH` or the `CRASHCAT_DB` environment variable
to keep separate states.

## Keys

| Screen | Key | Action |
|---|---|---|
| Issue list | `↑` `↓` `Enter` | Move, open an issue |
| | `i` | Ingest a file |
| | `/` | Filter by title or ID (`Esc` clears) |
| | `s` | Cycle sort: impact, users, reports, last seen |
| | `v` | Invalid reports in the last file, with reasons |
| | `f` | Every ingested file in order, with its added, duplicate and invalid counts |
| | `R` | Reset all state |
| | `?` `q` | Help, quit |
| Issue detail | `r` | All reports of the issue |
| Reports | `Enter` | Raw report |
| | `Space` then `e` | Mark two reports and explain whether they match |
| Anywhere | `Esc` | Back |

In the issue list, **This wk** is the number of distinct users affected in the latest file, and it
drives the ranking. **Users** and **Reports** are cumulative. **Trend** shows reports per file.
Two flags can appear after a title: `⚠ regression` means the issue came back and is seen on the
newest release, and `✓ likely fixed` means it is absent from the newest release even though that release
already carries at least 30% of reports.

## Tests and evaluation

```sh
pip install '.[dev]'
pytest                                                                    # 186 tests, about 20 s
python -m crashcat.eval tests/fixtures/labelled-sample.txt --half test    # grouping accuracy
python -m crashcat.eval tests/fixtures/labelled-sample.txt --sweep        # threshold sweep
```

| Area | What the tests check |
|---|---|
| Parser | Every kind of messy input found in the data, plus byte-order marks, binary files and timestamp variants |
| Grouping | Near-miss pairs stay apart, known multi-shape issues merge, results don't depend on file order |
| Mutations | Real reports with shifted lines, renamed frames, extra wrapper exceptions and new message values |
| Other apps | The labelled sample re-run under four different package names |
| Lifecycle | The status example from the assignment, persistence across restarts, rollback on failure |
| UI | Every screen through Textual's test pilot, at 80×24, with markup-like characters in the data |

`test_week_files_end_to_end` also runs when `./data` holds the weekly files.

## Assumptions

- A valid report has the header ID, `time`, `release`, `device`, `crashed` and a JVM-style stack
  trace (an exception line and at least one `at …` frame).
  - `time` must be ISO-8601. Values like `yesterday` or `2026-11-04T` are invalid. Offsets such as
    `+05:30` or `+0530` are converted to UTC, and any number of fractional-second digits is accepted.
  - Any non-empty `release` is accepted (`4`, `4.3`). `crashed` accepts yes/no and true/false.
  - `user` is optional. A report without one counts towards reports, not users.
  - Unknown `key: value` header fields are ignored. A UTF-8 byte-order mark and CRLF or CR line
    endings are fine.
- Only a valid report can be a duplicate. An invalid report doesn't reserve its ID, so a later
  valid report with that ID is added.
- Ingesting the same file twice counts as a new file in which every report is a duplicate, so
  statuses advance. A binary file (zip, image, PDF) is rejected with an error and doesn't count.
- Only JVM traces (Java, Kotlin, Android) are supported. iOS, native and JavaScript traces are out
  of scope.
- Once a report joins an issue it stays there. Issues are never re-clustered afterwards, which keeps
  IDs stable.

## How AI tools were used

I built this with Claude Code (Anthropic) as a pair programmer.

- Claude profiled the dataset: the messy-input patterns, the issue pairs that are easy to confuse,
  and the `DraftStore` to `DraftRepository` rename across releases.
- We discussed the design together. The approaches considered, their trade-offs and the decisions
  are in `docs/superpowers/specs/`.
- The code was written test first, task by task, following the plan in `docs/superpowers/plans/`.
- Every grouping change was measured with the evaluation script before it was kept. The mutation
  tests caught a bug in our own tests and two real weaknesses, all fixed and documented. A
  separate review pass at the end found crash paths, which were fixed with a failing test first.
  The UI was checked through rendered screenshots.
- I decided the scope (a Textual-only interface, JVM-only traces) and approved the design.

## Project layout

```
crashcat/
  parser.py        tolerant report parser: Report or InvalidReport with a reason
  normalise.py     frame keys, app package detection, message masking
  templates.py     Drain-style message template miner
  signature.py     root cause, template and app frames → signature hash
  similarity.py    IDF-weighted frame and message similarity
  grouping.py      average-linkage assignment of new signatures to issues
  store.py         SQLite schema and transactions
  engine.py        ingest and queries, used by the UI
  lifecycle.py     statuses and cumulative stats
  ranking.py       impact score and the "why ranked here" line
  titles.py        readable issue titles
  eval.py          pairwise and B-cubed evaluation on labelled data
  tui/             Textual app: screens, modals, widgets, styles
tests/             pytest suite, with fixtures/labelled-sample.txt
docs/              design spec, implementation plan, tuning log, screenshots
scripts/           fetch_data.sh
```
