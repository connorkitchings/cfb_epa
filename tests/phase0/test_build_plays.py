from collections.abc import Mapping

import polars as pl

from cfb_epa.cfbd import Request, cache_key
from cfb_epa.columns import API_DRIVES, API_GAMES, DROP, PLAYS, Source
from scripts.phase0 import build_plays
from tests.phase0.test_crosscheck_2023 import FakeProject, FakeSource, parquet_bytes

YEAR, GAME = 2019, 401
GAMES_KEY = cache_key(Request("games", YEAR, season_type="both"))
DRIVES_KEY = cache_key(Request("drives", YEAR, season_type="both"))


class NoSource:
    def list(self, prefix):
        raise AssertionError("source bucket must not be read")

    get = list


def api_frame(source: Source, rows: list[dict]) -> pl.DataFrame:
    """An API-shaped frame (camelCase, nested structs) from canonical values."""

    def api_row(values: dict) -> dict:
        row = {}
        for column, target in source.columns.items():
            if isinstance(target, Mapping):
                row[column] = {f: values.get(n) for f, n in target.items()}
            elif target is not DROP:
                row[column] = values.get(target)
        return row

    return pl.DataFrame([api_row(r) for r in rows])


def espn_id(period: int, minutes: int, seconds: int, n: int = 1) -> int:
    return int(f"{GAME}1{period:02d}{99 - minutes:02d}{99 - seconds:02d}{n:02d}")


def r2_game_file() -> bytes:
    base = {"season": YEAR, "week": 3, "game_id": GAME, "home": "A", "away": "B"}
    rows = [
        (espn_id(1, 15, 0), 1, "A", "B", "Kickoff", "kickoff", False),
        (espn_id(1, 14, 30), 1, "B", "A", "Rush", "run for 5", False),
        (espn_id(1, 14, 0), 1, "B", "A", "Passing Touchdown", "TD (K KICK)", True),
        (espn_id(2, 3, 0), 2, "A", "B", "Field Goal Good", "30 yd FG GOOD", True),
    ]
    plays = [
        {
            **base,
            "id": play_id,
            "drive_id": drive,
            "drive_number": drive,
            "play_number": n,
            "period": int(str(play_id)[5]),
            "clock_minutes": 10,
            "clock_seconds": 0,
            "offense": offense,
            "defense": defense,
            "play_type": play_type,
            "play_text": text,
            "scoring": scoring,
        }
        for n, (
            play_id,
            drive,
            offense,
            defense,
            play_type,
            text,
            scoring,
        ) in enumerate(rows, 1)
    ]
    schema = {"season": pl.Int64, "week": pl.Int64, **PLAYS}
    return parquet_bytes(pl.DataFrame(plays, schema=schema))


def project_with_cache() -> FakeProject:
    games = api_frame(
        API_GAMES,
        [
            {
                "id": GAME,
                "season": YEAR,
                "week": 3,
                "season_type": "regular",
                "home_team": "A",
                "away_team": "B",
                "home_classification": "fbs",
                "away_classification": "fbs",
                "home_points": 3,
                "away_points": 7,
            }
        ],
    )
    drives = api_frame(
        API_DRIVES,
        [
            {
                "id": 1,
                "game_id": GAME,
                "offense": "B",
                "defense": "A",
                "drive_result": "TD",
            },
            {
                "id": 2,
                "game_id": GAME,
                "offense": "A",
                "defense": "B",
                "drive_result": "FG",
            },
        ],
    )
    return FakeProject({GAMES_KEY: games, DRIVES_KEY: drives})


def source_with_game() -> FakeSource:
    key = f"raw/plays/year={YEAR}/week=3/game_id={GAME}/data.parquet"
    return FakeSource({key: r2_game_file()})


def test_missing_cache_keys_exit_nonzero_and_list_them(capsys):
    project = FakeProject({GAMES_KEY: pl.DataFrame()})

    code = build_plays.main(
        ["--years", f"{YEAR},2015"], source=NoSource(), project=project
    )

    err = capsys.readouterr().err
    assert code == 1
    assert DRIVES_KEY in err and GAMES_KEY not in err
    assert cache_key(Request("plays", 2015, week=1)) in err
    assert "fetch_cfbd.py --yes" in err
    assert set(project.frames) == {GAMES_KEY}


def test_dry_run_builds_and_summarizes_without_writing(capsys):
    project = project_with_cache()

    code = build_plays.main(
        ["--years", str(YEAR), "--dry-run"], source=source_with_game(), project=project
    )

    out = capsys.readouterr().out
    assert code == 0
    assert set(project.frames) == {GAMES_KEY, DRIVES_KEY}
    assert "| games_reconciled | 1 |" in out
    assert "agree 2" in out


def test_build_writes_season_table_dq_report_and_audit():
    project = project_with_cache()

    code = build_plays.main(
        ["--years", str(YEAR)], source=source_with_game(), project=project
    )

    assert code == 0
    table = project.frames[build_plays.table_key(YEAR)]
    assert table["play_seq"].to_list() == [1, 2, 3, 4]
    assert table["game_reconciles"].all()
    assert table["next_score_class"].to_list() == [
        "DEF_TD",
        "OFF_TD",
        "OFF_TD",
        "OFF_FG",
    ]
    dq = project.frames[build_plays.DQ_KEY].row(0, named=True)
    assert (dq["season"], dq["events"], dq["event_drive_disagreements"]) == (YEAR, 2, 0)
    assert build_plays.AUDIT_KEY in project.frames
