import polars as pl
import pytest
import requests

from cfb_epa.cfbd import (
    CallBudgetExceeded,
    CFBDClient,
    Request,
    cache_key,
    check_budget,
    fetch,
    plan_calls,
)


class FakeStore:
    """Dict-backed stand-in for ProjectStore's cache methods."""

    def __init__(self, keys=()):
        self.frames: dict[str, pl.DataFrame] = {k: pl.DataFrame() for k in keys}

    def exists(self, key):
        return key in self.frames

    def put_parquet(self, key, df):
        self.frames[key] = df


class FakeClient:
    def __init__(self, fail_on: int | None = None):
        self.calls: list[Request] = []
        self.fail_on = fail_on

    def get(self, req):
        self.calls.append(req)
        if len(self.calls) == self.fail_on:
            raise requests.HTTPError("500 Server Error")
        return [{"id": req.year, "clock": {"minutes": 1, "seconds": 2}}]


REQS = [Request("plays", 2023, week=w) for w in (1, 2, 3)]


def test_cache_key_with_week_includes_week_segment():
    key = cache_key(Request("plays", 2023, week=4, season_type="postseason"))

    assert key == "raw/cfbd/plays/year=2023/season_type=postseason/week=4/part.parquet"


def test_cache_key_without_week_omits_week_segment():
    key = cache_key(Request("games", 2019))

    assert key == "raw/cfbd/games/year=2019/season_type=regular/part.parquet"


def test_cache_key_for_season_lines_uses_both_season_type():
    key = cache_key(Request("lines", 2016, season_type="both"))

    assert key == "raw/cfbd/lines/year=2016/season_type=both/part.parquet"


def test_fetch_caches_nested_mixed_int_and_float_values():
    class LinesClient:
        def get(self, req):
            lines = [
                {"provider": "P1", "spread": -3.5},
                {"provider": "P2", "spread": 4},
            ]
            return [{"id": 1, "lines": lines}, {"id": 2, "lines": []}]

    store = FakeStore()
    req = Request("lines", 2016, season_type="both")

    fetch([req], store, LinesClient(), yes=True)

    cached = store.frames[cache_key(req)]
    assert cached["lines"].to_list()[0] == [
        {"provider": "P1", "spread": -3.5},
        {"provider": "P2", "spread": 4.0},
    ]


def test_request_invalid_season_type_raises():
    with pytest.raises(ValueError):
        Request("plays", 2023, season_type="spring")


def test_plan_calls_skips_cached_keys():
    store = FakeStore([cache_key(REQS[1])])

    planned = plan_calls(REQS, store)

    assert planned == [REQS[0], REQS[2]]


def test_fetch_calls_client_only_for_uncached_requests():
    store = FakeStore([cache_key(REQS[1])])
    client = FakeClient()

    n = fetch(REQS, store, client, yes=True)

    assert n == 2
    assert client.calls == [REQS[0], REQS[2]]
    assert store.frames[cache_key(REQS[0])]["clock"].dtype == pl.Struct(
        {"minutes": pl.Int64, "seconds": pl.Int64}
    )


def test_fetch_without_yes_raises_and_makes_no_calls():
    store = FakeStore()
    client = FakeClient()

    with pytest.raises(RuntimeError, match="--yes"):
        fetch(REQS, store, client, yes=False)

    assert client.calls == []
    assert store.frames == {}


def test_fetch_http_error_mid_run_stops_without_partial_write():
    store = FakeStore()
    client = FakeClient(fail_on=2)

    with pytest.raises(requests.HTTPError):
        fetch(REQS, store, client, yes=True)

    assert cache_key(REQS[0]) in store.frames
    assert cache_key(REQS[1]) not in store.frames
    assert client.calls == [REQS[0], REQS[1]]


def test_check_budget_over_limit_raises():
    with pytest.raises(CallBudgetExceeded):
        check_budget(n_calls=11, monthly_limit=10, remaining=None)


def test_check_budget_uses_remaining_when_lower():
    assert check_budget(n_calls=3, monthly_limit=1000, remaining=5) == 2
    with pytest.raises(CallBudgetExceeded):
        check_budget(n_calls=6, monthly_limit=1000, remaining=5)


class FakeResponse:
    def __init__(self, body, status=200):
        self.body = body
        self.status = status

    def raise_for_status(self):
        if self.status >= 400:
            raise requests.HTTPError(f"{self.status} Error")

    def json(self):
        return self.body


class FakeSession:
    def __init__(self, response):
        self.headers: dict[str, str] = {}
        self.response = response
        self.calls: list[tuple] = []

    def get(self, url, params=None, timeout=None):
        self.calls.append((url, params, timeout))
        return self.response


def test_client_get_sends_params_and_returns_rows():
    session = FakeSession(FakeResponse([{"id": 1}]))
    client = CFBDClient("SECRETVALUE123", session=session)

    rows = client.get(Request("drives", 2022, week=3, season_type="postseason"))

    assert rows == [{"id": 1}]
    assert session.calls == [
        (
            "https://api.collegefootballdata.com/drives",
            {"year": 2022, "seasonType": "postseason", "week": 3},
            60,
        )
    ]
    assert "SECRETVALUE123" not in repr(client)


def test_client_get_non_list_body_raises():
    client = CFBDClient("k", session=FakeSession(FakeResponse({"error": "x"})))

    with pytest.raises(ValueError):
        client.get(Request("plays", 2022))


def test_client_get_http_error_propagates():
    client = CFBDClient("k", session=FakeSession(FakeResponse([], status=429)))

    with pytest.raises(requests.HTTPError):
        client.get(Request("plays", 2022))


@pytest.mark.parametrize(
    ("body", "expected"),
    [({"patronLevel": 1, "remainingCalls": 4321.0}, 4321), (None, None)],
)
def test_remaining_calls_reads_info_endpoint(body, expected):
    session = FakeSession(FakeResponse(body))
    client = CFBDClient("k", session=session)

    assert client.remaining_calls() == expected
    assert session.calls[0][0] == "https://api.collegefootballdata.com/info"
