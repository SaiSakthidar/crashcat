"""Importance: who is hurt the most right now.

score = impact * trend * fixed_penalty, where for the latest file
    impact = distinct users who crashed + 0.3 * distinct users who only hit a caught error
             + anonymous reports / 2 (a floor so all-anonymous issues still rank)
    trend  = clamp((users_now + 1) / (users_prev + 1), 0.5, 2.0) ** 0.5
Quiet issues score 0 and sort last by most recent report.
"""
from __future__ import annotations

from dataclasses import dataclass

from .lifecycle import IssueStats

CAUGHT_WEIGHT = 0.3
ANON_WEIGHT = 0.5
TREND_MIN, TREND_MAX = 0.5, 2.0
LIKELY_FIXED_SHARE = 0.30
LIKELY_FIXED_PENALTY = 0.5


@dataclass
class RankedIssue(IssueStats):
    score: float = 0.0
    why: str = ""
    likely_fixed: bool = False
    regression: bool = False


def _prev_users(s: IssueStats) -> int:
    return s.per_file[-2][2] if len(s.per_file) >= 2 else 0


def _why(s: IssueStats, ratio: float) -> str:
    if s.status == "quiet":
        return f"quiet this week · last seen {s.last_seen:%Y-%m-%d}"
    users = s.latest_users_crash + s.latest_users_caught
    if users:
        head = f"{users} user{'s' if users != 1 else ''} this week · {round(100 * s.latest_users_crash / users)}% crashes"
    else:
        head = f"{s.latest_anon_reports} anonymous reports this week"
    if s.status == "new":
        return f"{head} · new this week"
    pct = (ratio - 1) * 100
    if pct > 5:
        trend = f"↑{pct:.0f}% w/w"
    elif pct < -5:
        trend = f"↓{-pct:.0f}% w/w"
    else:
        trend = "→ flat w/w"
    return f"{head} · {trend}"


def rank(stats: list[IssueStats], newest_release: str | None, newest_share: float,
         on_newest: set[str]) -> list[RankedIssue]:
    """Rank issues. `on_newest` holds ids with reports on the newest release in the latest file."""
    out: list[RankedIssue] = []
    for s in stats:
        users = s.latest_users_crash + s.latest_users_caught
        ratio = (users + 1) / (_prev_users(s) + 1)
        r = RankedIssue(**vars(s))
        r.why = _why(s, ratio)
        if s.status != "quiet":
            impact = s.latest_users_crash + CAUGHT_WEIGHT * s.latest_users_caught + ANON_WEIGHT * s.latest_anon_reports
            trend = min(max(ratio, TREND_MIN), TREND_MAX) ** 0.5
            r.likely_fixed = (newest_release is not None and newest_share >= LIKELY_FIXED_SHARE
                              and s.id not in on_newest)
            r.regression = s.status == "back" and s.id in on_newest
            r.score = impact * trend * (LIKELY_FIXED_PENALTY if r.likely_fixed else 1.0)
        out.append(r)
    active = sorted((r for r in out if r.status != "quiet"), key=lambda r: (-r.score, -r.reports, r.id))
    quiet = sorted((r for r in out if r.status == "quiet"), key=lambda r: (r.last_seen, r.id), reverse=True)
    return active + quiet
