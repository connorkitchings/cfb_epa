"""Behavior tests for the unified play table on hand-built A vs B games."""

import polars as pl
import pytest

from cfb_epa.columns import DRIVES, PLAYS
from cfb_epa.plays import (
    FBS_FBS,
    FBS_FCS,
    FCS_FCS,
    SEQ_DRIVE,
    SEQ_ESPN,
    UNKNOWN,
    add_play_seq,
    build,
    dedupe_plays,
    flag_stale_period,
    game_class,
    garbage_time,
    overlay_api_ppa,
    play_type_audit,
)

GAME = 401
PLAY_SCHEMA = pl.Schema({**PLAYS, "season": pl.Int64})
BASE_PLAY = {
    "game_id": GAME,
    "drive_id": 4011,
    "drive_number": 1,
    "play_number": 1,
    "period": 1,
    "clock_minutes": 10,
    "clock_seconds": 0,
    "offense": "A",
    "defense": "B",
    "offense_score": 0,
    "defense_score": 0,
    "home": "A",
    "away": "B",
    "play_type": "Rush",
    "play_text": "run for 3 yds",
    "scoring": False,
    "season": 2023,
}


def espn_id(period: int, minutes: int, seconds: int, n: int = 1, game: int = GAME):
    """CFBD/ESPN play id: game_id + 1 PP (99-MM) (99-SS) NN."""
    return int(f"{game}1{period:02d}{99 - minutes:02d}{99 - seconds:02d}{n:02d}")


def make_plays(*rows: dict) -> pl.DataFrame:
    return pl.DataFrame([{**BASE_PLAY, **row} for row in rows], schema=PLAY_SCHEMA)


def make_games(*rows: dict) -> pl.DataFrame:
    base = {
        "id": GAME,
        "season": 2023,
        "week": 1,
        "season_type": "regular",
        "home_team": "A",
        "away_team": "B",
        "home_classification": "fbs",
        "away_classification": "fbs",
        "home_points": 0,
        "away_points": 0,
    }
    return pl.DataFrame([{**base, **row} for row in rows])


# --- dedupe -----------------------------------------------------------------


def test_dedupe_keeps_distinct_ids_even_when_play_number_collides():
    plays = make_plays(
        {"id": 1, "play_number": 1},
        {"id": 2, "play_number": 1},  # same play_number, different play
        {"id": 2, "play_number": 1},  # exact duplicate row
    )

    deduped, stats = dedupe_plays(plays)

    assert sorted(deduped["id"].to_list()) == [1, 2]
    assert stats == {"dupes_dropped": 1, "dupe_ids_conflicting": 0}


def test_dedupe_flags_duplicate_ids_with_differing_content():
    plays = make_plays({"id": 1, "yards_gained": 3}, {"id": 1, "yards_gained": 9})

    deduped, stats = dedupe_plays(plays)

    assert deduped.height == 1
    assert stats == {"dupes_dropped": 1, "dupe_ids_conflicting": 1}


# --- play_seq ---------------------------------------------------------------


def test_play_seq_follows_espn_id_when_drive_numbers_are_misassigned():
    plays = make_plays(
        {"id": espn_id(3, 6, 14), "drive_number": 1},  # third-quarter drive as #1
        {"id": espn_id(1, 15, 0), "drive_number": 2},
        {"id": espn_id(1, 14, 54), "drive_number": 2, "play_number": 2},
    )

    seq = add_play_seq(plays)

    assert seq["id"].to_list() == [
        espn_id(1, 15, 0),
        espn_id(1, 14, 54),
        espn_id(3, 6, 14),
    ]
    assert seq["play_seq"].to_list() == [1, 2, 3]
    assert seq["play_seq_source"].unique().to_list() == [SEQ_ESPN]


def test_play_seq_falls_back_to_drive_order_for_non_espn_ids():
    plays = make_plays(
        {"id": -12, "drive_number": 2, "play_number": 1},
        {"id": -10, "drive_number": 1, "play_number": 1},
        {"id": -11, "drive_number": 1, "play_number": 2},
    )

    seq = add_play_seq(plays)

    assert seq["id"].to_list() == [-10, -11, -12]
    assert seq["play_seq_source"].unique().to_list() == [SEQ_DRIVE]


def test_play_seq_falls_back_when_an_espn_id_has_no_clock():
    unknown_clock = int(f"{GAME}101000001")  # MMSS == 0000 in regulation
    plays = make_plays(
        {"id": espn_id(1, 15, 0), "drive_number": 1, "play_number": 1},
        {"id": unknown_clock, "drive_number": 1, "play_number": 2},
    )

    seq = add_play_seq(plays)

    assert seq["id"].to_list() == [espn_id(1, 15, 0), unknown_clock]
    assert seq["play_seq_source"].unique().to_list() == [SEQ_DRIVE]


# --- stale period ---------------------------------------------------------------


def _clock_rows(rows):
    plays = make_plays(
        *(
            {
                "id": i,
                "play_number": i,
                "period": p,
                "clock_minutes": m,
                "clock_seconds": s,
            }
            for i, (p, m, s) in enumerate(rows, start=1)
        )
    )
    return add_play_seq(plays)


def test_stale_period_flags_fresh_clock_under_previous_label_until_label_changes():
    plays = _clock_rows(
        [
            (1, 15, 0),
            (1, 5, 0),
            (1, 0, 0),  # end of first quarter
            (1, 15, 0),  # second quarter starts, still labeled 1
            (1, 14, 20),
            (2, 13, 50),  # label catches up
            (2, 13, 10),
        ]
    )

    assert flag_stale_period(plays).to_list() == [
        False, False, False, True, True, False, False
    ]  # fmt: skip


def test_stale_period_ignores_correct_quarter_changes_and_unknown_clocks():
    plays = _clock_rows(
        [
            (1, 0, 0),  # unknown clock before the opening kickoff
            (1, 15, 0),
            (1, 0, 0),
            (2, 15, 0),
            (2, 14, 0),
        ]
    )

    assert not flag_stale_period(plays).any()


# --- garbage time -------------------------------------------------------------


def _margins():
    return make_plays(
        {"id": 1, "period": 3, "offense_score": 35, "defense_score": 0},
        {"id": 2, "period": 3, "offense_score": 0, "defense_score": 34},
        {"id": 3, "period": 4, "offense_score": 3, "defense_score": 30},
        {"id": 4, "period": 4, "offense_score": 26, "defense_score": 0},
        {"id": 5, "period": 2, "offense_score": 56, "defense_score": 0},
        {"id": 6, "period": 5, "offense_score": 50, "defense_score": 0},
    )


def test_garbage_time_uses_default_thresholds_on_absolute_margin():
    assert garbage_time(_margins()).to_list() == [
        True,
        False,
        True,
        False,
        False,
        False,
    ]


def test_garbage_time_thresholds_are_parameters():
    flags = garbage_time(_margins(), q3_lead=34, q4_lead=28)

    assert flags.to_list() == [True, True, False, False, False, False]


# --- game classification ------------------------------------------------------


@pytest.mark.parametrize(
    ("home", "away", "expected"),
    [
        ("fbs", "fbs", FBS_FBS),
        ("fcs", "FBS", FBS_FCS),
        ("fbs", "fcs", FBS_FCS),
        ("fcs", "fcs", FCS_FCS),
        ("fbs", "ii", UNKNOWN),
        (None, "fbs", UNKNOWN),
    ],
)
def test_game_class(home, away, expected):
    frame = pl.DataFrame(
        {"h": [home], "a": [away]}, schema={"h": pl.String, "a": pl.String}
    )

    assert frame.select(game_class(pl.col("h"), pl.col("a"))).item() == expected


def test_build_excludes_fcs_fcs_and_unknown_games_and_counts_them():
    plays = make_plays(
        {"id": 1, "game_id": 401},
        {"id": 2, "game_id": 402},
        {"id": 3, "game_id": 403},  # no games row -> unknown
    )
    games = make_games(
        {"id": 401, "away_classification": "fcs"},
        {"id": 402, "home_classification": "fcs", "away_classification": "fcs"},
    )

    result = build(plays, games, pl.DataFrame(schema=DRIVES))

    assert result.table["game_id"].to_list() == [401]
    assert result.table["game_class"].to_list() == [FBS_FCS]
    assert result.table["is_regular_season"].to_list() == [True]
    dq = result.dq.row(0, named=True)
    assert (dq["games_fbs_fcs"], dq["games_fcs_fcs"], dq["games_unknown"]) == (1, 1, 1)
    assert dq["plays_in_excluded_games"] == 2
    assert dq["missing_drive_plays"] == 1


# --- play-type audit ----------------------------------------------------------


def test_play_type_audit_highlights_returns_listed_as_offense():
    plays = make_plays(
        {"id": 1, "play_type": "Rush"},
        {"id": 2, "play_type": "Punt Return", "offense": "B", "defense": "A"},
    ).with_columns(drive_offense=pl.lit("A"))

    audit = play_type_audit(plays)

    flagged = audit.filter(pl.col("is_return_type") & ~pl.col("matches_drive_offense"))
    assert flagged.select("play_type", "plays").rows() == [("Punt Return", 1)]


# --- API ppa overlay ----------------------------------------------------------


def ppa_plays(*pairs: tuple[int, float | None]) -> pl.DataFrame:
    return make_plays(*({"id": i, "ppa": ppa} for i, ppa in pairs))


def test_overlay_joins_api_ppa_by_id_not_row_order():
    r2 = ppa_plays((1, 0.1), (2, 0.2), (3, 0.3))
    api = ppa_plays((3, 0.33), (1, 0.1), (2, 0.2))  # shuffled

    plays, _ = overlay_api_ppa(r2, api)

    assert plays["id"].to_list() == [1, 2, 3]
    assert plays["ppa_api"].to_list() == [0.1, 0.2, 0.33]
    assert plays["ppa_r2_capture"].to_list() == [0.1, 0.2, 0.3]
    assert plays["ppa"].to_list() == [0.1, 0.2, 0.3]


def test_overlay_null_or_missing_api_ppa_stays_null():
    r2 = ppa_plays((1, 0.1), (2, 0.2))
    api = ppa_plays((1, None))  # play 2 absent from the API

    plays, _ = overlay_api_ppa(r2, api)

    assert plays["ppa_api"].to_list() == [None, None]


def test_overlay_keeps_row_count_and_order_with_duplicates_on_both_sides():
    r2 = ppa_plays((2, 0.2), (1, 0.1), (2, 0.2))
    api = ppa_plays((1, None), (1, 0.15), (2, 0.2), (2, 0.2))

    plays, _ = overlay_api_ppa(r2, api)

    assert plays["id"].to_list() == [2, 1, 2]
    assert plays["ppa_api"].to_list() == [0.2, 0.15, 0.2]


def test_overlay_conflicting_duplicate_api_ppa_raises():
    with pytest.raises(ValueError, match="conflicting API ppa"):
        overlay_api_ppa(ppa_plays((1, 0.1)), ppa_plays((1, 0.1), (1, 0.2)))


def test_overlay_report_counts_nulls_differences_and_api_only_plays():
    r2 = ppa_plays((1, 0.1), (2, 0.2), (3, 0.3), (4, None))
    api = ppa_plays((1, 0.1 + 1e-12), (2, 0.25), (4, 0.4), (8, 0.8), (9, None))

    _, report = overlay_api_ppa(r2, api)

    assert report.to_dicts() == [
        {
            "season": 2023,
            "plays": 4,
            "ppa_api_null": 1,
            "ppa_api_ne_r2": 1,
            "api_plays_not_in_r2": 2,
        }
    ]


def test_build_passes_ppa_overlay_columns_through():
    r2 = ppa_plays((1, 0.1), (1, 0.1), (2, 0.2))
    plays, _ = overlay_api_ppa(r2, ppa_plays((1, 0.5)))

    result = build(plays, make_games({}), pl.DataFrame(schema=DRIVES))

    by_id = result.table.select("id", "ppa", "ppa_api", "ppa_r2_capture").sort("id")
    assert by_id.rows() == [(1, 0.1, 0.5, 0.1), (2, 0.2, None, 0.2)]
    dq = result.dq.row(0, named=True)
    assert (dq["dupes_dropped"], dq["dupe_ids_conflicting"]) == (1, 0)
