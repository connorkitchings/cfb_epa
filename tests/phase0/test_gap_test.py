import polars as pl
import pytest

from scripts.phase0 import gap_test
from scripts.phase0.build_plays import table_key
from tests.cfb_epa.test_gap import cfbfastr_raw_from, nfl_raw_from, synthetic_plays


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
