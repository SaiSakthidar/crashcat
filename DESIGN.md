# Design

Evidence comes from `labelled-sample.txt` (500 reports, 37 issues), split into a tune half and a
test half stratified by issue, from mutation tests on real reports, and from the four weekly
files. The full log is in [docs/eval/2026-12-18-tuning.md](docs/eval/2026-12-18-tuning.md).

## 1. Same issue

**Chosen: an exact signature, then a similarity merge.** A report's signature has three parts:

- the root cause type, which is the deepest `Caused by`;
- a message template, after masking UUIDs, paths, numbers and quoted values and letting a
  Drain-style miner collapse the remaining variable words (`HTTP 401` and `SQLITE_BUSY` are protected);
- up to five app frames, without line numbers or `$1` lambda suffixes. The app's package is
  detected from the data, never hardcoded.

Reports with the same signature are the same issue. A new signature joins the issue whose
members it matches best on average, if `0.7·FrameSim + 0.3·MsgSim ≥ 0.75` and the root types are
equal (Kotlin's `!!`, `requireNotNull` and `checkNotNull` count as one type). FrameSim weights each frame by IDF², so shared helpers (`BaseFragment.getBinding`,
`ApiException.from`) count for little and the caller that identifies the bug counts for a lot. A
different method in the same class earns half credit, and so does a different frame above the
same caller. Races and resource exhaustion (`ConcurrentModificationException`, SQLite lock
errors, `OutOfMemoryError`) are keyed on the crash site's class alone, because whichever thread
loses the race is the one that crashes, so its caller says nothing about the bug.

| Evidence | Result |
|---|---|
| Pairwise F1, test half / all 500 | 1.000 (36/36 issues) / 1.000 (37/37) |
| Threshold sweep | F1 stays 1.000 for any τ from 0.70 to 0.85 |
| Same sample under other package names (`com.acme`, `org.…`, `app.dw`) | F1 ≥ 0.99 |
| Mutations on 120 real reports | shifted lines 100% stay; new message values and an extra wrapper ≥ 98% |

The confusable pairs stay apart, each split by its caller: 09/10 (`getBinding` from two
fragments), 20/34 (HTTP 401 vs 500) and 17/35 (a date parser reached from sync vs backup).
Issues 14 and 29, which each have several trace shapes, merge. One caveat: the test half was
unseen only while the weights and τ were tuned. The rename credit and the race rule came from
error analysis on all labels, which is why the package-rename and mutation tests exist.

**Rejected.** An exact hash splits 14 and 29 and breaks on renames. The top frame alone merges
the near-miss pairs. Single linkage chains unrelated issues together. Embeddings or an LLM would
be hard to repeat, heavy to install and hard to back with evidence.

**Limit.** The same crash site with different callers is one issue for races and two for logic
bugs (09/10). The exception type decides which, so a race type missing from the list would split.

## 2. Importance

```
score = (crash users + 0.3·caught-only users + 0.5·anonymous reports)     # latest file
        × clamp((users now + 1) / (users last file + 1), 0.5, 2) ^ 0.5    # damped trend
        × 0.5 if likely fixed (absent from a newest release carrying ≥ 30% of reports)
```

**Chosen: distinct users in the latest file, with crashes weighted above caught errors.**
`MoodWidgetRenderer` has 475 reports in week 1 from 2 users, a crash loop: it is #4 by reports
and #35 of 37 here. Sync failures reach 522 users but are all caught, so they rank #7, below a
crash hitting 169 users. The trend is damped, so a growing issue climbs but can't overtake one
that hurts five times as many people. Quiet issues score 0 and sort last. Every row states why it
is ranked there, for example "173 users this week · 100% crashes · ↑45% w/w".

**Rejected.** Report counts reward crash loops. Cumulative users let old, fixed issues dominate.

## 3. Identity

**Chosen: permanent IDs and matching through what didn't change.** IDs (`ISS-0001`, …) are given
out once and reports are never re-clustered. An issue keeps every signature it has absorbed, and
new reports are compared with all of them. Line numbers and lambda numbering are not part of a
signature, so ordinary edits change nothing. A renamed frame is matched through its unchanged
caller (rename credit), its class (partial credit) and the message.

**Evidence.** In the real data, `DraftStore.autosave` became `DraftRepository.persistDraft` in
4.3.0. The reports stayed in their issue, which records "picked up
`DraftRepository.persistDraft` (first seen in 4.3.0)". The extract-method refactor
`FeedAdapter.bindAuthor` stayed too. When 4.3.0 replaced a `!!` with `requireNotNull`, `SyncWorker.mergeRemote` started throwing
`IllegalArgumentException: Required value was null.` instead of a `NullPointerException`. Kotlin's null
assertions count as one exception type, so ISS-0010 kept those reports too. Renaming the crash site's class and method in the mutation
test keeps the issue 94.7% of the time when callers give context (two or more frames).

**Rejected.** Matching on the message alone would rescue renamed single-frame traces but merge
unrelated bugs, so a renamed lone frame opens a new issue. Re-clustering on every file would fix
early mistakes but change IDs that developers already track.

## 4. Scale ×1,000

A week (6,300 reports, 13 MB) ingests in about 1 s, 55% of it parsing, and four weeks hold only
52 distinct signatures. At ×1,000, things break in this order:

1. **Ingest memory.** The whole file, the parsed list and every seen report ID are held in
   memory. Fix: stream blocks and check duplicates against an indexed table in batches.
2. **Storage.** Raw text is kept for every report: 94 MB for four weeks, about 94 GB at ×1,000.
   Fix: keep a sample of raw reports per signature.
3. **Queries.** `issues()` aggregates every report on each refresh. Fix: per-issue, per-file
   counters, with HyperLogLog for distinct users, updated at ingest.
4. **Matching**, if distinct shapes grow with volume. Fix: index on (root type, first frame) and
   update IDF counts incrementally.
5. **The UI** loads every issue at once. Fix: paging, as the reports view already has.
