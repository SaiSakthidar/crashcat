from datetime import datetime, timezone

import pytest

from crashcat.engine import Engine
from crashcat.lifecycle import status, version_key
from tests.helpers import a, b


@pytest.mark.parametrize("seqs,current,expected", [
    ({3}, 3, "new"),
    ({2, 3}, 3, "ongoing"),
    ({1, 3}, 3, "back"),
    ({1, 2}, 3, "quiet"),
    ({1}, 3, "quiet"),
    ({1}, 1, "new"),
])
def test_status_table(seqs, current, expected):
    assert status(seqs, current) == expected


@pytest.fixture
def eng(tmp_path):
    e = Engine(tmp_path / "s.db")
    yield e
    e.close()


def by_title(eng):
    return {("A" if "MoodChart" in s.title else "B"): s for s in eng.stats()}


def test_readme_example_four_weeks(eng):
    weeks = [a("r_01"), a("r_02") + b("r_03"), b("r_04"), a("r_05")]
    expected = [{"A": "new"}, {"A": "ongoing", "B": "new"},
                {"A": "quiet", "B": "ongoing"}, {"A": "back", "B": "quiet"}]
    for text, exp in zip(weeks, expected):
        eng.ingest_text(text, "w")
        assert {k: v.status for k, v in by_title(eng).items()} == exp


def test_cumulative_counts_and_anonymous_users(eng):
    eng.ingest_text(a("r1", user="u1") + a("r2", user="u1"), "w1")
    eng.ingest_text(a("r3", user=None), "w2")
    (s,) = eng.stats()
    assert (s.reports, s.users) == (3, 1)
    assert s.per_file == [(1, 2, 1), (2, 1, 0)]
    assert s.latest_anon_reports == 1


def test_first_last_use_min_max_not_file_order(eng):
    eng.ingest_text(a("r1", time="2026-11-05T00:00:00Z") + a("r2", time="2026-11-01T00:00:00Z"), "w1")
    eng.ingest_text(a("r3", time="2026-11-03T00:00:00Z"), "w2")
    (s,) = eng.stats()
    assert s.first_seen == datetime(2026, 11, 1, tzinfo=timezone.utc)
    assert s.last_seen == datetime(2026, 11, 5, tzinfo=timezone.utc)


def test_crash_vs_caught_split_in_latest_file(eng):
    eng.ingest_text(a("r1", user="u1") + a("r2", user="u2", crashed="no") + a("r3", user="u1", crashed="no"), "w1")
    (s,) = eng.stats()
    assert s.crashes == 1
    assert (s.latest_users_crash, s.latest_users_caught) == (1, 1)  # u1 counted as crash user only


def test_releases_version_sorted(eng):
    eng.ingest_text("".join(a(f"r{i}", release=v) for i, v in enumerate(["4.1.0", "4.10.0", "4.2.0", "4"])), "w")
    (s,) = eng.stats()
    assert s.releases == ["4", "4.1.0", "4.2.0", "4.10.0"]


def test_version_key_prerelease_before_release():
    assert sorted(["2.0-beta", "1.0", "2.0"], key=version_key) == ["1.0", "2.0-beta", "2.0"]
