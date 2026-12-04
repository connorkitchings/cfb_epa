"""Explicit source-to-canonical column maps for plays, drives, games and lines.

Each ``Source`` names a canonical schema (snake_case names, pinned polars dtypes)
and maps every source column to a canonical name, to ``DROP``, or (for struct
columns) to a dict mapping each struct field the same way. ``to_canonical``
refuses columns the map does not know about, so upstream schema drift fails
loudly instead of silently disappearing.

Plays from the source bucket (``R2_PLAYS``) and the CFBD API (``API_PLAYS``)
share ``PLAYS``, so they can be concatenated and diffed.
"""

from collections.abc import Mapping
from dataclasses import dataclass

import polars as pl


class _Drop:
    def __repr__(self) -> str:
        return "DROP"


DROP = _Drop()
"""Marker for a source column (or struct field) deliberately left out."""

Target = str | _Drop | Mapping[str, "str | _Drop"]


class UnmappedColumnError(ValueError):
    """The frame has a column the source map does not list."""

    def __init__(self, source: str, columns: list[str]) -> None:
        super().__init__(f"{source}: unmapped source column(s) {columns}")
        self.columns = columns


class MissingColumnError(ValueError):
    """A mapped source column is absent from the frame."""

    def __init__(self, source: str, columns: list[str]) -> None:
        super().__init__(f"{source}: missing source column(s) {columns}")
        self.columns = columns


@dataclass(frozen=True)
class Source:
    name: str
    schema: pl.Schema
    columns: Mapping[str, Target]

    def __post_init__(self) -> None:
        targets = [
            name
            for target in self.columns.values()
            for name in (target.values() if isinstance(target, Mapping) else [target])
            if name is not DROP
        ]
        if sorted(targets) != sorted(self.schema.names()):
            raise ValueError(f"{self.name}: map targets do not match its schema")


# --- Canonical schemas ---------------------------------------------------------

PLAYS = pl.Schema(
    {
        "id": pl.Int64,
        "game_id": pl.Int64,
        "drive_id": pl.Int64,
        "drive_number": pl.Int64,
        "play_number": pl.Int64,
        "period": pl.Int64,
        "clock_minutes": pl.Int64,
        "clock_seconds": pl.Int64,
        "wallclock": pl.String,
        "offense": pl.String,
        "offense_conference": pl.String,
        "offense_score": pl.Int64,
        "offense_timeouts": pl.Int64,
        "defense": pl.String,
        "defense_conference": pl.String,
        "defense_score": pl.Int64,
        "defense_timeouts": pl.Int64,
        "home": pl.String,
        "away": pl.String,
        "down": pl.Int64,
        "distance": pl.Int64,
        "yardline": pl.Int64,
        "yards_to_goal": pl.Int64,
        "yards_gained": pl.Int64,
        "play_type": pl.String,
        "play_text": pl.String,
        "ppa": pl.Float64,
        "scoring": pl.Boolean,
    }
)

DRIVES = pl.Schema(
    {
        "id": pl.Int64,
        "game_id": pl.Int64,
        "drive_number": pl.Int64,
        "offense": pl.String,
        "offense_conference": pl.String,
        "defense": pl.String,
        "defense_conference": pl.String,
        "is_home_offense": pl.Boolean,
        "scoring": pl.Boolean,
        "drive_result": pl.String,
        "plays": pl.Int64,
        "yards": pl.Int64,
        "start_period": pl.Int64,
        "start_yardline": pl.Int64,
        "start_yards_to_goal": pl.Int64,
        "start_time_minutes": pl.Int64,
        "start_time_seconds": pl.Int64,
        "end_period": pl.Int64,
        "end_yardline": pl.Int64,
        "end_yards_to_goal": pl.Int64,
        "end_time_minutes": pl.Int64,
        "end_time_seconds": pl.Int64,
        "elapsed_minutes": pl.Int64,
        "elapsed_seconds": pl.Int64,
        "start_offense_score": pl.Int64,
        "start_defense_score": pl.Int64,
        "end_offense_score": pl.Int64,
        "end_defense_score": pl.Int64,
    }
)

GAMES = pl.Schema(
    {
        "id": pl.Int64,
        "season": pl.Int64,
        "week": pl.Int64,
        "season_type": pl.String,
        "start_date": pl.String,  # ISO-8601 as served; parse downstream
        "start_time_tbd": pl.Boolean,
        "completed": pl.Boolean,
        "neutral_site": pl.Boolean,
        "conference_game": pl.Boolean,
        "attendance": pl.Int64,
        "venue_id": pl.Int64,
        "venue": pl.String,
        "home_id": pl.Int64,
        "home_team": pl.String,
        "home_conference": pl.String,
        "home_classification": pl.String,
        "home_points": pl.Int64,
        "home_line_scores": pl.List(pl.Float64),
        "home_postgame_win_probability": pl.Float64,
        "home_pregame_elo": pl.Int64,
        "home_postgame_elo": pl.Int64,
        "away_id": pl.Int64,
        "away_team": pl.String,
        "away_conference": pl.String,
        "away_classification": pl.String,
        "away_points": pl.Int64,
        "away_line_scores": pl.List(pl.Float64),
        "away_postgame_win_probability": pl.Float64,
        "away_pregame_elo": pl.Int64,
        "away_postgame_elo": pl.Int64,
        "excitement_index": pl.Float64,
        "highlights": pl.String,
        "notes": pl.String,
    }
)

LINES = pl.Schema(
    {
        "game_id": pl.Int64,
        "provider": pl.String,
        "spread": pl.Float64,
        "spread_open": pl.Float64,
    }
)
"""One row per (game, betting provider)."""

# --- Source maps ---------------------------------------------------------------

R2_PLAYS = Source(
    "R2_PLAYS",
    PLAYS,
    {
        # The API play payload has no season/week; both are recoverable from
        # games via game_id, so they are dropped to keep the play schemas equal.
        "season": DROP,
        "week": DROP,
        "id": "id",
        "game_id": "game_id",
        "drive_id": "drive_id",
        "drive_number": "drive_number",
        "play_number": "play_number",
        "period": "period",
        "clock_minutes": "clock_minutes",
        "clock_seconds": "clock_seconds",
        "wallclock": "wallclock",
        "offense": "offense",
        "offense_conference": "offense_conference",
        "offense_score": "offense_score",
        "offense_timeouts": "offense_timeouts",
        "defense": "defense",
        "defense_conference": "defense_conference",
        "defense_score": "defense_score",
        "defense_timeouts": "defense_timeouts",
        "home": "home",
        "away": "away",
        "down": "down",
        "distance": "distance",
        "yardline": "yardline",
        "yards_to_goal": "yards_to_goal",
        "yards_gained": "yards_gained",
        "play_type": "play_type",
        "play_text": "play_text",
        "ppa": "ppa",
        "scoring": "scoring",
    },
)

API_PLAYS = Source(
    "API_PLAYS",
    PLAYS,
    {
        "id": "id",
        "gameId": "game_id",
        "driveId": "drive_id",
        "driveNumber": "drive_number",
        "playNumber": "play_number",
        "period": "period",
        "clock": {"minutes": "clock_minutes", "seconds": "clock_seconds"},
        "wallclock": "wallclock",
        "offense": "offense",
        "offenseConference": "offense_conference",
        "offenseScore": "offense_score",
        "offenseTimeouts": "offense_timeouts",
        "defense": "defense",
        "defenseConference": "defense_conference",
        "defenseScore": "defense_score",
        "defenseTimeouts": "defense_timeouts",
        "home": "home",
        "away": "away",
        "down": "down",
        "distance": "distance",
        "yardline": "yardline",
        "yardsToGoal": "yards_to_goal",
        "yardsGained": "yards_gained",
        "playType": "play_type",
        "playText": "play_text",
        "ppa": "ppa",
        "scoring": "scoring",
    },
)

_CLOCK = ("minutes", "seconds")

API_DRIVES = Source(
    "API_DRIVES",
    DRIVES,
    {
        "id": "id",
        "gameId": "game_id",
        "driveNumber": "drive_number",
        "offense": "offense",
        "offenseConference": "offense_conference",
        "defense": "defense",
        "defenseConference": "defense_conference",
        "isHomeOffense": "is_home_offense",
        "scoring": "scoring",
        "driveResult": "drive_result",
        "plays": "plays",
        "yards": "yards",
        "startPeriod": "start_period",
        "startYardline": "start_yardline",
        "startYardsToGoal": "start_yards_to_goal",
        "startTime": {f: f"start_time_{f}" for f in _CLOCK},
        "endPeriod": "end_period",
        "endYardline": "end_yardline",
        "endYardsToGoal": "end_yards_to_goal",
        "endTime": {f: f"end_time_{f}" for f in _CLOCK},
        "elapsed": {f: f"elapsed_{f}" for f in _CLOCK},
        "startOffenseScore": "start_offense_score",
        "startDefenseScore": "start_defense_score",
        "endOffenseScore": "end_offense_score",
        "endDefenseScore": "end_defense_score",
    },
)

API_GAMES = Source(
    "API_GAMES",
    GAMES,
    {
        "id": "id",
        "season": "season",
        "week": "week",
        "seasonType": "season_type",
        "startDate": "start_date",
        "startTimeTBD": "start_time_tbd",
        "completed": "completed",
        "neutralSite": "neutral_site",
        "conferenceGame": "conference_game",
        "attendance": "attendance",
        "venueId": "venue_id",
        "venue": "venue",
        "homeId": "home_id",
        "homeTeam": "home_team",
        "homeConference": "home_conference",
        "homeClassification": "home_classification",
        "homePoints": "home_points",
        "homeLineScores": "home_line_scores",
        "homePostgameWinProbability": "home_postgame_win_probability",
        "homePregameElo": "home_pregame_elo",
        "homePostgameElo": "home_postgame_elo",
        "awayId": "away_id",
        "awayTeam": "away_team",
        "awayConference": "away_conference",
        "awayClassification": "away_classification",
        "awayPoints": "away_points",
        "awayLineScores": "away_line_scores",
        "awayPostgameWinProbability": "away_postgame_win_probability",
        "awayPregameElo": "away_pregame_elo",
        "awayPostgameElo": "away_postgame_elo",
        "excitementIndex": "excitement_index",
        "highlights": "highlights",
        "notes": "notes",
        # Nested playoff metadata (bracket slot, seeds, bowl name): null for
        # almost every game, and its polars dtype flips between Null and Struct
        # by season. Postseason games are identified by season_type instead.
        "playoff": DROP,
    },
)

# Source-bucket CSV raw/betting_lines/year=Y/week=W/data.csv, already one row
# per (game, provider).
R2_LINES = Source(
    "R2_LINES",
    LINES,
    {
        "year": DROP,
        "season_type": DROP,
        "week": DROP,
        "game_id": "game_id",
        "provider": "provider",
        "spread": "spread",
        "formatted_spread": DROP,
        "spread_open": "spread_open",
        "over_under": DROP,
        "over_under_open": DROP,
        "home_moneyline": DROP,
        "away_moneyline": DROP,
    },
)

# CFBD /lines after exploding ``lines``: one row per (game, provider), the
# provider's line in the ``lines`` struct. Game metadata duplicates API_GAMES.
API_LINES = Source(
    "API_LINES",
    LINES,
    {
        "id": "game_id",
        "season": DROP,
        "seasonType": DROP,
        "week": DROP,
        "startDate": DROP,
        "homeTeamId": DROP,
        "homeTeam": DROP,
        "homeConference": DROP,
        "homeClassification": DROP,
        "homeScore": DROP,
        "awayTeamId": DROP,
        "awayTeam": DROP,
        "awayConference": DROP,
        "awayClassification": DROP,
        "awayScore": DROP,
        "lines": {
            "provider": "provider",
            "spread": "spread",
            "formattedSpread": DROP,
            "spreadOpen": "spread_open",
            "overUnder": DROP,
            "overUnderOpen": DROP,
            "homeMoneyline": DROP,
            "awayMoneyline": DROP,
        },
    },
)


# --- Conversion ----------------------------------------------------------------


def _select_exprs(df: pl.DataFrame, source: Source) -> list[pl.Expr]:
    unmapped = sorted(set(df.columns) - set(source.columns))
    missing: list[str] = []
    exprs: list[pl.Expr] = []
    for column, target in source.columns.items():
        if target is DROP:
            continue
        if column not in df.columns:
            missing.append(column)
            continue
        if not isinstance(target, Mapping):
            exprs.append(pl.col(column).alias(target))
            continue
        dtype = df.schema[column]
        fields = [f.name for f in dtype.fields] if isinstance(dtype, pl.Struct) else []
        unmapped += [f"{column}.{f}" for f in fields if f not in target]
        for field, name in target.items():
            if name is DROP:
                continue
            if field not in fields:
                missing.append(f"{column}.{field}")
                continue
            exprs.append(pl.col(column).struct.field(field).alias(name))
    if unmapped:
        raise UnmappedColumnError(source.name, unmapped)
    if missing:
        raise MissingColumnError(source.name, missing)
    return exprs


def _check_integral(df: pl.DataFrame, schema: pl.Schema, source: str) -> None:
    """Strict casts still truncate floats to ints; refuse any fractional value."""
    for name, dtype in schema.items():
        if df.schema[name].is_float() and dtype.is_integer():
            col = pl.col(name)
            if df.select((col.is_not_null() & (col != col.round())).any()).item():
                raise ValueError(f"{source}: non-integral values in {name}")


def to_canonical(df: pl.DataFrame, source: Source) -> pl.DataFrame:
    """Rename, unnest, strictly cast and order ``df`` into ``source.schema``.

    Raises UnmappedColumnError for columns (or struct fields) not in the map and
    MissingColumnError for mapped columns that are absent. A column-less frame
    (how an empty API response is cached) becomes an empty canonical frame.
    """
    if df.width == 0:
        return pl.DataFrame(schema=source.schema)
    selected = df.select(_select_exprs(df, source))
    _check_integral(selected, source.schema, source.name)
    return selected.select(
        pl.col(name).cast(dtype, strict=True) for name, dtype in source.schema.items()
    )


def api_lines_to_canonical(raw: pl.DataFrame) -> pl.DataFrame:
    """Cached CFBD /lines response (one row per game) to LINES rows.

    Explodes each game's ``lines`` list to one row per provider, then maps it
    with API_LINES. Games with an empty ``lines`` list yield no rows.
    """
    if "lines" not in raw.columns:
        return to_canonical(raw, API_LINES)
    rows = raw.explode("lines").filter(pl.col("lines").is_not_null())
    if rows.height == 0:
        # No provider rows, so ``lines`` has no struct dtype to check; the
        # top-level fields still must be known.
        unmapped = sorted(set(raw.columns) - set(API_LINES.columns))
        if unmapped:
            raise UnmappedColumnError(API_LINES.name, unmapped)
        return pl.DataFrame(schema=LINES)
    return to_canonical(rows, API_LINES)
