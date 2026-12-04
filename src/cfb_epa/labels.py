"""Next-score labels for expected-points modeling.

Each regulation play is labeled with the next scoring event in the same game and
half (inclusive of the play itself), from the point of view of that play's offense.
Every touchdown counts 7 points (PAT simplification). Overtime plays are dropped.
"""

from __future__ import annotations

import polars as pl

TD, FG, SAFETY = "TD", "FG", "SAFETY"
KIND_POINTS: dict[str, int] = {TD: 7, FG: 3, SAFETY: 2}

NO_SCORE = "NO_SCORE"
POINTS: dict[str, int] = {
    **{f"OFF_{kind}": pts for kind, pts in KIND_POINTS.items()},
    **{f"DEF_{kind}": -pts for kind, pts in KIND_POINTS.items()},
    NO_SCORE: 0,
}
SCORE_CLASS = pl.Enum(list(POINTS))

PLAY_COLUMNS = ("game_id", "play_id", "period", "play_seq", "offense", "defense")
EVENT_COLUMNS = ("game_id", "period", "play_seq", "scoring_team", "kind")
LAST_REGULATION_PERIOD = 4


def half_of(period: pl.Expr) -> pl.Expr:
    """Half (1 or 2) for regulation periods; null for overtime (period >= 5)."""
    return (
        pl.when(period <= 2)
        .then(1)
        .when(period <= LAST_REGULATION_PERIOD)
        .then(2)
        .cast(pl.Int8)
    )


def _require_columns(df: pl.DataFrame, required: tuple[str, ...], name: str) -> None:
    missing = [col for col in required if col not in df.columns]
    if missing:
        raise ValueError(f"{name} is missing required columns: {missing}")


def _regulation(df: pl.DataFrame) -> pl.DataFrame:
    return df.with_columns(
        pl.col("game_id").cast(pl.Int64),
        pl.col("play_seq").cast(pl.Int64),
        half=half_of(pl.col("period")),
    ).filter(pl.col("half").is_not_null())


def label_next_score(plays: pl.DataFrame, events: pl.DataFrame) -> pl.DataFrame:
    """Label regulation plays with the next score in the same game and half.

    Returns ``plays`` without overtime rows, in input order, plus ``half``,
    ``next_score_class`` (one of ``POINTS``) and ``next_score_points``.
    Raises ValueError on missing columns, unknown event kinds, or an event whose
    scoring team is neither the play's offense nor its defense.
    """
    _require_columns(plays, PLAY_COLUMNS, "plays")
    _require_columns(events, EVENT_COLUMNS, "events")
    bad_kinds = set(events["kind"].unique().to_list()) - set(KIND_POINTS)
    if bad_kinds:
        raise ValueError(f"events has unknown kinds: {sorted(bad_kinds, key=str)}")
    if events.select("game_id", "play_seq").is_duplicated().any():
        raise ValueError("events has more than one event at the same game_id/play_seq")

    row, next_team, next_kind = "__row", "__next_scoring_team", "__next_kind"
    next_events = _regulation(events).select(
        "game_id",
        "half",
        "play_seq",
        pl.col("scoring_team").alias(next_team),
        pl.col("kind").alias(next_kind),
    )
    joined = (
        _regulation(plays.with_row_index(row))
        .sort("play_seq")
        .join_asof(
            next_events.sort("play_seq"),
            on="play_seq",
            by=["game_id", "half"],
            strategy="forward",
            check_sortedness=False,
        )
        .sort(row)
    )

    team = pl.col(next_team)
    side = (
        pl.when(team == pl.col("offense"))
        .then(pl.lit("OFF_"))
        .when(team == pl.col("defense"))
        .then(pl.lit("DEF_"))
    )
    mismatched = joined.filter(team.is_not_null() & side.is_null())
    if mismatched.height:
        first = mismatched.row(0, named=True)
        raise ValueError(
            f"scoring team {first[next_team]!r} is neither offense nor defense "
            f"for game_id={first['game_id']} play_id={first['play_id']} "
            f"({mismatched.height} plays affected)"
        )

    score_class = pl.coalesce(side + pl.col(next_kind), pl.lit(NO_SCORE))
    return joined.with_columns(
        next_score_class=score_class.cast(SCORE_CLASS),
        next_score_points=score_class.replace_strict(POINTS, return_dtype=pl.Int64),
    ).drop(row, next_team, next_kind)
