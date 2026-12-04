import io

import polars as pl
import pytest

from cfb_epa.cfbd import Request, cache_key
from cfb_epa.columns import API_GAMES
from scripts.phase0 import gap_test
from scripts.phase0.build_plays import table_key
from tests.cfb_epa.test_gap import cfbfastr_raw_from, nfl_raw_from, synthetic_plays

SENSITIVITY_TABLES = (
    "spread_coverage",
    "first_and_ten_spread",
    "first_and_ten_nonreconciling",
    "overview_nonreconciling",
    "cfbd_versions",
    "reconcile_profile_season",
    "reconcile_profile_game_class",
    "reconcile_profile_conference_pair",
    "reconcile_profile_conference",
)


class StubProject:
    """In-memory project bucket recording every write."""

    def __init__(self, frames):
        self.frames = frames
        self.writes = []

    def exists(self, key):
        return key in self.frames

    def get_parquet(self, key):
        return self.frames[key]

    def put_parquet(self, key, df):
        self.writes.append(key)
        self.frames[key] = df

    def put(self, key, data):
        self.writes.append(key)
        self.frames[key] = data


def full_project() -> StubProject:
    plays = synthetic_plays(seasons=gap_test.YEARS, games=3)
    frames = {}
    for year in gap_test.YEARS:
        part = plays.filter(pl.col("season") == year)
        frames[table_key(year)] = part
        frames[f"external/nflverse/pbp/play_by_play_{year}.parquet"] = nfl_raw_from(
            part
        )
        frames[f"external/cfbfastr/pbp/play_by_play_{year}.parquet"] = (
            cfbfastr_raw_from(part)
        )
    return StubProject(frames)


class StubSource:
    """In-memory read-only source bucket (list and get only)."""

    def __init__(self, files):
        self.files = files

    def list(self, prefix):
        return sorted(key for key in self.files if key.startswith(prefix))

    def get(self, key):
        return self.files[key]


# Synthetic game g of each season: (home conf, home level, away conf, away level,
# closing spread). Game 0 is FBS-FCS, the others FBS-FBS (as synthetic_plays).
GAMES = (
    ("SEC", "fbs", "Big Sky", "fcs", -20.0),
    ("SEC", "fbs", "ACC", "fbs", -3.0),
    ("Mountain West", "fbs", "Mid-American", "fbs", 10.0),
)


def _game_rows(year):
    return [(year * 100 + g, *game) for g, game in enumerate(GAMES)]


def api_games(year) -> pl.DataFrame:
    """A CFBD /games response: every API_GAMES column, mostly null."""
    rows = [
        {
            **dict.fromkeys(API_GAMES.columns),
            "id": game_id,
            "season": year,
            "week": 1,
            "seasonType": "regular",
            "homeConference": home,
            "homeClassification": home_level,
            "awayConference": away,
            "awayClassification": away_level,
            "homePoints": 21,
            "awayPoints": 14,
        }
        for game_id, home, home_level, away, away_level, _ in _game_rows(year)
    ]
    return pl.DataFrame(rows, infer_schema_length=None)


def api_lines(year) -> pl.DataFrame:
    """A CFBD /lines response: one row per game, providers in ``lines``."""
    line = dict.fromkeys(
        ("formattedSpread", "overUnder", "overUnderOpen", "homeMoneyline")
    )
    rows = [
        {
            **dict.fromkeys(
                (
                    "season",
                    "seasonType",
                    "week",
                    "startDate",
                    "homeTeamId",
                    "homeTeam",
                    "homeConference",
                    "homeClassification",
                    "homeScore",
                    "awayTeamId",
                    "awayTeam",
                    "awayConference",
                    "awayClassification",
                    "awayScore",
                )
            ),
            "id": game_id,
            "lines": [
                {
                    **line,
                    "provider": provider,
                    "spread": value,
                    "spreadOpen": None,
                    "awayMoneyline": None,
                }
                for provider, value in (("a", spread), ("b", None))
            ],
        }
        for game_id, *_, spread in _game_rows(year)
    ]
    return pl.DataFrame(rows, infer_schema_length=None)


def source_lines_csv(year) -> bytes:
    """A source-bucket betting_lines CSV for every synthetic game of ``year``."""
    frame = pl.DataFrame(
        [
            {
                "year": year,
                "season_type": "regular",
                "week": 1,
                "game_id": game_id,
                "provider": "a",
                "spread": spread,
                "formatted_spread": "",
                "spread_open": spread,
                "over_under": 50.0,
                "over_under_open": 50.0,
                "home_moneyline": None,
                "away_moneyline": None,
            }
            for game_id, *_, spread in _game_rows(year)
        ],
        infer_schema_length=None,
    )
    buffer = io.BytesIO()
    frame.write_csv(buffer)
    return buffer.getvalue()


def sensitivity_inputs() -> tuple[StubProject, StubSource]:
    project = full_project()
    for year in gap_test.YEARS:
        games_key = cache_key(Request("games", year, season_type="both"))
        project.frames[games_key] = api_games(year)
    for year in gap_test.LINES_YEARS:
        lines_key = cache_key(Request("lines", year, season_type="both"))
        project.frames[lines_key] = api_lines(year)
    source = StubSource(
        {
            f"raw/betting_lines/year={year}/week=1/data.csv": source_lines_csv(year)
            for year in gap_test.SOURCE_LINE_YEARS
        }
    )
    return project, source


def test_required_keys_cover_both_eras_and_name_their_producers():
    keys = gap_test.required_keys()

    assert len(keys) == 3 * 10
    assert keys[table_key(2015)] == "scripts/phase0/build_plays.py"
    assert (
        keys["external/cfbfastr/pbp/play_by_play_2025.parquet"]
        == "scripts/phase0/fetch_external.py"
    )
    assert not any("2020" in key for key in keys)


def test_missing_inputs_exit_1_and_list_keys_with_their_scripts(capsys):
    project = full_project()
    del project.frames[table_key(2019)]
    del project.frames["external/nflverse/pbp/play_by_play_2023.parquet"]

    code = gap_test.main([], project=project)

    err = capsys.readouterr().err
    assert code == 1
    assert "2 input key(s) missing" in err
    assert f"{table_key(2019)}  (run scripts/phase0/build_plays.py)" in err
    assert (
        "external/nflverse/pbp/play_by_play_2023.parquet  "
        "(run scripts/phase0/fetch_external.py)"
    ) in err
    assert project.writes == []


def test_dry_run_writes_nothing(capsys):
    project = full_project()
    before = set(project.frames)

    code = gap_test.main(["--dry-run", "--bootstrap", "20"], project=project)

    out = capsys.readouterr().out
    assert code == 0
    assert project.writes == []
    assert set(project.frames) == before
    assert "# Phase 0 empirical gap test" in out
    assert "--dry-run: nothing written" in out


def test_run_writes_tables_and_heatmaps(capsys):
    project = full_project()

    code = gap_test.main(
        ["--bootstrap", "20", "--seed", "5", "--min-n", "10"], project=project
    )

    assert code == 0
    written = set(project.writes)
    for name in (
        "bucket_ep",
        "gaps_ranked",
        "drift",
        "filters",
        "coverage",
        "first_and_ten",
    ):
        assert f"derived/gap/v0/{name}.parquet" in written
    figures = [key for key in written if key.startswith("derived/gap/v0/fig/")]
    # 2 comparisons x 2 populations x 3 eras.
    assert len(figures) == 12
    assert all(project.frames[key][:4] == b"\x89PNG" for key in figures)
    assert "derived/gap/v0/fig/cfb_vs_nflfastr_fbs_fbs_pooled.png" in written
    out = capsys.readouterr().out
    assert "Garbage-time sensitivity" in out
    assert "Sanity: CFB empirical EP on 1st-and-10" in out
    assert "| 71-80 |" in out
    assert "mean_empirical_epa" in out


@pytest.mark.parametrize("flag", ["--bootstrap", "--min-n"])
def test_non_positive_counts_are_rejected(flag):
    with pytest.raises(SystemExit):
        gap_test.parse_args([flag, "0"])


@pytest.mark.parametrize("flag", ["--include-garbage-time", "--include-nonreconciling"])
def test_sensitivity_rejects_filter_flags(flag):
    with pytest.raises(SystemExit):
        gap_test.parse_args(["--sensitivity", flag])


def test_include_nonreconciling_keeps_games_the_default_drops(capsys):
    project = full_project()
    key = table_key(2016)
    project.frames[key] = project.frames[key].with_columns(
        game_reconciles=pl.lit(False)
    )

    gap_test.main(["--bootstrap", "5"], project=project)
    default = project.frames["derived/gap/v0/filters.parquet"]
    gap_test.main(["--bootstrap", "5", "--include-nonreconciling"], project=project)
    included = project.frames["derived/gap/v0/filters.parquet"]

    assert "game_not_reconciled" in default["reason"].to_list()
    assert "game_not_reconciled" not in included["reason"].to_list()
    assert "non-reconciling games included" in capsys.readouterr().out


def test_sensitivity_dry_run_writes_nothing(capsys):
    project, source = sensitivity_inputs()
    before = set(project.frames)

    code = gap_test.main(
        ["--sensitivity", "--dry-run", "--bootstrap", "10"],
        project=project,
        source=source,
    )

    out = capsys.readouterr().out
    assert code == 0
    assert project.writes == []
    assert set(project.frames) == before
    assert "# Phase 0 gap test: sensitivity checks" in out
    assert "Reconciliation profile by conference pair" in out
    assert "--dry-run: nothing written" in out


def test_sensitivity_run_writes_only_under_its_prefix(capsys):
    project, source = sensitivity_inputs()

    code = gap_test.main(
        ["--sensitivity", "--bootstrap", "10"], project=project, source=source
    )

    assert code == 0
    prefix = "derived/gap/v0/sensitivity/"
    assert set(project.writes) == {
        *(f"{prefix}{name}.parquet" for name in SENSITIVITY_TABLES),
        f"{prefix}summary.md",
    }
    coverage = project.frames[f"{prefix}spread_coverage.parquet"]
    # Every synthetic game has a spread from one bucket or the other.
    assert coverage["game_share"].to_list() == [1.0, 1.0, 1.0]
    variants = project.frames[f"{prefix}first_and_ten_spread.parquet"]
    assert set(variants["variant"]) == set(gap_test.SPREAD_VARIANTS)
    # Only game 1 of each season (spread -3) is within 7.
    n_cfb = dict(
        variants.filter(pl.col("era") == "pooled")
        .group_by("variant")
        .agg(pl.col("n_cfb").sum())
        .iter_rows()
    )
    assert n_cfb["cfb_spread_le_7"] * 2 == n_cfb["all_games"]


def test_sensitivity_lists_missing_lines_and_games(capsys):
    project, source = sensitivity_inputs()
    del project.frames[cache_key(Request("lines", 2016, season_type="both"))]
    del project.frames[cache_key(Request("games", 2023, season_type="both"))]
    del source.files["raw/betting_lines/year=2021/week=1/data.csv"]

    code = gap_test.main(["--sensitivity"], project=project, source=source)

    err = capsys.readouterr().err
    assert code == 1
    assert "3 input key(s) missing" in err
    assert "raw/cfbd/lines/year=2016" in err
    assert "raw/cfbd/games/year=2023" in err
    assert "raw/betting_lines/year=2021/week=*/data.csv  (source bucket)" in err
    assert project.writes == []
