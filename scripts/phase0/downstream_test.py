"""Phase 0 downstream test: EP-based team ratings versus success rate and ypp.

Reads from the project bucket (never fetches; exits 1 listing any missing key):
  - derived/plays/v0/year=YYYY/part.parquet (scripts/phase0/build_plays.py)
  - external/cfbfastr/pbp/play_by_play_YYYY.parquet (scripts/phase0/fetch_external.py)
  - raw/cfbd/games/year=YYYY/season_type=both/part.parquet
    (scripts/phase0/fetch_cfbd.py)
for 2015-2019 and 2021-2025. Writes (unless --dry-run) margin predictions, mae
and paired parquet files plus summary.md under derived/downstream/v0/, and the
totals predictions, mae, paired and calibration parquet files under
derived/downstream/v0/totals/; prints the summary with the pre-registered
stop-rule verdict for margins and then for totals. Method notes are in the
``cfb_epa.downstream`` module docstring.

Run from the repo root as a module:
  uv run python -m scripts.phase0.downstream_test [--dry-run] [--bootstrap 2000]
"""

import argparse
import sys

import polars as pl

from cfb_epa import downstream, gap
from cfb_epa.cfbd import Request, cache_key
from cfb_epa.columns import API_GAMES, to_canonical
from cfb_epa.config import MissingEnvVar, load_settings
from cfb_epa.storage import ProjectStore
from scripts.phase0.build_plays import table_key

PREFIX = "derived/downstream/v0"
PLAYS_SCRIPT = "scripts/phase0/build_plays.py"
FETCH_EXTERNAL_SCRIPT = "scripts/phase0/fetch_external.py"
FETCH_CFBD_SCRIPT = "scripts/phase0/fetch_cfbd.py"
YEARS = tuple(year for years in gap.ERAS.values() for year in years)
PLAY_COLUMNS = (
    "game_id",
    "id",
    "season",
    "week",
    "is_regular_season",
    "game_class",
    "offense",
    "defense",
    "home",
    "away",
    "down",
    "distance",
    "yards_gained",
    "play_type",
    "flag_garbage_time",
    "ppa_api",
)
GAME_COLUMNS = (
    "id",
    "season",
    "week",
    "season_type",
    "neutral_site",
    "home_team",
    "away_team",
    "home_points",
    "away_points",
    "home_classification",
    "away_classification",
)


def cfbfastr_key(year: int) -> str:
    return f"external/cfbfastr/pbp/play_by_play_{year}.parquet"


def games_key(year: int) -> str:
    return cache_key(Request("games", year, season_type="both"))


def required_keys() -> dict[str, str]:
    """Every input key mapped to the script that produces it."""
    keys = {}
    for year in YEARS:
        keys[table_key(year)] = PLAYS_SCRIPT
        keys[cfbfastr_key(year)] = FETCH_EXTERNAL_SCRIPT
        keys[games_key(year)] = FETCH_CFBD_SCRIPT
    return keys


def missing_inputs(project) -> dict[str, str]:
    return {k: s for k, s in required_keys().items() if not project.exists(k)}


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--dry-run", action="store_true", help="compute and print; write nothing"
    )
    parser.add_argument("--bootstrap", type=int, default=2000, metavar="N")
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument(
        "--ridge-lambda", type=float, default=downstream.RIDGE_LAMBDA, metavar="L"
    )
    args = parser.parse_args(argv)
    if args.bootstrap < 1 or args.ridge_lambda <= 0:
        parser.error("--bootstrap and --ridge-lambda must be positive")
    return args


def load_inputs(project) -> tuple[pl.DataFrame, pl.DataFrame, pl.DataFrame]:
    """(plays, cfbfastR EPA, canonical games); each file narrowed on read."""
    plays = pl.concat(
        [project.get_parquet(table_key(y)).select(PLAY_COLUMNS) for y in YEARS],
        how="vertical_relaxed",
    )
    fastr = pl.concat(
        [
            project.get_parquet(cfbfastr_key(y)).select(
                pl.col("game_id", "id").cast(pl.Int64), pl.col("EPA").cast(pl.Float64)
            )
            for y in YEARS
        ]
    )
    games = pl.concat(
        [
            to_canonical(project.get_parquet(games_key(y)), API_GAMES).select(
                GAME_COLUMNS
            )
            for y in YEARS
        ]
    )
    return plays, fastr, games


# --- markdown summary -----------------------------------------------------------


def _table(df: pl.DataFrame) -> list[str]:
    def cell(value) -> str:
        if isinstance(value, float):
            return f"{value:.3f}"
        return "" if value is None else str(value)

    lines = ["| " + " | ".join(df.columns) + " |", "|" + "---|" * df.width]
    lines += ["| " + " | ".join(cell(v) for v in row) + " |" for row in df.rows()]
    return lines


def markdown(result: downstream.DownstreamResult, args: argparse.Namespace) -> str:
    lines = [
        "# Phase 0 downstream test",
        "",
        f"Ridge λ={args.ridge_lambda}, bootstrap B={args.bootstrap} over (season, "
        f"week) blocks (seed {args.seed}). Scored: regular-season FBS-FBS games, "
        f"weeks {downstream.FIRST_PREDICTION_WEEK}+, every season except "
        f"{downstream.BURN_IN_SEASON} (burn-in).",
        "",
        "## Eligible plays dropped for a missing ppa_api or cfbfastR EPA",
        "",
        *_table(result.drops),
        "",
        "## Margin MAE (points)",
        "",
        *_table(result.mae),
        "",
        "## Paired ΔMAE = MAE(source) − MAE(baseline), 95% block-bootstrap CI",
        "",
        *_table(result.paired),
        "",
        result.verdict_line,
        "",
        "## Totals",
        "",
        "Index t = (off_home + def_away) + (off_away + def_home); predicted total "
        "= c × t + d, (c, d) per source by walk-forward OLS with intercept on "
        "strictly earlier weeks. The mean_total row (mean of earlier known totals) "
        "is context only, outside the paired test and verdict. Per-play metrics "
        "carry no pace information.",
        "",
        "### Total-points MAE",
        "",
        *_table(result.totals_mae),
        "",
        "### Paired ΔMAE = MAE(source) − MAE(baseline), 95% block-bootstrap CI",
        "",
        *_table(result.totals_paired),
        "",
        "### Calibration: SD of predicted vs actual totals, slope of actual on "
        "predicted",
        "",
        *_table(result.totals_calibration),
        "",
        result.totals_verdict_line,
    ]
    return "\n".join(lines)


# --- entry point -----------------------------------------------------------------


def main(argv=None, *, settings=None, project=None) -> int:
    args = parse_args(argv)
    if project is None:
        if settings is None:
            try:
                settings = load_settings()
            except (MissingEnvVar, ValueError) as exc:
                print(f"error: {exc}", file=sys.stderr)
                return 2
        project = ProjectStore(settings.project)

    missing = missing_inputs(project)
    if missing:
        print(
            f"{len(missing)} input key(s) missing from the project bucket:\n"
            + "\n".join(f"  {key}  (run {script})" for key, script in missing.items())
            + "\nThis script never fetches.",
            file=sys.stderr,
        )
        return 1

    result = downstream.run_downstream(
        *load_inputs(project),
        lam=args.ridge_lambda,
        n_boot=args.bootstrap,
        seed=args.seed,
    )
    summary = markdown(result, args)
    print(summary)
    if args.dry_run:
        print("\n--dry-run: nothing written")
        return 0
    for name in ("predictions", "mae", "paired"):
        project.put_parquet(f"{PREFIX}/{name}.parquet", getattr(result, name))
    for name in ("predictions", "mae", "paired", "calibration"):
        project.put_parquet(
            f"{PREFIX}/totals/{name}.parquet", getattr(result, f"totals_{name}")
        )
    project.put(f"{PREFIX}/summary.md", summary.encode())
    print(
        f"\nWrote {PREFIX}/{{predictions,mae,paired}}.parquet, "
        f"{PREFIX}/totals/{{predictions,mae,paired,calibration}}.parquet "
        "and summary.md"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
