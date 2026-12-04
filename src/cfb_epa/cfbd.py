"""CollegeFootballData API client with a parquet cache in the project bucket.

Every call is gated: cached requests are skipped, the monthly budget is checked,
and fetching requires an explicit ``yes=True``. Any error stops the run.
"""

import io
import json
from collections.abc import Iterable
from dataclasses import dataclass

import polars as pl
import requests

from cfb_epa.storage import ProjectStore

BASE_URL = "https://api.collegefootballdata.com"
ENDPOINTS = ("plays", "drives", "games", "lines")
SEASON_TYPES = ("regular", "postseason", "both")


@dataclass(frozen=True)
class Request:
    endpoint: str
    year: int
    week: int | None = None
    season_type: str = "regular"

    def __post_init__(self) -> None:
        if self.endpoint not in ENDPOINTS:
            raise ValueError(f"endpoint must be one of {ENDPOINTS}")
        if self.season_type not in SEASON_TYPES:
            raise ValueError(f"season_type must be one of {SEASON_TYPES}")


def cache_key(req: Request) -> str:
    """Project-bucket key for a request's cached response."""
    week = f"week={req.week}/" if req.week is not None else ""
    return (
        f"raw/cfbd/{req.endpoint}/year={req.year}/"
        f"season_type={req.season_type}/{week}part.parquet"
    )


class CFBDClient:
    def __init__(
        self,
        api_key: str,
        session: requests.Session | None = None,
        base_url: str = BASE_URL,
    ) -> None:
        self._session = session or requests.Session()
        self._session.headers["Authorization"] = f"Bearer {api_key}"
        self._base_url = base_url.rstrip("/")

    def __repr__(self) -> str:
        return f"CFBDClient(base_url={self._base_url!r})"

    def _get_json(self, path: str, params: dict | None = None):
        response = self._session.get(
            f"{self._base_url}/{path}", params=params, timeout=60
        )
        response.raise_for_status()
        return response.json()

    def get(self, req: Request) -> list[dict]:
        params = {"year": req.year, "seasonType": req.season_type}
        if req.week is not None:
            params["week"] = req.week
        body = self._get_json(req.endpoint, params)
        if not isinstance(body, list):
            raise ValueError(
                f"Expected a JSON list from /{req.endpoint}, got {type(body).__name__}"
            )
        return body

    def remaining_calls(self) -> int | None:
        """Remaining monthly calls from ``GET /info`` (``remainingCalls``).

        Returns None when the API reports no value (unauthenticated or unlimited).
        """
        info = self._get_json("info")
        if not isinstance(info, dict) or info.get("remainingCalls") is None:
            return None
        return int(info["remainingCalls"])


class CallBudgetExceeded(RuntimeError):  # noqa: N818 (name fixed by interface)
    """Planned calls exceed the available monthly budget."""


def check_budget(n_calls: int, monthly_limit: int, remaining: int | None) -> int:
    """Return headroom after ``n_calls``; raise if they exceed what is available."""
    available = monthly_limit if remaining is None else min(monthly_limit, remaining)
    if n_calls > available:
        raise CallBudgetExceeded(
            f"{n_calls} calls planned but only {available} available this month"
        )
    return available - n_calls


def plan_calls(requests: Iterable[Request], store: ProjectStore) -> list[Request]:
    """Return the requests whose responses are not yet cached in ``store``."""
    requests = list(requests)
    uncached = [req for req in requests if not store.exists(cache_key(req))]
    print(
        f"{len(uncached)} uncached request(s) to fetch; "
        f"{len(requests) - len(uncached)} cached and skipped"
    )
    return uncached


def _to_frame(rows: list[dict]) -> pl.DataFrame:
    if not rows:
        return pl.DataFrame()
    parse_errors = (pl.exceptions.PolarsError, TypeError, ValueError)
    try:
        return pl.DataFrame(rows)
    except parse_errors:
        pass
    try:
        return pl.from_dicts(rows, infer_schema_length=None)
    except parse_errors:
        # Mixed int/float inside nested structs (e.g. /lines spreads) defeats
        # from_dicts; polars' JSON reader widens to a common supertype instead.
        return pl.read_json(io.StringIO(json.dumps(rows)))


def fetch(
    requests: Iterable[Request],
    store: ProjectStore,
    client: CFBDClient,
    *,
    yes: bool,
) -> int:
    """Fetch and cache each uncached request in order; return the number fetched.

    Any exception stops the run and propagates. A response is written only after
    it has been fully received and parsed, so failures never leave partial files.
    """
    if not yes:
        raise RuntimeError("Fetching from CFBD requires explicit --yes")
    fetched = 0
    for req in requests:
        key = cache_key(req)
        if store.exists(key):
            continue
        df = _to_frame(client.get(req))
        store.put_parquet(key, df)
        fetched += 1
    return fetched
