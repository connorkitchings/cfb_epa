"""Behavior tests for next-score labeling on a hand-built A vs B game."""

import polars as pl
import pytest

from cfb_epa.labels import POINTS, label_next_score

GAME = 1

# (play_seq, period, offense) — play_id is 100 + play_seq.
DRIVES = [
    # Half 1
    (1, 1, "B"), (2, 1, "B"), (3, 1, "B"),  # B drive, punt
    (4, 1, "A"), (5, 1, "A"), (6, 1, "A"),  # A drive, TD on 6
    (7, 2, "B"), (8, 2, "B"),  # B drive, FG on 8
    (9, 2, "A"), (10, 2, "A"),  # A drive, half ends with no score
    # Half 2
    (11, 3, "B"), (12, 3, "B"),  # B drive, punt
    (13, 3, "A"), (14, 3, "A"),  # A tackled in own end zone on 14 (safety for B)
    (15, 4, "B"),  # B drive, turnover on downs
    (16, 4, "A"),  # A intercepted, B returns for TD
    (17, 4, "B"),  # B kneels out regulation
    # Overtime
    (18, 5, "A"), (19, 5, "A"),  # A scores OT TD on 19
]  # fmt: skip

EVENTS = [
    (6, 1, "A", "TD"),
    (8, 2, "B", "FG"),
    (14, 3, "B", "SAFETY"),
    (16, 4, "B", "TD"),
    (19, 5, "A", "TD"),
]


def make_plays(game_id: int = GAME, drives=DRIVES) -> pl.DataFrame:
    return pl.DataFrame(
        {
            "game_id": [game_id] * len(drives),
            "play_id": [game_id * 1000 + 100 + seq for seq, _, _ in drives],
            "period": [period for _, period, _ in drives],
            "play_seq": [seq for seq, _, _ in drives],
            "offense": [off for _, _, off in drives],
            "defense": ["B" if off == "A" else "A" for _, _, off in drives],
            "yards_to_goal": [50] * len(drives),
        }
    )


def make_events(game_id: int = GAME, events=EVENTS) -> pl.DataFrame:
    return pl.DataFrame(
        {
            "game_id": [game_id] * len(events),
            "period": [period for _, period, _, _ in events],
            "play_seq": [seq for seq, _, _, _ in events],
            "scoring_team": [team for _, _, team, _ in events],
            "kind": [kind for _, _, _, kind in events],
        }
    )


@pytest.fixture
def labeled() -> dict[int, tuple[str, int]]:
    out = label_next_score(make_plays(), make_events())
    return {
        seq: (cls, pts)
        for seq, cls, pts in out.select(
            "play_seq", "next_score_class", "next_score_points"
        ).iter_rows()
    }


def test_offense_td_drive_labels_offense_td_and_prior_drive_def_td(labeled):
    assert [labeled[s] for s in (4, 5, 6)] == [("OFF_TD", 7)] * 3
    assert [labeled[s] for s in (1, 2, 3)] == [("DEF_TD", -7)] * 3


def test_pick_six_labels_intercepted_offense_def_td(labeled):
    assert labeled[16] == ("DEF_TD", -7)
    assert labeled[15] == ("OFF_TD", 7)


def test_field_goal_drive_labels_off_fg(labeled):
    assert [labeled[s] for s in (7, 8)] == [("OFF_FG", 3)] * 2


def test_safety_labels_tackled_offense_def_safety_and_prior_opponent_off_safety(
    labeled,
):
    assert [labeled[s] for s in (13, 14)] == [("DEF_SAFETY", -2)] * 2
    assert [labeled[s] for s in (11, 12)] == [("OFF_SAFETY", 2)] * 2


def test_scoreless_end_of_half_labels_no_score_despite_second_half_scores(labeled):
    assert [labeled[s] for s in (9, 10)] == [("NO_SCORE", 0)] * 2
    assert labeled[17] == ("NO_SCORE", 0)


def test_scoring_play_labels_its_own_score(labeled):
    assert labeled[6] == ("OFF_TD", 7)
    assert labeled[8] == ("OFF_FG", 3)
    assert labeled[14] == ("DEF_SAFETY", -2)


def test_overtime_plays_dropped_from_output(labeled):
    assert 18 not in labeled and 19 not in labeled
    assert len(labeled) == 17


def test_output_adds_half_and_passes_through_extra_columns():
    out = label_next_score(make_plays(), make_events())
    assert out["yards_to_goal"].to_list() == [50] * 17
    assert out.filter(pl.col("period") <= 2)["half"].unique().to_list() == [1]
    assert out.filter(pl.col("period") >= 3)["half"].unique().to_list() == [2]
    assert set(out["next_score_class"].cast(pl.Utf8)) <= set(POINTS)


def test_scoring_team_matching_neither_side_raises_value_error():
    events = make_events().with_columns(
        pl.when(pl.col("play_seq") == 8)
        .then(pl.lit("C"))
        .otherwise(pl.col("scoring_team"))
        .alias("scoring_team")
    )
    with pytest.raises(ValueError, match=r"game_id=1 play_id=1107"):
        label_next_score(make_plays(), events)


def test_missing_required_column_raises_value_error():
    with pytest.raises(ValueError, match=r"missing required columns: \['offense'\]"):
        label_next_score(make_plays().drop("offense"), make_events())


def test_unknown_event_kind_raises_value_error():
    events = make_events().with_columns(pl.lit("XP").alias("kind"))
    with pytest.raises(ValueError, match="unknown kinds"):
        label_next_score(make_plays(), events)


def test_two_events_on_same_play_raise_value_error():
    events = make_events()
    with pytest.raises(ValueError, match="more than one event"):
        label_next_score(make_plays(), pl.concat([events, events.head(1)]))


def test_interleaved_games_keep_labels_separate_and_preserve_input_order():
    # Game 2: A scores a TD on play 2; nothing else happens.
    game2_plays = make_plays(2, [(1, 1, "A"), (2, 1, "A"), (3, 2, "B")])
    game2_events = make_events(2, [(2, 1, "A", "TD")])
    game1_plays = make_plays()
    plays = pl.concat(
        [game1_plays.slice(0, 4), game2_plays, game1_plays.slice(4)]
    ).reverse()
    events = pl.concat([make_events(), game2_events])

    out = label_next_score(plays, events)

    regulation = plays.filter(pl.col("period") <= 4)
    assert out["play_id"].to_list() == regulation["play_id"].to_list()
    by_id = dict(zip(out["play_id"], out["next_score_class"].cast(pl.Utf8)))
    assert [by_id[i] for i in (2101, 2102, 2103)] == ["OFF_TD", "OFF_TD", "NO_SCORE"]
    # Game 1 play_seq 1-3 must not see game 2's TD (same play_seq range).
    assert [by_id[i] for i in (1101, 1102, 1103)] == ["DEF_TD"] * 3
