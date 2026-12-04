"""Plan, budget-check and (with --yes) fetch Phase 0 CFBD responses into R2.

Default request list:
  - plays 2015-2018: regular-season weeks 1-16, plus postseason week 1
    (CFBD numbers the whole bowl/playoff slate as week 1; see the cfbfastR
    ``cfbd_pbp_data`` docs). Plays for 2019 and 2021+ come from the source bucket.
  - drives and games 2015-2019 and 2021-2025: one season_type="both" call each.
2020 is never requested.

Alternative lists (each replaces the default one):
  --crosscheck-2023: 2023 regular-season plays for --weeks.
  --ppa-refresh: plays for 2019 and 2021-2025 (same weeks as above), used only to
    overlay CFBD's current ppa on the source-bucket plays.
  --lines: betting lines 2015-2018, one season_type="both" call each.

--dry-run makes zero CFBD requests: it only checks which cache keys exist in the
project bucket and compares the uncached count with CFBD_MONTHLY_CALL_LIMIT.
--yes also checks the live remaining quota (GET /info) before fetching.
"""

import argparse
import sys
from collections.abc import Iterable

from cfb_epa.cfbd import (
    CallBudgetExceeded,
    CFBDClient,
    Request,
    check_budget,
    fetch,
    plan_calls,
)
from cfb_epa.config import MissingEnvVar, load_settings
from cfb_epa.storage import ProjectStore

EXCLUDED_YEAR = 2020
PLAY_YEARS = (2015, 2016, 2017, 2018)
SEASON_YEARS = (2015, 2016, 2017, 2018, 2019, 2021, 2022, 2023, 2024, 2025)
PPA_REFRESH_YEARS = (2019, 2021, 2022, 2023, 2024, 2025)
LINES_YEARS = PLAY_YEARS
REGULAR_WEEKS = range(1, 17)
POSTSEASON_WEEK = 1
CROSSCHECK_YEAR = 2023
CROSSCHECK_WEEKS = (3, 8, 12)


def plays_requests(years: Iterable[int]) -> list[Request]:
    """Plays for regular-season weeks 1-16 and postseason week 1 of each year."""
    years = list(years)
    return [
        *(
            Request("plays", year, week=week, season_type="regular")
            for year in years
            for week in REGULAR_WEEKS
        ),
        *(
            Request("plays", year, week=POSTSEASON_WEEK, season_type="postseason")
            for year in years
        ),
    ]


def build_requests(
    only: str | None = None, years: list[int] | None = None
) -> list[Request]:
    """The default Phase 0 request list, optionally filtered by endpoint/years."""
    requests = [
        *plays_requests(PLAY_YEARS),
        *(
            Request(endpoint, year, season_type="both")
            for endpoint in ("drives", "games")
            for year in SEASON_YEARS
        ),
    ]
    return [
        req
        for req in requests
        if (only is None or req.endpoint == only)
        and (years is None or req.year in years)
    ]


def crosscheck_requests(weeks: list[int]) -> list[Request]:
    """2023 regular-season plays for the weeks compared against the R2 copy."""
    return [
        Request("plays", CROSSCHECK_YEAR, week=week, season_type="regular")
        for week in weeks
    ]


def ppa_refresh_requests(years: Iterable[int] = PPA_REFRESH_YEARS) -> list[Request]:
    """Plays for source-bucket years, fetched only for their current ppa."""
    years = list(years)
    if EXCLUDED_YEAR in years:
        raise ValueError(f"{EXCLUDED_YEAR} is excluded from this project")
    return plays_requests(years)


def lines_requests() -> list[Request]:
    """Betting lines for the CFBD-cache play years, one whole-season call each."""
    return [Request("lines", year, season_type="both") for year in LINES_YEARS]


def _int_list(raw: str) -> list[int]:
    try:
        return [int(part) for part in raw.split(",")]
    except ValueError:
        raise argparse.ArgumentTypeError(f"expected comma-separated integers: {raw}")


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--dry-run", action="store_true", help="plan only, no fetch")
    mode.add_argument("--yes", action="store_true", help="fetch uncached requests")
    parser.add_argument("--only", choices=("plays", "drives", "games"))
    parser.add_argument("--years", type=_int_list, help="e.g. 2015,2016")
    request_list = parser.add_mutually_exclusive_group()
    request_list.add_argument(
        "--crosscheck-2023",
        action="store_true",
        help="request 2023 regular-season plays for --weeks instead of the main list",
    )
    request_list.add_argument(
        "--ppa-refresh",
        action="store_true",
        help="request 2019 and 2021-2025 plays (for their current ppa) instead",
    )
    request_list.add_argument(
        "--lines",
        action="store_true",
        help="request 2015-2018 betting lines instead of the main list",
    )
    parser.add_argument(
        "--weeks",
        type=_int_list,
        default=list(CROSSCHECK_WEEKS),
        help="weeks for --crosscheck-2023 (default 3,8,12)",
    )
    args = parser.parse_args(argv)
    if args.years and EXCLUDED_YEAR in args.years:
        parser.error(f"{EXCLUDED_YEAR} is excluded from this project")
    alternative = next(
        (
            flag
            for flag in ("crosscheck_2023", "ppa_refresh", "lines")
            if getattr(args, flag)
        ),
        None,
    )
    if alternative and (args.only or args.years):
        flag = "--" + alternative.replace("_", "-")
        parser.error(f"{flag} cannot be combined with --only/--years")
    if any(week not in REGULAR_WEEKS for week in args.weeks):
        parser.error(f"--weeks must be within 1-{REGULAR_WEEKS[-1]}")
    return args


def main(argv=None, *, settings=None, store=None, client=None) -> int:
    args = parse_args(argv)
    if settings is None:
        try:
            settings = load_settings()
        except (MissingEnvVar, ValueError) as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 2
    store = store if store is not None else ProjectStore(settings.project)
    limit = settings.cfbd_monthly_call_limit

    if args.crosscheck_2023:
        requests = crosscheck_requests(args.weeks)
    elif args.ppa_refresh:
        requests = ppa_refresh_requests()
    elif args.lines:
        requests = lines_requests()
    else:
        requests = build_requests(args.only, args.years)
    print(f"{len(requests)} request(s) in the list")
    planned = plan_calls(requests, store)

    try:
        headroom = check_budget(len(planned), limit, remaining=None)
        print(f"calls={len(planned)} limit={limit} headroom={headroom}")
        if args.dry_run or not planned:
            return 0
        client = client if client is not None else CFBDClient(settings.cfbd_api_key)
        remaining = client.remaining_calls()
        headroom = check_budget(len(planned), limit, remaining)
        print(f"remaining={remaining} headroom_after_fetch={headroom}")
    except CallBudgetExceeded as exc:
        print(f"Refusing to fetch: {exc}", file=sys.stderr)
        return 1

    fetched = fetch(planned, store, client, yes=True)
    print(f"Fetched and cached {fetched} response(s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
