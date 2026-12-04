import polars as pl

from cfb_epa.columns import PLAYS
from cfb_epa.crosscheck import compare_plays


def plays(rows: list[dict]) -> pl.DataFrame:
    base = {name: None for name in PLAYS.names()}
    return pl.DataFrame([{**base, **row} for row in rows], schema=PLAYS)


def row(id_, game_id=1, **fields) -> dict:
    defaults = {
        "ppa": 0.5,
        "offense_score": 0,
        "defense_score": 0,
        "period": 1,
        "clock_minutes": 10,
        "clock_seconds": 0,
    }
    return {"id": id_, "game_id": game_id, **defaults, **fields}


def test_identical_plays_report_no_mismatches():
    df = plays([row(1), row(2)])

    result = compare_plays(df, df)

    assert result["api_only_ids"] == result["r2_only_ids"] == []
    assert set(result["mismatch_counts"].values()) == {0}
    assert result["diff"].height == 0


def test_one_sided_ids_are_reported_per_side():
    api = plays([row(1), row(2), row(3, game_id=2)])
    r2 = plays([row(1), row(4, game_id=3)])

    result = compare_plays(api, r2)

    assert result["api_only_ids"] == [2, 3]
    assert result["r2_only_ids"] == [4]
    assert result["matched_rows"] == 1
    assert result["per_game"].rows() == [(1, 2, 1), (2, 1, 0), (3, 0, 1)]


def test_field_mismatches_include_null_vs_value():
    api = plays([row(1, period=2), row(2, ppa=None), row(3, clock_seconds=None)])
    r2 = plays([row(1), row(2), row(3, clock_seconds=None)])

    result = compare_plays(api, r2)

    assert result["mismatch_counts"]["period"] == 1
    assert result["mismatch_counts"]["ppa"] == 1
    assert result["mismatch_counts"]["clock_seconds"] == 0
    assert result["diff"].sort("id").select(
        "id", "field", "api_value", "r2_value"
    ).rows() == [
        (1, "period", "2", "1"),
        (2, "ppa", None, "0.5"),
    ]


def test_ppa_within_tolerance_is_not_a_mismatch():
    api = plays([row(1, ppa=0.5 + 1e-9), row(2, ppa=0.6)])
    r2 = plays([row(1), row(2)])

    result = compare_plays(api, r2)

    assert result["mismatch_counts"]["ppa"] == 1
    assert result["diff"]["id"].to_list() == [2]
