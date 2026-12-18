# Design

The evidence comes from `labelled-sample.txt` (500 reports, 37 issues). It was split into
a *tune* half and a *test* half (stratified), plus mutation tests on real reports and the
four weekly files. Full log: `docs/eval/2026-12-18-tuning.md`.

## 1. Same issue

**Chosen: an exact signature first, then a similarity merge.**

- **Signature:**
  - the **root cause** type: the deepest `Caused by`
  - a **message template**: UUIDs, paths, numbers and quotes are masked, then a
    Drain-style miner collapses the remaining variable words. Tokens like `HTTP 401` and
    `SQLITE_BUSY` are protected.
  - up to 5 **app frames**: the app's package is detected from the data, never
    hardcoded. Line numbers and `$1` lambda suffixes are dropped.
- **Merge:** a new signature joins the issue whose members it matches best *on average*,
  if the score clears τ = 0.75:
  - score = 0.7·FrameSim + 0.3·MsgSim
  - the root exception type must match, otherwise the score is 0
- **FrameSim:**
  - frames are weighted by IDF², so shared helpers (`BaseFragment.getBinding`,
    `ApiException.from`) count little and the caller that identifies the bug counts a lot
  - a different method in the same class earns 0.5 credit
  - a different frame with the **same caller** below it earns 0.5 (rename credit)
- **Race conditions and resource exhaustion** (`ConcurrentModificationException`, SQLite
  lock exceptions, `OutOfMemoryError`) are keyed on the crash site's class only. The
  thread that loses the race crashes, so the caller says nothing about the bug.

**Evidence:**
- Pairwise F1 is **1.000 on the test half** (36/36 issues) and 1.000 on all 500 (37/37).
  The test half was strictly unseen only for the weight/τ tuning. The later rules (rename
  credit, race keying) came from error analysis on all labels, and are checked by mutation
  tests and by re-running with other package names (`com.acme`, `org.…`, `app.dw`): F1 ≥ 0.99.
- F1 stays at 1.000 for any **τ from 0.70 to 0.85**, so τ isn't on a knife-edge.
- The confusable pairs stay apart, each split by its *caller*: 09/10 (`getBinding` from
  two fragments), 20/34 (HTTP 401 vs 500), 17/35 (date parser via sync vs backup).
- The multi-shape issues 14 and 29 merge.
- **Mutation tests** (120 real reports): shifted lines join their original issue 100% of
  the time; regenerated message values and an extra `RuntimeException` wrapper, ≥ 98%.

**Rejected:**
- An exact hash: splits 14 and 29, breaks on renames.
- Top frame only: merges the near-miss pairs.
- Single linkage: chains unrelated issues.
- Embeddings or an LLM: not repeatable, heavy to install, hard to back with evidence.

**Limit:** "same crash site, different callers" means *one* issue for races but *two* for
logic bugs (09/10). The exception-type rule decides which; a race type outside that list
would split.

## 2. Importance

```
score = (crash users + 0.3·caught-only users + 0.5·anonymous reports)     # latest file
        × clamp((users now + 1) / (users last file + 1), 0.5, 2) ^ 0.5    # damped trend
        × 0.5 if likely fixed (absent from a newest release that carries ≥ 30% of reports)
```

- **Distinct users, not reports.** `MoodWidgetRenderer` has 475 reports in week 1 from
  **2 users**, a crash loop. It's #4 by reports and #35 of 37 here.
- **Crashes outweigh caught errors.** Sync failures with 522 users, all caught, rank #7,
  below a crash hitting 169 users.
- **Damped trend.** A growing issue climbs, but can't overtake one that hurts 5× more people.
- **Quiet issues** score 0 and sort last.
- **Every row explains its rank**, e.g. "173 users this week · 100% crashes · ↑45% w/w".

**Rejected:**
- Report counts (they reward crash loops).
- Cumulative users (old, fixed issues dominate).

## 3. Identity

- **Permanent IDs:** `ISS-0001`… are given out once, and reports are never re-clustered.
- **Full history:** an issue keeps every signature it has absorbed, and new reports are
  compared with all of them.
- **Ordinary edits are ignored:** line numbers and lambda numbering aren't part of a
  signature.
- **Renames are matched through what didn't change:** the caller (rename credit), the
  class (partial credit) and the message.
- **In the real data:** `DraftStore.autosave` → `DraftRepository.persistDraft` (4.3.0)
  stayed in its issue, which records "picked up `DraftRepository.persistDraft` (first
  seen in 4.3.0)". So did the extract-method refactor `FeedAdapter.bindAuthor`.
- **Mutation test:** renaming the crash site's class *and* method keeps the issue
  **94.7%** of the time when callers give context (≥ 2 frames).
- **Deliberate limit:** a renamed *single* frame leaves no structure and opens a new
  issue. Merging on the message alone would merge unrelated bugs.

## 4. Scale ×1,000

Today a week (6,300 reports, 13 MB) ingests in about 1 s. Parsing takes 55% of that; four
weeks contain only 52 distinct signatures. At ×1,000, things break in this order:

1. **Ingest memory.** The whole file, the parsed list and every seen report ID are held
   in memory. Fix: stream blocks; check duplicates against an indexed table in batches.
2. **Storage.** Raw text is kept for every report: 94 MB for 4 weeks, about 94 GB at
   ×1,000. Fix: keep a sample of raw reports per signature.
3. **Queries.** `issues()` aggregates every report on each refresh. Fix: per-issue,
   per-file counters, with HyperLogLog for distinct users, updated at ingest.
4. **Matching,** if distinct shapes grow with volume. Fix: index on (root type, first
   frame) and update IDF counts incrementally.
5. **The UI** loads every issue at once. Fix: paging, as the reports view already has.
