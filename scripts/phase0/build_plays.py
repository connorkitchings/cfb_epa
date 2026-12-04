"""Build the unified v0 play table with next-score labels and data-quality reports.

Reads plays from the source bucket (2019, 2021-2025) and from the CFBD cache in
the project bucket (plays 2015-2018; drives and games for every season). For the
source-bucket years, CFBD's current ppa is overlaid from the --ppa-refresh cache
as ``ppa_api`` (``ppa`` stays the source-bucket value, also kept as
``ppa_r2_capture``); for 2015-2018 ``ppa_api`` is ``ppa`` and ``ppa_r2_capture``
is null. Never fetches: if any needed cache key is missing it lists them and
exits 1. Writes (unless --dry-run):
  - derived/plays/v0/year=YYYY/part.parquet: the play table, one file per season
  - derived/plays/v0/dq_report.parquet: per-season data-quality counts
  - derived/plays/v0/play_type_audit.parquet: play_type x offense==drive offense
  - derived/plays/v0/ppa_overlay.parquet: per-season API vs source-bucket ppa
and prints a markdown summary.

Run from the repo root as a module (it reuses fetch_cfbd's request plan):
  uv run python -m scripts.phase0.build_plays [--years 2023] [--dry-run]
"""

import argparse
import io
import sys
from concurrent.futures import ThreadPoolExecutor

import polars as pl

from cfb_epa.cfbd import cache_key
from cfb_epa.columns import API_DRIVES, API_GAMES, API_PLAYS, R2_PLAYS, to_canonical
from cfb_epa.config import MissingEnvVar, load_settings
from cfb_epa.plays import PPA_OVERLAY_REPORT, BuildResult, build, overlay_api_ppa
from cfb_epa.storage import ProjectStore, SourceStore
from scripts.phase0.fetch_cfbd import (
    EXCLUDED_YEAR,
    PLAY_YEARS,
    SEASON_YEARS,
    build_requests,
    ppa_refresh_requests,
)

PREFIX = "derived/plays/v0"
DQ_KEY = f"{PREFIX}/dq_report.parquet"
AUDIT_KEY = f"{PREFIX}/play_type_audit.parquet"
PPA_OVERLAY_KEY = f"{PREFIX}/ppa_overlay.parquet"
READ_THREADS = 16


def table_key(year: int) -> str:
    return f"{PREFIX}/year={year}/part.parquet"


def _years(raw: str) -> list[int]:
    try:
        years = [int(part) for part in raw.split(",")]
    except ValueError:
        raise argparse.ArgumentTypeError(f"expected comma-separated years: {raw}")
    if EXCLUDED_YEAR in years:
        raise argparse.ArgumentTypeError(
            f"{EXCLUDED_YEAR} is excluded from this project"
        )
    unknown = sorted(set(years) - set(SEASON_YEARS))
    if unknown:
        raise argparse.ArgumentTypeError(f"no data planned for {unknown}")
    return sorted(set(years))


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--years", type=_years, default=list(SEASON_YEARS))
    parser.add_argument(
        "--dry-run", action="store_true", help="build and summarize; write nothing"
    )
    return parser.parse_args(argv)


def _refresh_requests(years: list[int]):
    return ppa_refresh_requests(y for y in years if y not in PLAY_YEARS)


def missing_cache_keys(project, years: list[int]) -> list[str]:
    """Cache keys (plays 2015-2018, drives, games, and the ppa-refresh plays for
    source-bucket years) not yet in the project bucket."""
    requests = [*build_requests(years=years), *_refresh_requests(years)]
    return [cache_key(r) for r in requests if not project.exists(cache_key(r))]


def _read_cached(project, requests, source) -> pl.DataFrame:
    return pl.concat(
        [to_canonical(project.get_parquet(cache_key(r)), source) for r in requests]
    )


def _source_plays(source, year: int) -> pl.DataFrame:
    keys = [
        key
        for key in source.list(f"raw/plays/year={year}/")
        if key.endswith("/data.parquet")
    ]
    if not keys:
        raise FileNotFoundError(f"no source-bucket plays for {year}")

    def read(key: str) -> pl.DataFrame:
        return to_canonical(pl.read_parquet(io.BytesIO(source.get(key))), R2_PLAYS)

    with ThreadPoolExecutor(READ_THREADS) as pool:
        return pl.concat(pool.map(read, keys))


def load_plays(source, project, years: list[int]) -> tuple[pl.DataFrame, pl.DataFrame]:
    """(plays with ``season``, ``ppa_api`` and ``ppa_r2_capture``; overlay report)."""
    frames, reports = [], []
    for year in years:
        season = pl.lit(year, pl.Int64).alias("season")
        if year in PLAY_YEARS:
            requests = build_requests(only="plays", years=[year])
            plays = _read_cached(project, requests, API_PLAYS).with_columns(
                season,
                ppa_api=pl.col("ppa"),
                ppa_r2_capture=pl.lit(None, pl.Float64),
            )
        else:
            refresh = _read_cached(project, _refresh_requests([year]), API_PLAYS)
            plays, report = overlay_api_ppa(
                _source_plays(source, year).with_columns(season),
                refresh.with_columns(season),
            )
            reports.append(report)
        frames.append(plays)
    overlay = pl.concat([pl.DataFrame(schema=PPA_OVERLAY_REPORT), *reports])
    return pl.concat(frames), overlay


def markdown(result: BuildResult, overlay: pl.DataFrame) -> str:
    dq = result.dq
    columns = [c for c in dq.columns if c != "season"]
    lines = [
        "# v0 play table build",
        "",
        "| metric | " + " | ".join(str(s) for s in dq["season"]) + " |",
        "|---|" + "---|" * dq.height,
    ]
    for column in columns:
        values = dq[column].to_list()
        cells = [f"{v:.3f}" if isinstance(v, float) else str(v) for v in values]
        lines.append(f"| {column} | " + " | ".join(cells) + " |")
    unmapped = result.unmapped.group_by("play_type").len().sort("len", descending=True)
    status = result.drive_check.group_by("status").len().sort("len", descending=True)
    lines += [
        "",
        "Unmapped scoring plays by play_type: "
        + (", ".join(f"{t} {n}" for t, n in unmapped.rows()) or "none"),
        "",
        "Event vs drive-result check: "
        + (", ".join(f"{s} {n}" for s, n in status.rows()) or "no events"),
        "",
        "PPA overlay (CFBD API ppa vs source-bucket capture):",
        "",
        "| " + " | ".join(overlay.columns) + " |",
        "|" + "---|" * overlay.width,
        *("| " + " | ".join(str(v) for v in row) + " |" for row in overlay.rows()),
    ]
    return "\n".join(lines)


def main(argv=None, *, settings=None, source=None, project=None) -> int:
    args = parse_args(argv)
    if source is None or project is None:
        if settings is None:
            try:
                settings = load_settings()
            except (MissingEnvVar, ValueError) as exc:
                print(f"error: {exc}", file=sys.stderr)
                return 2
        source = source or SourceStore(settings.source)
        project = project or ProjectStore(settings.project)

    missing = missing_cache_keys(project, args.years)
    if missing:
        print(
            f"{len(missing)} CFBD cache key(s) missing from the project bucket:\n"
            + "\n".join(f"  {key}" for key in missing)
            + "\nRun `scripts/phase0/fetch_cfbd.py --yes` (and with --ppa-refresh) "
            "first; this build never fetches.",
            file=sys.stderr,
        )
        return 1

    plays, overlay = load_plays(source, project, args.years)
    result = build(
        plays,
        _read_cached(project, build_requests("games", args.years), API_GAMES),
        _read_cached(project, build_requests("drives", args.years), API_DRIVES),
    )
    print(markdown(result, overlay))
    if args.dry_run:
        print("\n--dry-run: nothing written")
        return 0
    for (year,), part in result.table.partition_by("season", as_dict=True).items():
        project.put_parquet(table_key(year), part)
    project.put_parquet(DQ_KEY, result.dq)
    project.put_parquet(AUDIT_KEY, result.audit)
    project.put_parquet(PPA_OVERLAY_KEY, overlay)
    print(
        f"\nWrote {PREFIX}/year=*/part.parquet, {DQ_KEY}, {AUDIT_KEY} and "
        f"{PPA_OVERLAY_KEY}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
