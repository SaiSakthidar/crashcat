# crashcat: crash report categoriser

`crashcat` reads weekly crash report files, groups the reports into **issues**, tracks
those issues across files with stable IDs and statuses (`new` / `ongoing` / `back` /
`quiet`), and ranks them by **how many people they hurt right now**. It's a
full-screen terminal app built with [Textual](https://textual.textualize.io).

- How the grouping, ranking and identity decisions were made: [DESIGN.md](DESIGN.md)
- Grouping accuracy measurements: [docs/eval/2026-12-18-tuning.md](docs/eval/2026-12-18-tuning.md)

## Requirements

- Python **3.10 or newer**. Tested with 3.10, 3.12 and 3.14.
- A terminal at least 80×24. Any modern terminal works (Linux, macOS, Windows Terminal).
- Developed and tested on **Ubuntu 24.04 LTS (Linux x86_64)**.

## Install

```sh
git clone <this-repo-url> crashcat && cd crashcat
python3 -m venv .venv
. .venv/bin/activate            # Windows: .venv\Scripts\activate
pip install .
```

This installs one runtime dependency (`textual`) and a `crashcat` command.

## Get the sample data

```sh
scripts/fetch_data.sh           # downloads the assignment ZIP into ./data
```

Or unzip `sample-data.zip` yourself and put the `.txt` files in `./data`.

## Run on the weekly files, in order

**Option A: one file at a time.** This shows statuses changing between weeks.

```sh
crashcat --reset data/reports-week1.txt    # start from a clean state with week 1
```

Inside the app, press `i`, type `data/reports-week2.txt` (→ accepts the path suggestion) and
press Enter. Repeat for weeks 3 and 4. After each file the app shows:

- the file summary: reports added, duplicates, invalid (press `v` for the invalid ones and why)
- the ranked issue list, with each issue's status after that file

State is saved in SQLite, so quitting and relaunching continues where you left off:

```sh
crashcat data/reports-week2.txt            # no --reset: continues from week 1
```

**Option B: all at once.** The files are ingested in the order given.

```sh
crashcat --reset data/reports-week1.txt data/reports-week2.txt data/reports-week3.txt data/reports-week4.txt
```

**Reset:** press `R` in the app (asks for confirmation) or start with `--reset`.
Issue IDs restart at `ISS-0001`.

**Other datasets:** any files in the same report format work. `crashcat --reset their-week1.txt`
starts fresh. Nothing is specific to the sample app: the app's package is detected from
the data.

State lives in `~/.crashcat/state.db` by default. Use `--db PATH` or the
`CRASHCAT_DB` environment variable to keep separate states.

## Using the app

| Where | Key | Action |
|---|---|---|
| Issue list | `↑` `↓` `Enter` | move, open issue details |
| | `i` | ingest a file |
| | `/` | filter by title or ID (`Esc` clears) |
| | `s` | cycle sort: impact → users → reports → last seen |
| | `v` | invalid reports in the last file, with reasons |
| | `R` | reset all state |
| | `?` / `q` | help / quit |
| Issue detail | `r` | all reports of the issue |
| Reports | `Enter` | raw report |
| | `Space`, `e` | mark two reports, explain why they are (not) the same issue |
| Anywhere | `Esc` | back |

**Columns in the issue list:**
- **This wk:** distinct users affected in the latest file. This drives the ranking.
- **Users / Reports:** cumulative across all files.
- **Trend:** reports per file.
- **Flags:** `⚠ regression` (back, and seen on the newest release) and `✓ likely fixed`
  (absent from the newest release although most users run it).

Each issue's detail view shows:
- its ID, title, status and "why ranked here" line
- cumulative report and user counts, first and last report, and affected releases
- per-file counts, and the identity history (for example, "picked up
  `DraftRepository.persistDraft` (first seen in 4.3.0)" when renamed code joins an issue)
- an example stack trace with the app's own frames highlighted

## Tests and evaluation

```sh
pip install '.[dev]'
pytest                                                     # ~170 tests, ~20 s
python -m crashcat.eval tests/fixtures/labelled-sample.txt --half test   # grouping accuracy
python -m crashcat.eval tests/fixtures/labelled-sample.txt --sweep       # threshold sweep
```

The test suite covers:
- **Parser:** every kind of messy input found in the data.
- **Grouping:** near-miss pairs, known merges, order independence.
- **Mutations:** each kind of mutation applied to real reports (line shifts, renames,
  wrapping, new values).
- **Lifecycle:** the README example, persistence across restarts, rollback.
- **TUI:** every screen, driven through Textual's test pilot, including 80×24.

`test_week_files_end_to_end` runs when `./data` holds the weekly files.

## Assumptions

- **Validity:** a report needs the header ID, `time`, `release`, `device`, `crashed`
  and a JVM-style stack trace (an exception line plus at least one `at …` frame).
  - `time` must be an ISO-8601 timestamp. Values like `yesterday` or `2026-11-04T` are invalid.
    Offsets are converted to UTC.
  - Any non-empty `release` is accepted (`4`, `4.3`).
  - `crashed` accepts yes/no and true/false.
  - A UTF-8 byte-order mark, CRLF/CR line endings, `+0530`-style offsets and any number of
    fractional seconds are accepted.
  - `user` is optional. Reports without one count towards reports, not users.
- **Duplicates:** only a *valid* report can be a duplicate. An invalid report never
  reserves its ID, so a later valid report with that ID is added.
- **Re-ingesting:** ingesting the same file again counts as a new file in which every
  report is a duplicate, so statuses advance. A binary file (zip, image, PDF) is rejected
  with an error and doesn't count as a file.
- **Header fields:** unknown `key: value` fields in a header are ignored.
- **Trace format:** only JVM (Java/Kotlin/Android) traces are supported. iOS, native and
  JavaScript traces are out of scope.
- **Issue lifetime:** once a report joins an issue it stays there. Issues are never
  re-clustered retroactively, which keeps IDs stable.
- **Statuses** are computed against the latest ingested file. All statistics are
  cumulative.

## How AI tools were used

This project was built with Claude Code (Anthropic) as a pair programmer.

- **Data analysis:** Claude profiled the dataset (messy-input patterns, the near-miss
  issue pairs, the `DraftStore` → `DraftRepository` rename across releases).
- **Design:** the design was discussed and written up together. The approaches,
  trade-offs and decisions are in `docs/superpowers/specs/`.
- **Implementation:** the code was written test-first, task by task, following the plan
  in `docs/superpowers/plans/`.
- **How output was checked:**
  - every grouping change was measured with the evaluation script before it was kept
  - the mutation tests are the guard against fooling ourselves (they exposed a test bug
    and two real weaknesses, both fixed and documented)
  - the UI was checked through rendered screenshots
- **The human author decided:** the scope (Textual-only UI, JVM-only traces) and approved
  the design.

## Project layout

```
crashcat/            engine (parser, normalise, templates, signature, similarity,
                     grouping, lifecycle, ranking, titles, store, engine) + eval
crashcat/tui/        Textual app: screens, modals, widgets, styles
tests/               pytest suite (+ fixtures/labelled-sample.txt)
docs/                design spec, implementation plan, tuning log
scripts/             fetch_data.sh
```
