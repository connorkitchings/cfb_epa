"""Compare cached CFBD API plays with the source bucket's raw plays for 2023 weeks.

Reads only: the API plays must already be cached by
``fetch_cfbd.py --crosscheck-2023 --yes``. Writes two parquet files to the
project bucket and prints a markdown summary:
  - derived/qa/crosscheck_2023_diff.parquet: long diff
    (id, game_id, field, api_value, r2_value)
  - derived/qa/crosscheck_2023_games.parquet: one row per game
    (game_id, api_rows, r2_rows, api_only, r2_only, mismatched_values)
"""

import argparse
import io
import sys

import polars as pl

from cfb_epa.cfbd import Request, cache_key
from cfb_epa.columns import API_PLAYS, R2_PLAYS, to_canonical
from cfb_epa.config import load_settings
from cfb_epa.crosscheck import compare_plays
from cfb_epa.storage import ProjectStore, SourceStore

YEAR = 2023
DEFAULT_WEEKS = (3, 8, 12)
DIFF_KEY = "derived/qa/crosscheck_2023_diff.parquet"
GAMES_KEY = "derived/qa/crosscheck_2023_games.parquet"


def _weeks(raw: str) -> list[int]:
    return [int(part) for part in raw.split(",")]


def api_plays(project, weeks: list[int]) -> pl.DataFrame:
    keys = [cache_key(Request("plays", YEAR, week=w)) for w in weeks]
    return pl.concat(to_canonical(project.get_parquet(k), API_PLAYS) for k in keys)


def r2_plays(source, week: int) -> pl.DataFrame:
    keys = [
        key
        for key in source.list(f"raw/plays/year={YEAR}/week={week}/")
        if key.endswith("/data.parquet")
    ]
    if not keys:
        raise FileNotFoundError(f"no source plays for {YEAR} week {week}")
    return pl.concat(
        to_canonical(pl.read_parquet(io.BytesIO(source.get(key))), R2_PLAYS)
        for key in keys
    )


def game_summary(api: pl.DataFrame, r2: pl.DataFrame, result: dict) -> pl.DataFrame:
    def per_game(frame: pl.DataFrame, ids: list[int], name: str) -> pl.DataFrame:
        return frame.filter(pl.col("id").is_in(ids)).group_by("game_id").len(name)

    summary = result["per_game"]
    for extra in (
        per_game(api, result["api_only_ids"], "api_only"),
        per_game(r2, result["r2_only_ids"], "r2_only"),
        result["diff"].group_by("game_id").len("mismatched_values"),
    ):
        summary = summary.join(extra, on="game_id", how="left")
    return summary.fill_null(0).sort("game_id")


def markdown(weeks: list[int], result: dict, games: pl.DataFrame) -> str:
    lines = [
        f"# CFBD API vs R2 plays, {YEAR} weeks {', '.join(map(str, weeks))}",
        "",
        f"- games: {games.height}",
        f"- plays matched on id: {result['matched_rows']}",
        f"- plays only in API: {len(result['api_only_ids'])}",
        f"- plays only in R2: {len(result['r2_only_ids'])}",
        f"- games with differing row counts: "
        f"{games.filter(pl.col('api_rows') != pl.col('r2_rows')).height}",
        "",
        "| field | mismatches |",
        "|---|---|",
        *(f"| {f} | {n} |" for f, n in result["mismatch_counts"].items()),
    ]
    return "\n".join(lines)


def main(argv=None, *, settings=None, source=None, project=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--weeks", type=_weeks, default=list(DEFAULT_WEEKS))
    args = parser.parse_args(argv)

    if source is None or project is None:
        settings = settings or load_settings()
        source = source or SourceStore(settings.source)
        project = project or ProjectStore(settings.project)

    missing = [
        w
        for w in args.weeks
        if not project.exists(cache_key(Request("plays", YEAR, week=w)))
    ]
    if missing:
        print(
            f"Cached API plays missing for {YEAR} week(s) {missing}. Run "
            f"`scripts/phase0/fetch_cfbd.py --crosscheck-2023 --weeks "
            f"{','.join(map(str, args.weeks))} --yes` first.",
            file=sys.stderr,
        )
        return 1

    api = api_plays(project, args.weeks)
    r2 = pl.concat(r2_plays(source, w) for w in args.weeks)
    result = compare_plays(api, r2)
    games = game_summary(api, r2, result)

    project.put_parquet(DIFF_KEY, result["diff"])
    project.put_parquet(GAMES_KEY, games)
    print(markdown(args.weeks, result, games))
    print(f"\nWrote {DIFF_KEY} and {GAMES_KEY}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
