"""Play-level comparison of canonical API plays against canonical R2 plays."""

import polars as pl

DEFAULT_FIELDS = (
    "ppa",
    "offense_score",
    "defense_score",
    "period",
    "clock_minutes",
    "clock_seconds",
)
FLOAT_TOLERANCE = 1e-6

DIFF_SCHEMA = pl.Schema(
    {
        "id": pl.Int64,
        "game_id": pl.Int64,
        "field": pl.String,
        "api_value": pl.String,
        "r2_value": pl.String,
    }
)


def _mismatch(api: pl.Expr, r2: pl.Expr, is_float: bool) -> pl.Expr:
    """True where exactly one side is null, or both are set and differ."""
    if not is_float:
        return api.ne_missing(r2)
    differs = (api - r2).abs() > FLOAT_TOLERANCE
    return ((api.is_null() != r2.is_null()) | differs).fill_null(False)


def compare_plays(
    api: pl.DataFrame,
    r2: pl.DataFrame,
    fields: tuple[str, ...] = DEFAULT_FIELDS,
) -> dict:
    """Join canonical plays on ``id`` and report coverage and field mismatches.

    Returns a dict with:
      - ``per_game``: game_id, api_rows, r2_rows (0 where a side has no plays)
      - ``api_only_ids`` / ``r2_only_ids``: sorted play ids present on one side
      - ``matched_rows``: plays present on both sides
      - ``mismatch_counts``: {field: number of matched plays that differ}
      - ``diff``: long frame (id, game_id, field, api_value, r2_value), as strings
    """
    per_game = (
        api.group_by("game_id")
        .len("api_rows")
        .join(
            r2.group_by("game_id").len("r2_rows"),
            on="game_id",
            how="full",
            coalesce=True,
        )
        .with_columns(pl.col("api_rows", "r2_rows").fill_null(0))
        .sort("game_id")
    )
    matched = api.select("id", "game_id", *fields).join(
        r2.select("id", *fields), on="id", how="inner", suffix="_r2"
    )

    mismatch_counts: dict[str, int] = {}
    diffs = [pl.DataFrame(schema=DIFF_SCHEMA)]
    for field in fields:
        is_float = api.schema[field].is_float()
        rows = matched.filter(_mismatch(pl.col(field), pl.col(f"{field}_r2"), is_float))
        mismatch_counts[field] = rows.height
        diffs.append(
            rows.select(
                "id",
                "game_id",
                pl.lit(field).alias("field"),
                pl.col(field).cast(pl.String).alias("api_value"),
                pl.col(f"{field}_r2").cast(pl.String).alias("r2_value"),
            )
        )

    return {
        "per_game": per_game,
        "api_only_ids": api.join(r2, on="id", how="anti")["id"].sort().to_list(),
        "r2_only_ids": r2.join(api, on="id", how="anti")["id"].sort().to_list(),
        "matched_rows": matched.height,
        "mismatch_counts": mismatch_counts,
        "diff": pl.concat(diffs),
    }
