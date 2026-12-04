from dataclasses import replace

import polars as pl
import pytest

from cfb_epa.cfbd import cache_key
from cfb_epa.config import R2Settings, Settings
from scripts.phase0 import fetch_cfbd

R2 = R2Settings("bucket", "acct", "ak", "sk", "https://example.invalid")
SETTINGS = Settings("key", 1000, R2, R2)
DEFAULT_COUNT = 4 * 17 + 2 * 10


class FakeStore:
    def __init__(self, keys=()):
        self.frames = {k: pl.DataFrame() for k in keys}

    def exists(self, key):
        return key in self.frames

    def put_parquet(self, key, df):
        self.frames[key] = df


class FakeClient:
    def __init__(self, remaining=None):
        self.remaining = remaining
        self.info_calls = 0
        self.gets = []

    def remaining_calls(self):
        self.info_calls += 1
        return self.remaining

    def get(self, req):
        self.gets.append(req)
        return [{"id": 1}]


def run(argv, *, limit=1000, store=None, client=None):
    store = store if store is not None else FakeStore()
    client = client if client is not None else FakeClient()
    settings = replace(SETTINGS, cfbd_monthly_call_limit=limit)
    code = fetch_cfbd.main(argv, settings=settings, store=store, client=client)
    return code, store, client


def test_dry_run_makes_no_client_calls_and_prints_count(capsys):
    code, store, client = run(["--dry-run"])

    assert code == 0
    assert client.info_calls == 0 and client.gets == []
    assert store.frames == {}
    assert f"calls={DEFAULT_COUNT} limit=1000 headroom={1000 - DEFAULT_COUNT}" in (
        capsys.readouterr().out
    )


def test_dry_run_skips_cached_requests(capsys):
    cached = cache_key(fetch_cfbd.build_requests()[0])

    run(["--dry-run"], store=FakeStore([cached]))

    assert f"calls={DEFAULT_COUNT - 1}" in capsys.readouterr().out


def test_limit_below_count_refuses_without_fetch(capsys):
    code, store, client = run(["--yes"], limit=DEFAULT_COUNT - 1)

    assert code == 1
    assert client.info_calls == 0 and client.gets == []
    assert store.frames == {}
    assert "Refusing" in capsys.readouterr().err


def test_dry_run_limit_below_count_exits_nonzero():
    code, _, _ = run(["--dry-run"], limit=DEFAULT_COUNT - 1)

    assert code == 1


def test_yes_with_remaining_below_count_refuses():
    client = FakeClient(remaining=DEFAULT_COUNT - 1)

    code, store, client = run(["--yes"], client=client)

    assert code == 1
    assert client.info_calls == 1 and client.gets == []
    assert store.frames == {}


def test_yes_within_budget_fetches_each_planned_request():
    client = FakeClient(remaining=500)

    code, store, client = run(["--yes", "--only", "games"], client=client)

    assert code == 0
    assert len(client.gets) == 10
    assert len(store.frames) == 10


def test_request_list_never_includes_2020():
    years = {req.year for req in fetch_cfbd.build_requests()}

    assert 2020 not in years
    assert years == set(range(2015, 2026)) - {2020}


def test_years_flag_rejects_2020():
    with pytest.raises(SystemExit):
        fetch_cfbd.parse_args(["--dry-run", "--years", "2019,2020"])


def test_request_list_plays_cover_regular_and_postseason_week_one():
    plays = fetch_cfbd.build_requests(only="plays", years=[2015])

    assert [r.week for r in plays if r.season_type == "regular"] == list(range(1, 17))
    assert [(r.season_type, r.week) for r in plays[16:]] == [("postseason", 1)]


def test_crosscheck_mode_requests_only_2023_weeks(capsys):
    code, _, _ = run(["--dry-run", "--crosscheck-2023"])

    assert code == 0
    assert "calls=3 " in capsys.readouterr().out
    assert [r.week for r in fetch_cfbd.crosscheck_requests([3, 8, 12])] == [3, 8, 12]


def test_dry_run_and_yes_are_mutually_exclusive_and_required():
    with pytest.raises(SystemExit):
        fetch_cfbd.parse_args([])
    with pytest.raises(SystemExit):
        fetch_cfbd.parse_args(["--dry-run", "--yes"])


def test_missing_call_limit_fails_naming_variable(monkeypatch, capsys):
    def missing():
        from cfb_epa.config import MissingEnvVar

        raise MissingEnvVar("CFBD_MONTHLY_CALL_LIMIT")

    monkeypatch.setattr(fetch_cfbd, "load_settings", missing)

    code = fetch_cfbd.main(["--dry-run"])

    assert code == 2
    assert "CFBD_MONTHLY_CALL_LIMIT" in capsys.readouterr().err
