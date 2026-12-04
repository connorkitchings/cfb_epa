import polars as pl
import pytest

from cfb_epa.cfbd import _to_frame
from cfb_epa.columns import (
    API_DRIVES,
    API_GAMES,
    API_PLAYS,
    LINES,
    PLAYS,
    R2_LINES,
    R2_PLAYS,
    MissingColumnError,
    UnmappedColumnError,
    api_lines_to_canonical,
    to_canonical,
)

R2_ROW = {
    "season": 2023,
    "week": 8,
    "id": 401520329101854503,
    "game_id": 401520329,
    "drive_id": 4015203291,
    "drive_number": 1,
    "play_number": 3,
    "period": 1,
    "clock_minutes": 14,
    "clock_seconds": 5,
    "wallclock": "2023-10-14T19:00:00.000Z",
    "offense": "A",
    "offense_conference": "X",
    "offense_score": 0,
    "offense_timeouts": 3,
    "defense": "B",
    "defense_conference": "Y",
    "defense_score": 7,
    "defense_timeouts": 3,
    "home": "A",
    "away": "B",
    "down": 1,
    "distance": 10,
    "yardline": None,
    "yards_to_goal": 75,
    "yards_gained": 4,
    "play_type": "Rush",
    "play_text": "run for 4",
    "ppa": 0.25,
    "scoring": False,
}

API_ROW = {
    "id": "401520329101854503",
    "driveId": "4015203291",
    "gameId": 401520329,
    "driveNumber": 1,
    "playNumber": 3,
    "offense": "A",
    "offenseConference": "X",
    "offenseScore": 0,
    "defense": "B",
    "home": "A",
    "away": "B",
    "defenseConference": "Y",
    "defenseScore": 7,
    "period": 1,
    "clock": {"seconds": 5, "minutes": 14},
    "offenseTimeouts": 3,
    "defenseTimeouts": 3,
    "yardline": 25,
    "yardsToGoal": 75,
    "down": 1,
    "distance": 10,
    "yardsGained": 4,
    "scoring": False,
    "playType": "Rush",
    "playText": "run for 4",
    "ppa": 0.25,
    "wallclock": "2023-10-14T19:00:00.000Z",
}

R2_SCHEMA = {
    "season": pl.Int64,
    "week": pl.Int64,
    "yardline": pl.Float64,
    "wallclock": pl.String,
    "ppa": pl.Float64,
}


def r2_frame(**overrides) -> pl.DataFrame:
    return pl.DataFrame([{**R2_ROW, **overrides}], schema_overrides=R2_SCHEMA)


def test_unmapped_source_column_raises_naming_column():
    df = r2_frame().with_columns(pl.lit(1).alias("surprise"))

    with pytest.raises(UnmappedColumnError, match="surprise"):
        to_canonical(df, R2_PLAYS)


def test_unmapped_struct_field_raises_naming_field():
    df = pl.DataFrame([{**API_ROW, "clock": {"seconds": 5, "minutes": 14, "ms": 0}}])

    with pytest.raises(UnmappedColumnError, match="clock.ms"):
        to_canonical(df, API_PLAYS)


def test_missing_mapped_column_raises():
    with pytest.raises(MissingColumnError, match="ppa"):
        to_canonical(r2_frame().drop("ppa"), R2_PLAYS)


def test_r2_and_api_plays_map_to_identical_schema():
    r2 = to_canonical(r2_frame(), R2_PLAYS)
    api = to_canonical(pl.DataFrame([API_ROW]), API_PLAYS)

    assert r2.schema == api.schema == PLAYS
    assert pl.concat([r2, api]).height == 2


def test_api_clock_struct_is_unnested():
    api = to_canonical(pl.DataFrame([API_ROW]), API_PLAYS)

    assert api.row(0, named=True)["clock_minutes"] == 14
    assert api.row(0, named=True)["clock_seconds"] == 5
    assert "clock" not in api.columns


def test_api_string_ids_cast_to_int():
    api = to_canonical(pl.DataFrame([API_ROW]), API_PLAYS)

    assert api["id"].to_list() == [401520329101854503]


def test_unparseable_id_raises():
    with pytest.raises(pl.exceptions.InvalidOperationError):
        to_canonical(pl.DataFrame([{**API_ROW, "id": "abc"}]), API_PLAYS)


def test_fractional_float_to_int_raises():
    with pytest.raises(ValueError, match="yardline"):
        to_canonical(r2_frame(yardline=25.5), R2_PLAYS)


def test_columnless_frame_becomes_empty_canonical():
    out = to_canonical(pl.DataFrame(), API_PLAYS)

    assert out.height == 0
    assert out.schema == PLAYS


def test_api_drive_times_are_unnested():
    clock = {"minutes": 1, "seconds": 2}
    row = {
        "offense": "A",
        "offenseConference": None,
        "defense": "B",
        "defenseConference": None,
        "gameId": 1,
        "id": "11",
        "driveNumber": 1,
        "scoring": True,
        "startPeriod": 1,
        "startYardline": 25,
        "startYardsToGoal": 75,
        "startTime": clock,
        "endPeriod": 1,
        "endYardline": 100,
        "endYardsToGoal": 0,
        "endTime": clock,
        "elapsed": clock,
        "plays": 8,
        "yards": 75,
        "driveResult": "TD",
        "isHomeOffense": True,
        "startOffenseScore": 0,
        "startDefenseScore": 0,
        "endOffenseScore": 7,
        "endDefenseScore": 0,
    }

    out = to_canonical(pl.DataFrame([row]), API_DRIVES)

    assert out.row(0, named=True)["elapsed_seconds"] == 2
    assert out.schema == API_DRIVES.schema


def test_api_games_drop_playoff_and_cast_line_scores():
    row = {
        "id": 1,
        "season": 2023,
        "week": 1,
        "seasonType": "postseason",
        "startDate": "2024-01-01T17:00:00.000Z",
        "startTimeTBD": False,
        "completed": True,
        "neutralSite": True,
        "conferenceGame": False,
        "attendance": None,
        "venueId": 3,
        "venue": "V",
        "homeId": 4,
        "homeTeam": "A",
        "homeConference": "X",
        "homeClassification": "fbs",
        "homePoints": 21,
        "homeLineScores": [7, 7, 0, 7],
        "homePostgameWinProbability": 0.9,
        "homePregameElo": 1600,
        "homePostgameElo": 1610,
        "awayId": 5,
        "awayTeam": "B",
        "awayConference": "Y",
        "awayClassification": "fbs",
        "awayPoints": 14,
        "awayLineScores": None,
        "awayPostgameWinProbability": 0.1,
        "awayPregameElo": 1500,
        "awayPostgameElo": 1490,
        "excitementIndex": 5.5,
        "highlights": None,
        "notes": "Bowl",
        "playoff": None,
    }

    out = to_canonical(pl.DataFrame([row]), API_GAMES)

    assert "playoff" not in out.columns
    assert out["home_line_scores"].to_list() == [[7.0, 7.0, 0.0, 7.0]]
    assert out.schema == API_GAMES.schema


def api_line(provider: str, spread, **overrides) -> dict:
    return {
        "provider": provider,
        "spread": spread,
        "formattedSpread": f"A {spread}",
        "spreadOpen": -3,
        "overUnder": 50.5,
        "overUnderOpen": 51,
        "homeMoneyline": -150,
        "awayMoneyline": 130,
        **overrides,
    }


def api_lines_game(game_id: int, lines: list[dict], **overrides) -> dict:
    return {
        "id": game_id,
        "season": 2016,
        "seasonType": "regular",
        "week": 1,
        "startDate": "2016-09-03T16:00:00.000Z",
        "homeTeamId": 1,
        "homeTeam": "A",
        "homeConference": "X",
        "homeClassification": "fbs",
        "homeScore": 21,
        "awayTeamId": 2,
        "awayTeam": "B",
        "awayConference": "Y",
        "awayClassification": "fbs",
        "awayScore": 14,
        "lines": lines,
        **overrides,
    }


def test_api_lines_unnest_to_one_row_per_game_and_provider():
    # Mixed int/float spreads, built the way fetch caches a response.
    raw = _to_frame(
        [
            api_lines_game(1, [api_line("P1", -3.5), api_line("P2", -4)]),
            api_lines_game(2, [api_line("P1", None, spreadOpen=None)]),
        ]
    )

    out = api_lines_to_canonical(raw)

    assert out.schema == LINES
    assert out.rows() == [
        (1, "P1", -3.5, -3.0),
        (1, "P2", -4.0, -3.0),
        (2, "P1", None, None),
    ]


def test_api_lines_integer_spreads_cast_to_float():
    raw = pl.DataFrame([api_lines_game(1, [api_line("P1", -4)])])

    out = api_lines_to_canonical(raw)

    assert out.schema == LINES
    assert out["spread"].to_list() == [-4.0]


def test_api_lines_game_with_empty_lines_yields_no_rows():
    raw = pl.DataFrame(
        [api_lines_game(1, [api_line("P1", -3.5)]), api_lines_game(2, [])]
    )

    out = api_lines_to_canonical(raw)

    assert out["game_id"].to_list() == [1]


def test_api_lines_all_games_without_lines_yield_empty_frame():
    out = api_lines_to_canonical(pl.DataFrame([api_lines_game(1, [])]))

    assert out.height == 0
    assert out.schema == LINES


def test_api_lines_columnless_frame_yields_empty_frame():
    out = api_lines_to_canonical(pl.DataFrame())

    assert out.height == 0
    assert out.schema == LINES


def test_api_lines_unknown_top_level_field_raises():
    raw = pl.DataFrame([api_lines_game(1, [api_line("P1", -3.5)], venue="V")])

    with pytest.raises(UnmappedColumnError, match="venue"):
        api_lines_to_canonical(raw)


def test_api_lines_unknown_top_level_field_without_lines_raises():
    raw = pl.DataFrame([api_lines_game(1, [], venue="V")])

    with pytest.raises(UnmappedColumnError, match="venue"):
        api_lines_to_canonical(raw)


def test_api_lines_unknown_struct_field_raises():
    raw = pl.DataFrame([api_lines_game(1, [api_line("P1", -3.5, total=1)])])

    with pytest.raises(UnmappedColumnError, match="lines.total"):
        api_lines_to_canonical(raw)


def test_r2_lines_csv_drops_extra_columns():
    csv = (
        "year,season_type,week,game_id,provider,spread,formatted_spread,"
        "spread_open,over_under,over_under_open,home_moneyline,away_moneyline\n"
        "2019,regular,1,401,P1,-7,A -7,-6.5,55.5,56,-300,250\n"
        "2019,regular,1,401,P2,,,,,,,\n"
    )

    out = to_canonical(pl.read_csv(csv.encode()), R2_LINES)

    assert out.schema == LINES
    assert out.rows() == [(401, "P1", -7.0, -6.5), (401, "P2", None, None)]
