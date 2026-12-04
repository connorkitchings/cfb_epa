import io

import polars as pl

from scripts.phase0 import crosscheck_2023
from tests.cfb_epa.test_columns import API_ROW, R2_ROW, r2_frame


def parquet_bytes(df: pl.DataFrame) -> bytes:
    buffer = io.BytesIO()
    df.write_parquet(buffer)
    return buffer.getvalue()


class FakeSource:
    def __init__(self, objects):
        self.objects = objects

    def list(self, prefix):
        return [k for k in self.objects if k.startswith(prefix)]

    def get(self, key):
        return self.objects[key]


class FakeProject:
    def __init__(self, frames):
        self.frames = frames

    def exists(self, key):
        return key in self.frames

    def get_parquet(self, key):
        return self.frames[key]

    def put_parquet(self, key, df):
        self.frames[key] = df


def api_key(week):
    return f"raw/cfbd/plays/year=2023/season_type=regular/week={week}/part.parquet"


def test_missing_cached_week_exits_nonzero_without_reading_source(capsys):
    project = FakeProject({api_key(3): pl.DataFrame([API_ROW])})
    source = FakeSource({})

    code = crosscheck_2023.main(["--weeks", "3,8"], source=source, project=project)

    assert code == 1
    assert "--crosscheck-2023" in capsys.readouterr().err
    assert set(project.frames) == {api_key(3)}


def test_crosscheck_writes_diff_and_game_summary(capsys):
    game = R2_ROW["game_id"]
    project = FakeProject(
        {api_key(3): pl.DataFrame([API_ROW, {**API_ROW, "id": "99", "ppa": None}])}
    )
    source = FakeSource(
        {
            f"raw/plays/year=2023/week=3/game_id={game}/data.parquet": parquet_bytes(
                r2_frame(offense_score=3)
            )
        }
    )

    code = crosscheck_2023.main(["--weeks", "3"], source=source, project=project)

    assert code == 0
    diff = project.frames[crosscheck_2023.DIFF_KEY]
    games = project.frames[crosscheck_2023.GAMES_KEY]
    assert diff["field"].to_list() == ["offense_score"]
    assert games.row(0, named=True) == {
        "game_id": game,
        "api_rows": 2,
        "r2_rows": 1,
        "api_only": 1,
        "r2_only": 0,
        "mismatched_values": 1,
    }
    assert "| offense_score | 1 |" in capsys.readouterr().out
