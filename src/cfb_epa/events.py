"""Scoring events, try (PAT / two-point) results and final-score reconciliation.

Scoring events come from an explicit play_type map; the scoring team is never
inferred from running-score changes (CFBD running scores sometimes go down).

Attribution, verified on the source-bucket plays (2019, 2021-2025): on every
return / blocked-kick touchdown CFBD lists the *kicking or turning-over* team as
the play's offense, so the scoring team is the play's defense. On kickoff and
punt return TDs the next kickoff is made by the play's defense (the scorer), and
play_text names the returner from the defense. A safety is scored by the play's
defense.

Try plays (extra points, two-point tries, defensive two-point returns) are not
next-score events. Their results are read from play_text, either embedded in the
touchdown row ("(Name KICK)", "(Two-Point Conversion failed)", "kick attempt
good") or from a separate try row, and only feed the final-score reconciliation.
"""

import polars as pl

from cfb_epa.labels import FG, SAFETY, TD

OFFENSE, DEFENSE = "offense", "defense"

SCORING_PLAY_TYPES: dict[str, tuple[str, str]] = {
    # play_type: (scoring side relative to the play's offense, kind)
    "Passing Touchdown": (OFFENSE, TD),
    "Rushing Touchdown": (OFFENSE, TD),
    "Field Goal Good": (OFFENSE, FG),
    "Interception Return Touchdown": (DEFENSE, TD),
    "Fumble Return Touchdown": (DEFENSE, TD),
    "Kickoff Return Touchdown": (DEFENSE, TD),
    "Punt Return Touchdown": (DEFENSE, TD),
    "Blocked Punt Touchdown": (DEFENSE, TD),
    "Blocked Field Goal Touchdown": (DEFENSE, TD),
    "Missed Field Goal Return Touchdown": (DEFENSE, TD),
    "Safety": (DEFENSE, SAFETY),
}
"""Every scoring play_type seen in the source bucket, plus none invented."""

TRY_PLAY_TYPES = frozenset(
    {
        "Two Point Pass",
        "Two Point Rush",
        "Defensive 2pt Conversion",
        "Extra Point Good",
        "Extra Point Missed",
    }
)
"""play_types that are always a try, never a next-score event."""

EVENT_POINTS = {TD: 6, FG: 3, SAFETY: 2}

XP_GOOD, XP_MISS = "XP_GOOD", "XP_MISS"
TWO_GOOD, TWO_FAIL, DEF_TWO = "TWO_GOOD", "TWO_FAIL", "DEF_TWO"
TRY_POINTS: dict[str, tuple[str, int]] = {
    # try result: (side relative to the touchdown team, points)
    XP_GOOD: (OFFENSE, 1),
    TWO_GOOD: (OFFENSE, 2),
    DEF_TWO: (DEFENSE, 2),
}

# A whole row that is a try (not a TD with an embedded try), in either feed:
# "A.Felkins extra point is good.", "TWO-POINT CONVERSION ATTEMPT. ...",
# "Michael Carter two-point rush attempt failed", "... defensive PAT conversion".
_TRY_ROW = (
    r"extra point is |two-point conversion attempt\.|two-point (pass|rush) attempt"
    r"|defensive pat|return for defensive|conversion is no good"
)
# Ordered most specific first; the first matching pattern wins.
_TRY_PATTERNS: tuple[tuple[str, str], ...] = (
    (
        DEF_TWO,
        r"defensive pat|defensive two-point|defensive 2pt|return for defensive"
        r"|defensive conversion recovery succeeds",
    ),
    (
        TWO_FAIL,
        r"two-point[^()]*?(failed|fails|no good)|conversion (failed|is no good)"
        r"|two-point (pass|rush) attempt failed",
    ),
    (
        TWO_GOOD,
        r"for two-point conversion|two-point conversion\)|two-point attempt succeeds"
        r"|two-point conversion \w+ attempt good",
    ),
    (
        XP_MISS,
        r"pat (missed|blocked|failed)|kick attempt (failed|blocked|missed|no good)"
        r"|extra point is (no good|blocked)|kick\) (missed|blocked|no good)",
    ),
    (XP_GOOD, r"\bkick\)|kick attempt (is )?good|extra point is good|\bpat good"),
)

EVENT_SCHEMA = pl.Schema(
    {
        "game_id": pl.Int64,
        "play_id": pl.Int64,
        "drive_id": pl.Int64,
        "period": pl.Int64,
        "play_seq": pl.Int64,
        "play_type": pl.String,
        "scoring_team": pl.String,
        "kind": pl.String,
        "side": pl.String,
        "try_result": pl.String,
    }
)
EVENT_PLAY_COLUMNS = (
    "id",
    "game_id",
    "drive_id",
    "period",
    "play_seq",
    "offense",
    "defense",
    "play_type",
    "play_text",
    "scoring",
)


def try_result(text: pl.Expr) -> pl.Expr:
    """Try outcome parsed from play_text (one of TRY_POINTS keys, XP_MISS,
    TWO_FAIL) or null when the text describes no try."""
    lowered = text.str.to_lowercase()
    expr = pl.lit(None, dtype=pl.String)
    for result, pattern in reversed(_TRY_PATTERNS):
        expr = (
            pl.when(lowered.str.contains(pattern)).then(pl.lit(result)).otherwise(expr)
        )
    return expr


def is_try_row(play_type: pl.Expr, text: pl.Expr) -> pl.Expr:
    """True for rows that are a try on their own (never a next-score event)."""
    return play_type.is_in(list(TRY_PLAY_TYPES)) | text.str.to_lowercase().str.contains(
        _TRY_ROW
    ).fill_null(False)


def _side_team(side: pl.Expr) -> pl.Expr:
    return pl.when(side == OFFENSE).then(pl.col("offense")).otherwise(pl.col("defense"))


def extract_events(plays: pl.DataFrame) -> tuple[pl.DataFrame, pl.DataFrame]:
    """Return (events, unmapped) from plays that already carry ``play_seq``.

    events: one row per mapped scoring play (EVENT_SCHEMA), try rows excluded.
    unmapped: plays with ``scoring == True`` that are neither a mapped scoring
    type nor a try row. They are returned for counting and reporting rather than
    raised: the source bucket has hundreds per season (e.g. 2025 TDs typed
    "Rush"), so raising would block every season, while their games simply fail
    reconciliation and are excluded downstream.
    Raises ValueError if two events share a game_id/play_seq.
    """
    sides = {k: v[0] for k, v in SCORING_PLAY_TYPES.items()}
    kinds = {k: v[1] for k, v in SCORING_PLAY_TYPES.items()}
    tagged = plays.select(EVENT_PLAY_COLUMNS).with_columns(
        is_try=is_try_row(pl.col("play_type"), pl.col("play_text")),
        mapped=pl.col("play_type").is_in(list(SCORING_PLAY_TYPES)),
    )
    side = pl.col("play_type").replace_strict(sides, default=None)
    events = (
        tagged.filter(pl.col("mapped") & ~pl.col("is_try"))
        .with_columns(side=side)
        .select(
            "game_id",
            pl.col("id").alias("play_id"),
            "drive_id",
            "period",
            "play_seq",
            "play_type",
            _side_team(side).alias("scoring_team"),
            pl.col("play_type").replace_strict(kinds, default=None).alias("kind"),
            "side",
            pl.when(pl.col("play_type").replace_strict(kinds, default=None) == TD)
            .then(try_result(pl.col("play_text")))
            .alias("try_result"),
        )
        .cast(dict(EVENT_SCHEMA))
        .sort("game_id", "play_seq")
    )
    if events.select("game_id", "play_seq").is_duplicated().any():
        raise ValueError("more than one scoring event at the same game_id/play_seq")
    unmapped = tagged.filter(
        pl.col("scoring").fill_null(False) & ~pl.col("mapped") & ~pl.col("is_try")
    ).drop("mapped", "is_try")
    return events, unmapped


def points_ledger(plays: pl.DataFrame, events: pl.DataFrame) -> pl.DataFrame:
    """Every point in each game: (game_id, team, points, source).

    Sources: the events themselves (TD 6, FG 3, safety 2), try results embedded in
    touchdown rows (credited relative to the TD team) and separate try rows
    (credited relative to the try row's offense). Overtime is included.
    """
    try_side = {k: v[0] for k, v in TRY_POINTS.items()}
    try_pts = {k: v[1] for k, v in TRY_POINTS.items()}
    scored = events.select(
        "game_id",
        pl.col("scoring_team").alias("team"),
        pl.col("kind")
        .replace_strict(EVENT_POINTS, return_dtype=pl.Int64)
        .alias("points"),
        pl.lit("event").alias("source"),
    )
    teams = plays.select("game_id", "id", "offense", "defense").unique("id")
    embedded = (
        events.filter(pl.col("try_result").is_in(list(TRY_POINTS)))
        .join(teams, left_on="play_id", right_on="id")
        .select(
            "game_id",
            pl.when(pl.col("try_result").replace_strict(try_side) == OFFENSE)
            .then(pl.col("scoring_team"))
            .when(pl.col("scoring_team") == pl.col("offense"))
            .then(pl.col("defense"))
            .otherwise(pl.col("offense"))
            .alias("team"),
            pl.col("try_result")
            .replace_strict(try_pts, return_dtype=pl.Int64)
            .alias("points"),
            pl.lit("embedded_try").alias("source"),
        )
    )
    rows = (
        plays.filter(is_try_row(pl.col("play_type"), pl.col("play_text")))
        .with_columns(
            result=pl.when(pl.col("play_type") == "Defensive 2pt Conversion")
            .then(pl.lit(DEF_TWO))
            .otherwise(try_result(pl.col("play_text")))
        )
        .filter(pl.col("result").is_in(list(TRY_POINTS)))
        .select(
            "game_id",
            _side_team(pl.col("result").replace_strict(try_side)).alias("team"),
            pl.col("result")
            .replace_strict(try_pts, return_dtype=pl.Int64)
            .alias("points"),
            pl.lit("try_row").alias("source"),
        )
    )
    return pl.concat([scored, embedded, rows])


def reconcile(ledger: pl.DataFrame, games: pl.DataFrame) -> pl.DataFrame:
    """Per game: points rebuilt from the ledger vs games home/away_points.

    ``game_reconciles`` is True only when both teams' totals match exactly; a game
    with unknown official points never reconciles.
    """
    totals = ledger.group_by("game_id", "team").agg(pl.col("points").sum())

    def side(team_col: str, name: str) -> pl.DataFrame:
        return totals.rename({"team": team_col, "points": name})

    out = (
        games.select("id", "home_team", "away_team", "home_points", "away_points")
        .rename({"id": "game_id"})
        .join(
            side("home_team", "home_points_events"),
            on=["game_id", "home_team"],
            how="left",
        )
        .join(
            side("away_team", "away_points_events"),
            on=["game_id", "away_team"],
            how="left",
        )
        .with_columns(pl.col("home_points_events", "away_points_events").fill_null(0))
    )
    return out.with_columns(
        game_reconciles=(
            (pl.col("home_points") == pl.col("home_points_events"))
            & (pl.col("away_points") == pl.col("away_points_events"))
        ).fill_null(False)
    )


def drive_result_score(result: pl.Expr) -> tuple[pl.Expr, pl.Expr]:
    """(kind, side relative to the drive offense) implied by a CFBD drive_result;
    both null for non-scoring results. "TD"/"PASSING TD"/"RUSHING TD" are offense
    touchdowns; any other "... TD" (INT TD, PUNT TD, BLOCKED FG TD, ...) is a
    defensive/return touchdown. "MISSED FG"/"BLOCKED FG" score nothing."""
    upper = result.str.to_uppercase()
    is_td = upper.str.contains(r"\bTD\b|TOUCHDOWN")
    is_sf = upper.str.contains(r"\bSF\b|SAFETY")
    is_fg = upper.str.contains(r"\bFG\b|FIELD GOAL") & ~upper.str.contains(
        r"MISSED|BLOCKED|NO GOOD"
    )
    kind = (
        pl.when(is_td)
        .then(pl.lit(TD))
        .when(is_sf)
        .then(pl.lit(SAFETY))
        .when(is_fg)
        .then(pl.lit(FG))
    )
    side = (
        pl.when(is_td & upper.is_in(["TD", "PASSING TD", "RUSHING TD"]))
        .then(pl.lit(OFFENSE))
        .when(is_td | is_sf)
        .then(pl.lit(DEFENSE))
        .when(is_fg)
        .then(pl.lit(OFFENSE))
    )
    return kind, side


def crosscheck_drives(events: pl.DataFrame, drives: pl.DataFrame) -> pl.DataFrame:
    """Compare each event with its drive's result (canonical DRIVES columns).

    Returns one row per event with ``drive_kind``, ``drive_scoring_team`` and a
    ``status``: ``agree``, ``no_drive`` (drive missing), ``drive_not_scoring``,
    ``kind_differs`` or ``team_differs``.
    """
    kind, side = drive_result_score(pl.col("drive_result"))
    drive_scores = drives.select(
        pl.col("id").alias("drive_id"),
        kind.alias("drive_kind"),
        pl.when(side == OFFENSE)
        .then(pl.col("offense"))
        .when(side == DEFENSE)
        .then(pl.col("defense"))
        .alias("drive_scoring_team"),
        pl.lit(True).alias("_has_drive"),
    )
    joined = events.join(drive_scores, on="drive_id", how="left")
    status = (
        pl.when(pl.col("_has_drive").is_null())
        .then(pl.lit("no_drive"))
        .when(pl.col("drive_kind").is_null())
        .then(pl.lit("drive_not_scoring"))
        .when(pl.col("drive_kind") != pl.col("kind"))
        .then(pl.lit("kind_differs"))
        .when(pl.col("drive_scoring_team") != pl.col("scoring_team"))
        .then(pl.lit("team_differs"))
        .otherwise(pl.lit("agree"))
    )
    return joined.with_columns(status=status).drop("_has_drive")
