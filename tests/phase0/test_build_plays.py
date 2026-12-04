from collections.abc import Mapping

import polars as pl

from cfb_epa.cfbd import Request, cache_key
from cfb_epa.columns import API_DRIVES, API_GAMES, API_PLAYS, DROP, PLAYS, Source
from scripts.phase0 import build_plays
from scripts.phase0.fetch_cfbd import ppa_refresh_requests
from tests.phase0.test_crosscheck_2023 import FakeProject, FakeSource, parquet_bytes

YEAR, GAME = 2019, 401
GAMES_KEY = cache_key(Request("games", YEAR, season_type="both"))
DRIVES_KEY = cache_key(Request("drives", YEAR, season_type="both"))
REFRESH_KEYS = [cache_key(r) for r in ppa_refresh_requests([YEAR])]
REFRESH_WEEK3_KEY = cache_key(Request("plays", YEAR, week=3))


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
            "ppa": n / 10,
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
    return FakeProject({GAMES_KEY: games, DRIVES_KEY: drives, **refresh_frames()})


def refresh_frames() -> dict[str, pl.DataFrame]:
    """--ppa-refresh cache: week 3 rewrites play 2, nulls play 3, lacks play 4
    and adds a play absent from the source bucket; other weeks are empty."""
    week3 = api_frame(
        API_PLAYS,
        [
            {"id": espn_id(1, 14, 0), "game_id": GAME, "ppa": None},
            {"id": espn_id(1, 14, 30), "game_id": GAME, "ppa": 0.25},
            {"id": espn_id(1, 15, 0), "game_id": GAME, "ppa": 0.1},
            {"id": 999, "game_id": GAME, "ppa": 0.9},
        ],
    )
    frames = {key: pl.DataFrame() for key in REFRESH_KEYS}
    return {**frames, REFRESH_WEEK3_KEY: week3}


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
    assert all(key in err for key in REFRESH_KEYS)
    assert "fetch_cfbd.py --yes" in err
    assert set(project.frames) == {GAMES_KEY}


def test_missing_ppa_refresh_key_blocks_build(capsys):
    project = project_with_cache()
    del project.frames[REFRESH_WEEK3_KEY]

    code = build_plays.main(["--years", str(YEAR)], source=NoSource(), project=project)

    assert code == 1
    assert REFRESH_WEEK3_KEY in capsys.readouterr().err
    assert build_plays.table_key(YEAR) not in project.frames


def test_load_plays_api_years_use_api_ppa_without_r2_capture():
    api_keys = [cache_key(r) for r in build_plays.build_requests("plays", [2015])]
    project = project_with_cache()
    project.frames |= {key: pl.DataFrame() for key in api_keys}
    project.frames[api_keys[0]] = api_frame(
        API_PLAYS, [{"id": 1, "game_id": 2, "ppa": 0.7}]
    )

    plays, overlay = build_plays.load_plays(source_with_game(), project, [2015, YEAR])

    api_year = plays.filter(pl.col("season") == 2015).row(0, named=True)
    assert (api_year["ppa"], api_year["ppa_api"], api_year["ppa_r2_capture"]) == (
        0.7,
        0.7,
        None,
    )
    assert plays.schema["ppa_r2_capture"] == pl.Float64
    assert overlay["season"].to_list() == [YEAR]


def test_dry_run_builds_and_summarizes_without_writing(capsys):
    project = project_with_cache()
    cached = set(project.frames)

    code = build_plays.main(
        ["--years", str(YEAR), "--dry-run"], source=source_with_game(), project=project
    )

    out = capsys.readouterr().out
    assert code == 0
    assert set(project.frames) == cached
    assert "| games_reconciled | 1 |" in out
    assert f"| {YEAR} | 4 | 2 | 1 | 1 |" in out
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
    assert table["ppa"].to_list() == [0.1, 0.2, 0.3, 0.4]
    assert table["ppa_r2_capture"].to_list() == [0.1, 0.2, 0.3, 0.4]
    assert table["ppa_api"].to_list() == [0.1, 0.25, None, None]
    overlay = project.frames[build_plays.PPA_OVERLAY_KEY].row(0, named=True)
    assert overlay == {
        "season": YEAR,
        "plays": 4,
        "ppa_api_null": 2,
        "ppa_api_ne_r2": 1,
        "api_plays_not_in_r2": 1,
    }
