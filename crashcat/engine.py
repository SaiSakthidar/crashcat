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
from .model import InvalidReport, Report, Signature
from .normalise import frame_key, infer_app_package, prefix_counts
from .parser import parse_text
from .signature import extract_signature
from .similarity import FrameWeights, Params
from .store import Store
from .templates import TemplateMiner


class AlreadyIngested(Exception):
    """The exact same file content was ingested before."""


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
        sha = hashlib.sha256(data).hexdigest()
        if self.store.has_file(sha):
            raise AlreadyIngested(f"{p.name} was already ingested")
        return self.ingest_text(data.decode("utf-8", errors="replace"), p.name, sha=sha)

    def ingest_text(self, text: str, name: str, sha: str | None = None) -> FileSummary:
        sha = sha or hashlib.sha256(text.encode("utf-8", errors="replace")).hexdigest()
        if self.store.has_file(sha):
            raise AlreadyIngested(f"{name} was already ingested")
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
            summary.added = len(added)

            # app package from all frames seen so far
            counts = Counter(json.loads(self.store.get_meta("app_prefix_counts", "{}")))
            counts.update(prefix_counts(frame_key(f) for r in added for s in r.segments for f in s.frames))
            app_pkg = infer_app_package(counts)

            miner = TemplateMiner.from_json(self.store.get_meta("miner", "[]"))
            sig_of: dict[str, Signature] = {}
            report_sig: dict[str, str] = {}
            batch_counts: Counter = Counter()
            for r in added:
                s = extract_signature(r, app_pkg, miner, k=self.params.k)
                sig_of[s.hash] = s
                report_sig[r.id] = s.hash
                batch_counts[s.hash] += 1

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
            for key in new_keys:
                first_sig = next(sig_of[h] for h, k in sorted(
                    assigned.items(), key=lambda t: (-batch_counts[t[0]], t[0])) if k == key)
                c.execute("INSERT INTO issues(id,num,created_seq,title) VALUES(?,?,?,?)",
                          (id_for[key], int(id_for[key][4:]), seq, self._title(first_sig, weights)))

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
            self.store.set_meta("app_prefix_counts", json.dumps(counts))
            self.store.set_meta("miner", miner.to_json())
            self.store.set_meta("app_package", app_pkg or "")
        return summary

    def _title(self, sig: Signature, weights: FrameWeights) -> str:
        where = short_name(sig.key_frames[0]) if sig.key_frames else "unknown location"
        return f"{sig.root_type.rsplit('.', 1)[-1]} in {where}"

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
