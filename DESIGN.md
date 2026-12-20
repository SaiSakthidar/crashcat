# Design

Evidence comes from `labelled-sample.txt` (500 reports, 37 issues, split into stratified tune and
test halves), mutation tests on real reports, and the four weekly files. Full log:
[docs/eval/2026-12-18-tuning.md](docs/eval/2026-12-18-tuning.md).

## 1. Same issue

**Chosen: an exact signature, then a similarity merge.** A signature is the root cause type (the
deepest `Caused by`), a message template (UUIDs, paths, numbers and quoted values masked, then a
Drain-style miner collapses variable words; `HTTP 401` and `SQLITE_BUSY` stay) and up to five app
frames without line numbers or `$1` suffixes. The app's package is detected from the data.

Reports with the same signature are the same issue. A new signature joins the issue whose
members it matches best on average, if `0.7·FrameSim + 0.3·MsgSim ≥ 0.75` and the root types are
equal (Kotlin's `!!`, `requireNotNull` and `checkNotNull` count as one type). FrameSim weights
frames by IDF², so shared helpers (`BaseFragment.getBinding`) count for little and the caller that
identifies the bug counts for a lot. A different method in the same class earns half credit, and
so does a different frame above the same caller. Races and resource exhaustion
(`ConcurrentModificationException`, SQLite locks, `OutOfMemoryError`) are keyed on the crash
site's class alone: whichever thread loses the race crashes, so its caller says nothing.

| Evidence | Result |
|---|---|
| Pairwise F1, test half / all 500 | 1.000 (36/36 issues) / 1.000 (37/37) |
| Threshold sweep | F1 stays 1.000 for any τ from 0.70 to 0.85 |
| Same sample under other package names (`com.acme`, `org.…`, `app.dw`) | F1 ≥ 0.99 |
| Mutations on 120 real reports | shifted lines 100% stay; new message values and an extra wrapper ≥ 98% |

Confusable pairs stay apart, split by their caller: 09/10 (`getBinding` from two fragments),
20/34 (HTTP 401 vs 500), 17/35 (a date parser via sync vs backup). Caveat: the test half was
unseen only while weights and τ were tuned; the rename credit and race rule came from error
analysis on all labels, which is why the package-rename and mutation tests exist.

**Rejected.** Simpler strategies on the same 500 reports (`python scripts/baselines.py`):

| Strategy | Issues | Precision | Recall | F1 |
|---|--:|--:|--:|--:|
| First line (type + message) | 222 | 0.930 | 0.594 | 0.725 |
| Root type + top app frame, with line number | 58 | 0.959 | 0.671 | 0.789 |
| Root type + top app frame | 37 | 0.940 | 0.872 | 0.905 |
| Exact signature only, no merge | 46 | 1.000 | 0.964 | 0.982 |
| crashcat with the top frame only | 34 | 0.947 | 1.000 | 0.973 |
| crashcat without the race/resource rule | 39 | 1.000 | 0.982 | 0.991 |
| **crashcat** | **37** | **1.000** | **1.000** | **1.000** |

Rename and partial-class credit change nothing here (the sample has no renames); §3 has their
evidence. IDF weighting widens the safe τ range: with uniform weights, τ = 0.70 merges one
near-miss pair. Single linkage chains unrelated issues; embeddings or an LLM are hard to repeat.

**Limit.** The same crash site with different callers is one issue for races and two for logic
bugs (09/10). The exception type decides which, so a race type missing from the list would split.

## 2. Importance

```
score = (crash users + 0.3·caught-only users + 0.5·anonymous reports)     # latest file
        × clamp((users now + 1) / (users last file + 1), 0.5, 2) ^ 0.5    # damped trend
        × 0.5 if likely fixed (absent from a newest release carrying ≥ 30% of reports)
```

**Chosen: distinct users in the latest file, crashes weighted above caught errors.**
`MoodWidgetRenderer` has 475 reports in week 1 from 2 users, a crash loop: #4 by reports, #35 of
37 here. Sync failures reach 522 users but are all caught, so they rank #7, below a crash hitting
169 users. The damped trend lets a growing issue climb without overtaking one that hurts five
times as many people. Quiet issues score 0. Every row says why, e.g. "173 users this week ·
100% crashes · ↑45% w/w".

**Rejected.** Report counts reward crash loops. Cumulative users let old, fixed issues dominate.

## 3. Identity

**Chosen: permanent IDs, matching through what didn't change.** IDs (`ISS-0001`, …) are given out
once and reports are never re-clustered. An issue keeps every signature it absorbed and new
reports are compared with all of them. Line numbers and lambda numbering are not in a signature.
A renamed frame is matched through its unchanged caller, its class and the message.

**Evidence.** In 4.3.0, `DraftStore.autosave` became `DraftRepository.persistDraft`; the reports
stayed in their issue, which records "picked up `DraftRepository.persistDraft` (first seen in
4.3.0)". The extract-method refactor `FeedAdapter.bindAuthor` stayed too, and so did
`SyncWorker.mergeRemote` when a `!!` became `requireNotNull` (NullPointerException became
`IllegalArgumentException: Required value was null.`). In the mutation test, renaming the crash
site's class and method keeps the issue 94.7% of the time when callers give context.

**Rejected.** Matching on the message alone would rescue a renamed single-frame trace but merge
unrelated bugs, so a renamed lone frame opens a new issue. Re-clustering every file would fix
early mistakes but change IDs that developers already track.

## 4. Scale ×1,000

A week (6,300 reports, 13 MB) ingests in about 1 s, 55% of it parsing; four weeks hold only 51
distinct signatures. At ×1,000, things break in this order:

1. **Ingest memory:** the file, the parsed list and every seen ID are in memory. Fix: stream
   blocks and check duplicates against an indexed table in batches.
2. **Storage:** raw text for every report, 94 MB for four weeks, about 94 GB at ×1,000. Fix: keep
   a sample of raw reports per signature.
3. **Queries:** `issues()` aggregates every report on each refresh. Fix: per-issue, per-file
   counters, with HyperLogLog for distinct users, updated at ingest.
4. **Matching,** if distinct shapes grow with volume. Fix: index on (root type, first frame).
5. **The UI** loads every issue at once. Fix: paging, as the reports view already has.
