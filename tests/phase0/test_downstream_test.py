import polars as pl
import pytest

from cfb_epa.columns import API_GAMES
from scripts.phase0 import downstream_test
from scripts.phase0.build_plays import table_key
from tests.cfb_epa.test_downstream import synthetic
from tests.phase0.test_build_plays import api_frame
from tests.phase0.test_gap_test import StubProject

TOTALS_KEYS = {
    f"derived/downstream/v0/totals/{name}.parquet"
    for name in ("predictions", "mae", "paired", "calibration")
}


def full_project() -> StubProject:
    plays, fastr, games = synthetic(seasons=downstream_test.YEARS, weeks=6)
    frames = {}
    for year in downstream_test.YEARS:
        part = plays.filter(pl.col("season") == year)
        frames[table_key(year)] = part
        frames[downstream_test.cfbfastr_key(year)] = fastr.filter(
            pl.col("game_id").is_in(part["game_id"].implode())
        )
        frames[downstream_test.games_key(year)] = api_frame(
            API_GAMES, games.filter(pl.col("season") == year).to_dicts()
        )
    return StubProject(frames)


def test_required_keys_cover_both_eras_and_name_their_producers():
    keys = downstream_test.required_keys()

    assert len(keys) == 3 * 10
    assert keys[downstream_test.games_key(2025)] == "scripts/phase0/fetch_cfbd.py"
    assert not any("2020" in key for key in keys)


def test_missing_inputs_exit_1_and_list_keys_with_their_scripts(capsys):
    project = full_project()
    del project.frames[table_key(2019)]
    del project.frames[downstream_test.games_key(2023)]

    code = downstream_test.main([], project=project)

    err = capsys.readouterr().err
    assert code == 1
    assert "2 input key(s) missing" in err
    assert f"{table_key(2019)}  (run scripts/phase0/build_plays.py)" in err
    assert project.writes == []


def test_dry_run_writes_nothing_and_prints_verdict(capsys):
    project = full_project()
    before = set(project.frames)

    code = downstream_test.main(["--dry-run", "--bootstrap", "20"], project=project)

    out = capsys.readouterr().out
    assert code == 0
    assert project.writes == []
    assert set(project.frames) == before
    assert "# Phase 0 downstream test" in out
    assert "VERDICT: " in out
    assert "--dry-run: nothing written" in out


def test_run_writes_tables_and_summary(capsys):
    project = full_project()

    code = downstream_test.main(
        ["--bootstrap", "20", "--seed", "1", "--ridge-lambda", "5"], project=project
    )

    assert code == 0
    assert (
        set(project.writes)
        == {
            f"derived/downstream/v0/{name}"
            for name in ("predictions.parquet", "mae.parquet", "paired.parquet")
        }
        | {"derived/downstream/v0/summary.md"}
        | TOTALS_KEYS
    )
    summary = project.frames["derived/downstream/v0/summary.md"].decode()
    assert "Ridge λ=5.0" in summary
    assert "VERDICT: " in summary


def test_run_writes_totals_tables_and_totals_verdict(capsys):
    project = full_project()

    code = downstream_test.main(["--bootstrap", "20"], project=project)

    assert code == 0
    assert TOTALS_KEYS <= set(project.writes)
    totals_mae = project.frames["derived/downstream/v0/totals/mae.parquet"]
    assert "mean_total" in totals_mae["source"].to_list()
    totals_paired = project.frames["derived/downstream/v0/totals/paired.parquet"]
    assert "mean_total" not in totals_paired["source"].to_list()
    summary = project.frames["derived/downstream/v0/summary.md"].decode()
    assert summary.index("VERDICT: ") < summary.index("## Totals")
    assert "VERDICT (totals): " in summary.split("## Totals")[1]


def test_dry_run_prints_totals_verdict(capsys):
    code = downstream_test.main(
        ["--dry-run", "--bootstrap", "20"], project=full_project()
    )

    assert code == 0
    assert "VERDICT (totals): " in capsys.readouterr().out


@pytest.mark.parametrize("flag", ["--bootstrap", "--ridge-lambda"])
def test_non_positive_settings_are_rejected(flag):
    with pytest.raises(SystemExit):
        downstream_test.main([flag, "0"], project=StubProject({}))
