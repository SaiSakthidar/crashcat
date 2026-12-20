"""Engine facade: the only API the UI and the eval tool use."""
from __future__ import annotations

import hashlib
import json
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from . import grouping
from .lifecycle import IssueStats, status, version_key
from .ranking import RankedIssue, rank
from .titles import make_title
from .model import InvalidReport, Report, Signature
from .normalise import frame_key, infer_app_package, is_framework, prefix_counts
from .parser import parse_text
from .signature import extract_signature
from .similarity import FrameWeights, Params, ScoreBreakdown, score
from .store import Store, row_to_sig
from .templates import TemplateMiner


class NotATextFile(ValueError):
    """The file is binary (e.g. a zip or PDF), not a report text file."""


@dataclass
class FileSummary:
    file_seq: int
    name: str
    added: int = 0
    duplicates: int = 0
    invalid: int = 0
    invalid_reasons: Counter = field(default_factory=Counter)
    invalid_list: list[tuple[str | None, str]] = field(default_factory=list)
    new_issue_ids: list[str] = field(default_factory=list)
    events: list[str] = field(default_factory=list)


def short_name(key: str) -> str:
    """'com.x.pkg.Class.method' -> 'Class.method'."""
    parts = key.split(".")
    return ".".join(parts[-2:]) if len(parts) >= 2 else key


@dataclass
class IssueDetail(RankedIssue):
    example_trace: str = ""
    events: list[str] = field(default_factory=list)
    signatures: list[Signature] = field(default_factory=list)


@dataclass
class ReportRow:
    id: str
    time: datetime
    release: str
    user: str | None
    device: str
    crashed: bool


@dataclass
class FileRow:
    seq: int
    name: str
    added: int
    duplicates: int
    invalid: int
    ingested_at: str = ""  # ISO-8601 UTC


class Engine:
    def __init__(self, db_path: str | Path, params: Params | None = None) -> None:
        self.params = params or Params()
        self.store = Store(db_path)

    def close(self) -> None:
        self.store.close()

    # --- ingest -------------------------------------------------------------
    def ingest(self, path: str | Path) -> FileSummary:
        p = Path(path)
        data = p.read_bytes()  # raises OSError for missing paths and directories
        text = data.decode("utf-8", errors="replace")
        if b"\x00" in data[:65536] or text.count("\ufffd") > max(16, len(text) // 100):
            raise NotATextFile(f"{p.name} is not a text report file (binary content)")
        return self.ingest_text(text, p.name, sha=hashlib.sha256(data).hexdigest())

    def ingest_text(self, text: str, name: str, sha: str | None = None) -> FileSummary:
        """Ingest one file's text as the next file. Re-ingesting the same content is allowed:
        every report is then a duplicate and statuses advance, as for any new file."""
        sha = sha or hashlib.sha256(text.encode("utf-8", errors="replace")).hexdigest()
        items = list(parse_text(text))
        with self.store.tx() as c:
            seq = self.store.current_seq() + 1
            summary = FileSummary(seq, name)
            seen = self.store.seen_ids()
            added: list[Report] = []
            for it in items:
                if isinstance(it, InvalidReport):
                    summary.invalid += 1
                    summary.invalid_reasons[it.reason] += 1
                    summary.invalid_list.append((it.id, it.reason))
                elif it.id in seen:
                    summary.duplicates += 1
                else:
                    seen.add(it.id)
                    added.append(it)
            # app package: inferred from distinct frame keys seen so far, pinned once known
            # (a changing package would change signatures and threaten issue identity)
            app_pkg = self.store.get_meta("app_package") or None
            keys = set(json.loads(self.store.get_meta("app_frame_keys", "[]")))
            if app_pkg is None:
                keys.update(k for k in (frame_key(f) for r in added for s in r.segments for f in s.frames)
                            if not is_framework(k))
                app_pkg = infer_app_package(prefix_counts(keys))

            miner = TemplateMiner.from_json(self.store.get_meta("miner", "[]"))
            sig_of: dict[str, Signature] = {}
            report_sig: dict[str, str] = {}
            batch_counts: Counter = Counter()
            failed: list[Report] = []
            for r in added:
                try:
                    s = extract_signature(r, app_pkg, miner, k=self.params.k)
                except Exception as e:  # one bad report must never abort the file
                    failed.append(r)
                    reason = f"internal error: {type(e).__name__}"
                    summary.invalid += 1
                    summary.invalid_reasons[reason] += 1
                    summary.invalid_list.append((r.id, reason))
                    continue
                sig_of[s.hash] = s
                report_sig[r.id] = s.hash
                batch_counts[s.hash] += 1
            if failed:
                added = [r for r in added if r.id in report_sig]
            summary.added = len(added)

            existing = self.store.issue_signatures()
            owner = self.store.sig_owner()
            weights = FrameWeights.from_signatures(
                [m for ms in existing.values() for m in ms] + list(sig_of.values()))
            to_assign = [(sig_of[h], n) for h, n in batch_counts.items() if h not in owner]
            assigned = grouping.assign(to_assign, existing, weights, self.params)

            # allocate stable ids for new issues in creation order
            next_num = int(self.store.get_meta("next_issue_num", "1"))
            new_keys = sorted({k for k in assigned.values() if k.startswith("new:")},
                              key=lambda k: int(k.split(":")[1]))
            id_for: dict[str, str] = {}
            for key in new_keys:
                iid = f"ISS-{next_num:04d}"
                next_num += 1
                id_for[key] = iid
                summary.new_issue_ids.append(iid)
            issue_of_sig = dict(owner)
            for h, key in assigned.items():
                issue_of_sig[h] = id_for.get(key, key)

            # issues + titles (title from the issue's first, most common signature)
            message_of: dict[str, str] = {}
            for r in added:
                message_of.setdefault(report_sig[r.id], next(
                    (seg.message for seg in reversed(r.segments) if seg.message.strip()), ""))
            for key in new_keys:
                first_sig = next(sig_of[h] for h, k in sorted(
                    assigned.items(), key=lambda t: (-batch_counts[t[0]], t[0])) if k == key)
                c.execute("INSERT INTO issues(id,num,created_seq,title) VALUES(?,?,?,?)",
                          (id_for[key], int(id_for[key][4:]), seq,
                           make_title(first_sig, weights, message_of.get(first_sig.hash))))

            # "new signature" events: an existing issue absorbs a new top frame
            release_of = {}
            for r in sorted(added, key=lambda r: r.time):
                release_of.setdefault(report_sig[r.id], r.release)
            for h, key in sorted(assigned.items()):
                if key.startswith("new:"):
                    continue
                sig = sig_of[h]
                tops = {m.key_frames[0] for m in existing.get(key, []) if m.key_frames}
                if sig.key_frames and sig.key_frames[0] not in tops:
                    text_ev = (f"picked up {short_name(sig.key_frames[0])} "
                               f"(first seen in {release_of.get(h, '?')})")
                    c.execute("INSERT INTO events(issue_id,file_seq,text) VALUES(?,?,?)", (key, seq, text_ev))
                    summary.events.append(f"{key}: {text_ev}")

            # persist reports, signatures, ids, invalids, file, meta
            c.executemany(
                "INSERT INTO reports(id,file_seq,issue_id,time,release,user,device,crashed,sig_hash,raw)"
                " VALUES(?,?,?,?,?,?,?,?,?,?)",
                [(r.id, seq, issue_of_sig[report_sig[r.id]], r.time.isoformat(), r.release, r.user,
                  r.device, int(r.crashed), report_sig[r.id], r.raw) for r in added])
            c.executemany("INSERT INTO seen_ids(id) VALUES(?)", [(r.id,) for r in added])
            c.executemany("INSERT INTO invalid_reports(file_seq,id,reason) VALUES(?,?,?)",
                          [(seq, i, reason) for i, reason in summary.invalid_list])
            for h, n in batch_counts.items():
                s = sig_of[h]
                c.execute(
                    "INSERT INTO issue_signatures(sig_hash,issue_id,root_type,template,key_frames,is_app,report_count)"
                    " VALUES(?,?,?,?,?,?,?) ON CONFLICT(sig_hash) DO UPDATE SET report_count=report_count+?",
                    (h, issue_of_sig[h], s.root_type, s.template, json.dumps(s.key_frames), int(s.is_app), n, n))
            c.execute("INSERT INTO files(seq,name,sha256,ingested_at,added,duplicates,invalid) VALUES(?,?,?,?,?,?,?)",
                      (seq, name, sha, datetime.now(timezone.utc).isoformat(),
                       summary.added, summary.duplicates, summary.invalid))
            self.store.set_meta("next_issue_num", str(next_num))
            self.store.set_meta("app_frame_keys", json.dumps(sorted(keys)))
            self.store.set_meta("miner", miner.to_json())
            self.store.set_meta("app_package", app_pkg or "")
        return summary

    # --- queries ------------------------------------------------------------
    def current_seq(self) -> int:
        return self.store.current_seq()

    def issue_of(self, report_id: str) -> str | None:
        return self.store.issue_of(report_id)

    def app_package(self) -> str | None:
        return self.store.get_meta("app_package") or None

    def reset(self) -> None:
        self.store.reset()

    def stats(self) -> list[IssueStats]:
        """Cumulative statistics for every issue (unranked), status vs the latest file."""
        c = self.store.conn
        cur = self.current_seq()
        per_file: dict[str, dict[int, tuple[int, int]]] = {}
        for iid, seq, n, u in c.execute(
                "SELECT issue_id, file_seq, COUNT(*), COUNT(DISTINCT user) FROM reports GROUP BY issue_id, file_seq"):
            per_file.setdefault(iid, {})[seq] = (n, u)
        releases: dict[str, list[str]] = {}
        for iid, rel in c.execute("SELECT DISTINCT issue_id, release FROM reports"):
            releases.setdefault(iid, []).append(rel)
        latest: dict[str, tuple[int, int, int]] = {}
        # A user with any crash in the latest file counts as a crash user, else as caught.
        for iid, uc, ucaught in c.execute(
                """SELECT issue_id, SUM(mc = 1), SUM(mc = 0) FROM (
                       SELECT issue_id, user, MAX(crashed) AS mc FROM reports
                       WHERE file_seq = ? AND user IS NOT NULL GROUP BY issue_id, user)
                   GROUP BY issue_id""", (cur,)):
            latest[iid] = (uc, ucaught, 0)
        for iid, anon in c.execute(
                "SELECT issue_id, COUNT(*) FROM reports WHERE file_seq = ? AND user IS NULL GROUP BY issue_id", (cur,)):
            uc, ucaught, _ = latest.get(iid, (0, 0, 0))
            latest[iid] = (uc, ucaught, anon)
        out = []
        for r in c.execute(
                """SELECT i.id, i.title, COUNT(*), COUNT(DISTINCT r.user), SUM(r.crashed), MIN(r.time), MAX(r.time)
                   FROM issues i JOIN reports r ON r.issue_id = i.id GROUP BY i.id ORDER BY i.num"""):
            iid = r[0]
            pf = per_file.get(iid, {})
            out.append(IssueStats(
                id=iid, title=r[1], status=status(set(pf), cur), reports=r[2], users=r[3], crashes=r[4],
                first_seen=datetime.fromisoformat(r[5]), last_seen=datetime.fromisoformat(r[6]),
                releases=sorted(releases.get(iid, []), key=version_key),
                per_file=[(s, *pf.get(s, (0, 0))) for s in range(1, cur + 1)],
                latest_users_crash=latest.get(iid, (0, 0, 0))[0],
                latest_users_caught=latest.get(iid, (0, 0, 0))[1],
                latest_anon_reports=latest.get(iid, (0, 0, 0))[2] or 0,
                seqs=set(pf)))
        return out

    def issues(self) -> list[RankedIssue]:
        """All issues, most important first."""
        c = self.store.conn
        cur = self.current_seq()
        rel_counts = dict(c.execute("SELECT release, COUNT(*) FROM reports WHERE file_seq=? GROUP BY release", (cur,)))
        newest = max(rel_counts, key=version_key) if rel_counts else None
        share = rel_counts[newest] / sum(rel_counts.values()) if newest else 0.0
        on_newest = {r[0] for r in c.execute(
            "SELECT DISTINCT issue_id FROM reports WHERE file_seq=? AND release=?", (cur, newest))}
        return rank(self.stats(), newest, share, on_newest)

    def issue(self, issue_id: str) -> IssueDetail:
        ranked = next((r for r in self.issues() if r.id == issue_id), None)
        if ranked is None:
            raise KeyError(issue_id)
        c = self.store.conn
        sigs = [row_to_sig(r) for r in c.execute(
            "SELECT * FROM issue_signatures WHERE issue_id=? ORDER BY report_count DESC, sig_hash", (issue_id,))]
        row = c.execute("SELECT raw FROM reports WHERE sig_hash=? ORDER BY time DESC LIMIT 1",
                        (sigs[0].hash,)).fetchone() if sigs else None
        trace = row[0].split("\n\n", 1)[1].strip("\n") if row and "\n\n" in row[0] else (row[0] if row else "")
        events = [r[0] for r in c.execute(
            "SELECT text FROM events WHERE issue_id=? ORDER BY file_seq, rowid", (issue_id,))]
        return IssueDetail(**vars(ranked), example_trace=trace, events=events, signatures=sigs)

    def reports(self, issue_id: str, offset: int = 0, limit: int = 200) -> list[ReportRow]:
        return [ReportRow(r[0], datetime.fromisoformat(r[1]), r[2], r[3], r[4], bool(r[5]))
                for r in self.store.conn.execute(
                    "SELECT id, time, release, user, device, crashed FROM reports WHERE issue_id=?"
                    " ORDER BY time DESC, id LIMIT ? OFFSET ?", (issue_id, limit, offset))]

    def report_count(self, issue_id: str) -> int:
        return self.store.conn.execute("SELECT COUNT(*) FROM reports WHERE issue_id=?", (issue_id,)).fetchone()[0]

    def raw_report(self, report_id: str) -> str | None:
        row = self.store.conn.execute("SELECT raw FROM reports WHERE id=?", (report_id,)).fetchone()
        return row[0] if row else None

    def invalid(self, file_seq: int) -> list[tuple[str | None, str]]:
        return [(r[0], r[1]) for r in self.store.conn.execute(
            "SELECT id, reason FROM invalid_reports WHERE file_seq=? ORDER BY rowid", (file_seq,))]

    def files(self) -> list[FileRow]:
        return [FileRow(*r) for r in self.store.conn.execute(
            "SELECT seq, name, added, duplicates, invalid, ingested_at FROM files ORDER BY seq")]

    def explain(self, report_a: str, report_b: str) -> ScoreBreakdown:
        """Why two reports are (or are not) grouped together."""
        c = self.store.conn
        sigs = []
        for rid in (report_a, report_b):
            row = c.execute("SELECT s.* FROM reports r JOIN issue_signatures s ON s.sig_hash = r.sig_hash"
                            " WHERE r.id=?", (rid,)).fetchone()
            if row is None:
                raise KeyError(rid)
            sigs.append(row_to_sig(row))
        weights = FrameWeights.from_signatures(row_to_sig(r) for r in c.execute("SELECT * FROM issue_signatures"))
        return score(sigs[0], sigs[1], weights, self.params)
