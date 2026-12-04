"""Behavior tests for scoring events, try parsing and final-score reconciliation."""

import polars as pl
import pytest

from cfb_epa.columns import DRIVES
from cfb_epa.events import (
    DEF_TWO,
    TWO_FAIL,
    TWO_GOOD,
    XP_GOOD,
    XP_MISS,
    crosscheck_drives,
    extract_events,
    points_ledger,
    reconcile,
    try_result,
)
from cfb_epa.plays import add_play_seq, build
from tests.cfb_epa.test_plays import make_games, make_plays


def sequenced(*rows: dict) -> pl.DataFrame:
    """Plays in the given order (play_seq 1..n via drive order on ids 1..n)."""
    numbered = [{"id": -i, "play_number": i, **row} for i, row in enumerate(rows, 1)]
    return add_play_seq(make_plays(*numbered))


def play(play_type: str, offense: str = "A", text: str = "", scoring=True) -> dict:
    return {
        "offense": offense,
        "defense": "B" if offense == "A" else "A",
        "play_type": play_type,
        "play_text": text,
        "scoring": scoring,
    }


def td(offense: str, text: str, play_type: str = "Passing Touchdown") -> dict:
    return play(play_type, offense, text)


def test_offense_touchdown_and_field_goal_credit_the_offense():
    plays = sequenced(
        td("A", "pass for a TD (K KICK)"),
        play("Field Goal Good", "B"),
    )

    events, unmapped = extract_events(plays)

    assert events.select("scoring_team", "kind", "side").rows() == [
        ("A", "TD", "offense"),
        ("B", "FG", "offense"),
    ]
    assert unmapped.is_empty()


def test_pick_six_safety_and_return_tds_credit_the_defense():
    plays = sequenced(
        td("A", "pass intercepted, return for a TD", "Interception Return Touchdown"),
        play("Safety", "A"),
        td("B", "B punts, returned for a TD", "Punt Return Touchdown"),
        td("A", "A kicks off, returned for a TD", "Kickoff Return Touchdown"),
    )

    events, _ = extract_events(plays)

    assert events.select("scoring_team", "kind").rows() == [
        ("B", "TD"),
        ("B", "SAFETY"),
        ("A", "TD"),
        ("B", "TD"),
    ]


def test_try_rows_are_not_events_even_when_typed_as_touchdowns():
    plays = sequenced(
        td("A", "run for a TD"),
        play("Uncategorized", text="K.Kicker extra point is good."),
        td("A", "TWO-POINT CONVERSION ATTEMPT. QB pass. TWO-POINT ATTEMPT FAILS."),
        play("Two Point Pass", text="two-point conversion failed", scoring=False),
    )

    events, unmapped = extract_events(plays)

    assert events["play_seq"].to_list() == [1]
    assert unmapped.is_empty()


def test_unmapped_scoring_play_is_reported_not_raised():
    plays = sequenced(
        td("A", "run for a TD", "Rushing Touchdown"),
        {"play_type": "Rush", "play_text": "run 20 yds TOUCHDOWN", "scoring": True},
    )

    events, unmapped = extract_events(plays)

    assert events.height == 1
    assert unmapped.select("play_type", "play_seq").rows() == [("Rush", 2)]


def test_build_counts_and_flags_unmapped_scoring_plays():
    plays = sequenced(
        {"play_type": "Punt", "play_text": "returns for a TD", "scoring": True}
    )

    result = build(
        plays.drop("play_seq", "play_seq_source"),
        make_games({}),
        pl.DataFrame(schema=DRIVES),
    )

    assert result.dq["unmapped_scoring_plays"].to_list() == [1]
    assert result.table["flag_unmapped_scoring"].to_list() == [True]


def test_duplicate_event_at_same_play_seq_raises():
    plays = sequenced(td("A", "run for a TD"), td("A", "run for a TD")).with_columns(
        play_seq=pl.lit(1, pl.Int64)
    )

    with pytest.raises(ValueError, match="same game_id/play_seq"):
        extract_events(plays)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("run for 2 yds for a TD (Blake Lynch KICK)", XP_GOOD),
        ("2 Yd Run (Matt Ruffolo PAT blocked)", XP_MISS),
        ("Run (Ben Freehill PAT failed)", XP_MISS),
        ("TOUCHDOWN, clock 04:56 #40 C.Wilbanks kick attempt good (H: #1 X)", XP_GOOD),
        ("TOUCHDOWN #40 C.Wilbanks kick attempt failed (H: #1 X)", XP_MISS),
        ("for a TD (Two-Point Pass Conversion Failed)", TWO_FAIL),
        (
            "for a TD (AJ Bianco Pass to Jett Carpenter for Two-Point Conversion)",
            TWO_GOOD,
        ),
        ("TWO-POINT CONVERSION ATTEMPT. TWO-POINT ATTEMPT SUCCEEDS.", TWO_GOOD),
        ("Coby Bryant return for defensive PAT", DEF_TWO),
        ("run for 6 yds for a TD", None),
    ],
)
def test_try_result_parses_pat_and_two_point_text(text, expected):
    frame = pl.DataFrame({"text": [text]})

    assert frame.select(try_result(pl.col("text"))).item() == expected


def _scoring_game() -> pl.DataFrame:
    return sequenced(
        td("A", "pass for a TD (K KICK)"),  # A 7
        td("B", "run for a TD (K PAT missed)"),  # B 6
        td("A", "run for a TD (QB Pass to WR for Two-Point Conversion)"),  # A 15
        play("Field Goal Good", "B"),  # B 9
        play("Safety", "B"),  # A 17
        td("B", "run for a TD (Two-Point Conversion failed)"),  # B 15
        play("Defensive 2pt Conversion", "B", "X return for defensive PAT"),  # A 19
    )


def _reconcile(plays, home_points, away_points):
    events, _ = extract_events(plays)
    games = make_games({"home_points": home_points, "away_points": away_points})
    return reconcile(points_ledger(plays, events), games).row(0, named=True)


def test_reconcile_rebuilds_final_score_with_xp_miss_and_two_point_tries():
    row = _reconcile(_scoring_game(), home_points=19, away_points=15)

    assert (row["home_points_events"], row["away_points_events"]) == (19, 15)
    assert row["game_reconciles"] is True


def test_reconcile_flags_a_game_whose_points_do_not_match():
    row = _reconcile(_scoring_game(), home_points=20, away_points=15)

    assert row["game_reconciles"] is False


def test_reconcile_never_passes_unknown_official_points():
    row = _reconcile(_scoring_game(), home_points=None, away_points=None)

    assert row["game_reconciles"] is False


def test_crosscheck_drives_compares_event_with_drive_result():
    plays = sequenced(
        {**td("A", "pass for a TD (K KICK)"), "drive_id": 1},
        {**td("A", "pick six", "Interception Return Touchdown"), "drive_id": 2},
        {"play_type": "Field Goal Good", "scoring": True, "drive_id": 3},
        {"play_type": "Field Goal Good", "scoring": True, "drive_id": 4},
    )
    drives = pl.DataFrame(
        {
            "id": [1, 2, 3],
            "offense": ["A", "A", "A"],
            "defense": ["B", "B", "B"],
            "drive_result": ["TD", "INT TD", "PUNT"],
        }
    ).cast({"id": pl.Int64})
    events, _ = extract_events(plays)

    checked = crosscheck_drives(events, drives)

    assert checked["status"].to_list() == [
        "agree",
        "agree",
        "drive_not_scoring",
        "no_drive",
    ]
