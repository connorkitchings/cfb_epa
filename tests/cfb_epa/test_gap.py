import math
import random

import polars as pl
import pytest

from cfb_epa import gap
from cfb_epa.labels import POINTS

FBS = "FBS-FBS"
# (down, distance, yards_to_goal) cycled through every synthetic game.
STATES = ((1, 10, 75), (2, 6, 70), (3, 3, 45), (1, 10, 20))
CLOCKS = ((14, 0), (9, 30), (4, 0), (1, 30))
CLASSES = list(POINTS)


def synthetic_plays(seasons=(2016, 2022), games=6, seed=1) -> pl.DataFrame:
    """A small v0-shaped play table: 16 plays per game over four periods."""
    rng = random.Random(seed)
    rows = []
    for season in seasons:
        for g in range(games):
            game_id = season * 100 + g
            for i in range(16):
                down, distance, ytg = STATES[i % 4]
                minutes, seconds = CLOCKS[i % 4]
                label = rng.choice(CLASSES)
                ppa = None if i % 5 == 0 else rng.uniform(-2, 2)
                offense, defense = ("A", "B") if (i // 2) % 2 == 0 else ("B", "A")
                rows.append(
                    {
                        "game_id": game_id,
                        "id": game_id * 1000 + i,
                        "season": season,
                        "game_class": FBS if g % 3 else "FBS-FCS",
                        "is_regular_season": True,
                        "period": 1 + i // 4,
                        "clock_minutes": minutes,
                        "clock_seconds": seconds,
                        "down": down,
                        "distance": distance,
                        "yards_to_goal": ytg,
                        "offense": offense,
                        "defense": defense,
                        "play_type": "Rush",
                        "scoring": False,
                        "play_seq": i + 1,
                        "ppa": ppa,
                        "ppa_api": ppa,
                        "ppa_r2_capture": (
                            None if season < 2019 or ppa is None else ppa + 0.25
                        ),
                        "next_score_class": label,
                        "next_score_points": POINTS[label],
                        "flag_stale_period": False,
                        "flag_garbage_time": i == 15,
                        "flag_unmapped_scoring": False,
                        "game_reconciles": True,
                    }
                )
    return pl.DataFrame(rows, infer_schema_length=None)


def nfl_raw_from(plays: pl.DataFrame) -> pl.DataFrame:
    """nflverse-shaped rows (float columns, Half1/Half2) for the same states."""
    states = gap.cfb_states(plays)
    return states.select(
        pl.col("game_id").cast(pl.String),
        pl.col("season").cast(pl.Int32),
        pl.lit("REG").alias("season_type"),
        pl.lit("run").alias("play_type"),
        pl.format("Half{}", pl.col("half")).alias("game_half"),
        pl.col("down").cast(pl.Float64),
        pl.col("distance").cast(pl.Float64).alias("ydstogo"),
        pl.col("yards_to_goal").cast(pl.Float64).alias("yardline_100"),
        pl.col("half_seconds_left").cast(pl.Float64).alias("half_seconds_remaining"),
        (pl.col("next_score_points") * 0.5).cast(pl.Float64).alias("ep"),
        # One closing line per game: -8, -4, 0, 4 or 8.
        ((pl.col("game_id") % 5) * 4.0 - 8.0).alias("spread_line"),
    )


def cfbfastr_raw_from(plays: pl.DataFrame) -> pl.DataFrame:
    """cfbfastR-shaped rows sharing the CFB (game_id, id) keys."""
    states = gap.cfb_states(plays)
    return states.select(
        "game_id",
        "id",
        "season",
        pl.lit("regular").alias("season_type"),
        "period",
        "down",
        "distance",
        pl.col("yards_to_goal").alias("start.yardsToEndzone"),
        pl.col("half_seconds_left").alias("start.TimeSecsRem"),
        pl.col("play_type").alias("orig_play_type"),
        pl.lit(1.5).alias("EP_start"),
    )


def bucketed(rows: list[dict]) -> pl.DataFrame:
    return gap.add_buckets(pl.DataFrame(rows))


# --- buckets ------------------------------------------------------------------


@pytest.mark.parametrize(
    ("distance", "band"),
    [
        (1, "1"),
        (2, "2-3"),
        (3, "2-3"),
        (4, "4-6"),
        (6, "4-6"),
        (7, "7-10"),
        (10, "7-10"),
        (11, "11+"),
        (25, "11+"),
        (0, None),
        (None, None),
    ],
)
def test_distance_band_edges(distance, band):
    df = pl.DataFrame({"d": [distance]}, schema={"d": pl.Int64})
    assert df.select(gap.distance_band(pl.col("d"))).item() == band


@pytest.mark.parametrize(
    ("ytg", "band"),
    [
        (1, "1-3"),
        (3, "1-3"),
        (4, "4-10"),
        (10, "4-10"),
        (11, "11-20"),
        (20, "11-20"),
        (21, "21-30"),
        (30, "21-30"),
        (31, "31-40"),
        (90, "81-90"),
        (91, "91-99"),
        (99, "91-99"),
        (0, None),
        (100, None),
    ],
)
def test_yard_band_red_zone_splits_and_tens(ytg, band):
    df = pl.DataFrame({"y": [ytg]}, schema={"y": pl.Int64})
    assert df.select(gap.yard_band(pl.col("y"))).item() == band


def test_yard_band_order_covers_every_band():
    labels = pl.DataFrame({"y": list(range(1, 100))}).select(gap.yard_band(pl.col("y")))
    assert labels.to_series().unique(maintain_order=True).to_list() == (
        gap.yard_band_order()
    )


@pytest.mark.parametrize(
    ("period", "minutes", "seconds", "last_two"),
    [
        (2, 2, 0, True),
        (2, 2, 1, False),
        (4, 0, 0, True),
        (4, 1, 59, True),
        (1, 2, 0, False),
        (3, 0, 30, False),
    ],
)
def test_last_two_minutes_uses_seconds_left_in_half(period, minutes, seconds, last_two):
    plays = pl.DataFrame(
        {
            "season": [2016],
            "period": [period],
            "clock_minutes": [minutes],
            "clock_seconds": [seconds],
            "down": [1],
            "distance": [10],
            "yards_to_goal": [75],
            "play_type": ["Rush"],
        }
    )
    assert gap.cfb_states(plays)["last_two_min"].item() is last_two


def test_overtime_and_bad_down_are_invalid_states():
    plays = pl.DataFrame(
        {
            "season": [2016, 2016, 2016],
            "period": [5, 1, 1],
            "clock_minutes": [0, 10, 10],
            "clock_seconds": [0, 0, 0],
            "down": [1, 0, 2],
            "distance": [10, 10, 10],
            "yards_to_goal": [25, 75, 75],
            "play_type": ["Rush"] * 3,
        }
    )
    assert gap.cfb_states(plays)["valid_state"].to_list() == [False, False, True]


@pytest.mark.parametrize(
    ("play_type", "play_class", "valid"),
    [
        ("Rush", gap.SCRIMMAGE, True),
        ("Punt", gap.SCRIMMAGE, True),
        ("Field Goal Good", gap.SCRIMMAGE, True),
        ("Penalty", gap.SCRIMMAGE, True),
        ("Kickoff", gap.NON_SCRIMMAGE, False),
        ("Kickoff Return (Offense)", gap.NON_SCRIMMAGE, False),
        ("Timeout", gap.NON_SCRIMMAGE, False),
        ("End Period", gap.NON_SCRIMMAGE, False),
        ("Brand New Type", gap.UNKNOWN_PLAY_TYPE, False),
        (None, gap.UNKNOWN_PLAY_TYPE, False),
    ],
)
def test_only_scrimmage_play_types_are_valid_states(play_type, play_class, valid):
    # Every row has a complete, valid-looking state (a kickoff from the 35).
    plays = pl.DataFrame(
        {
            "season": [2016],
            "period": [1],
            "clock_minutes": [15],
            "clock_seconds": [0],
            "down": [1],
            "distance": [10],
            "yards_to_goal": [65],
            "play_type": [play_type],
        },
        schema_overrides={"play_type": pl.String},
    )
    states = gap.cfb_states(plays)
    assert states["play_class"].item() == play_class
    assert states["valid_state"].item() is valid


def test_scrimmage_and_non_scrimmage_sets_are_disjoint():
    assert not gap.SCRIMMAGE_PLAY_TYPES & gap.NON_SCRIMMAGE_PLAY_TYPES


# --- bootstrap ----------------------------------------------------------------


def _alternating(n_games: int) -> pl.DataFrame:
    rows = [{"game_id": i % n_games, "k": "x", "v": 7.0 * (i % 2)} for i in range(400)]
    return pl.DataFrame(rows)


def test_game_bootstrap_is_deterministic_for_a_seed():
    df = _alternating(40)
    first = gap.game_bootstrap(df, ["k"], ["v"], n_boot=200, seed=3)
    again = gap.game_bootstrap(df, ["k"], ["v"], n_boot=200, seed=3)
    other = gap.game_bootstrap(df, ["k"], ["v"], n_boot=200, seed=4)
    assert first.equals(again)
    assert not first.equals(other)
    assert first.row(0, named=True)["mean"] == pytest.approx(3.5)
    assert first["n"].item() == 400


def test_game_bootstrap_ci_widens_when_plays_concentrate_in_fewer_games():
    spread = gap.game_bootstrap(_alternating(40), ["k"], ["v"], n_boot=500, seed=0)
    concentrated = gap.game_bootstrap(_alternating(4), ["k"], ["v"], n_boot=500, seed=0)

    def width(df):
        row = df.row(0, named=True)
        return row["ci_hi"] - row["ci_lo"]

    assert concentrated["games"].item() == 4
    assert width(concentrated) > 2 * width(spread)


# --- reweighting --------------------------------------------------------------


def _state(distance, ep=None, ytg=75, seconds=1000):
    row = {
        "down": 1,
        "distance": distance,
        "yards_to_goal": ytg,
        "half": 1,
        "half_seconds_left": seconds,
    }
    return row if ep is None else {**row, "ep": ep}


def test_reweighting_recovers_cfb_mix_mean():
    # Both distances fall in the 7-10 band. CFB is 3:1 distance 7:10; NFL 1:3.
    cfb = bucketed([_state(7)] * 3 + [_state(10)])
    nfl = bucketed([_state(7, 1.0)] + [_state(10, 3.0)] * 3)

    out = gap.reweight_nfl(cfb, nfl).row(0, named=True)

    assert out["nfl_raw_ep"] == pytest.approx(2.5)
    assert out["nfl_rw_ep"] == pytest.approx(0.75 * 1.0 + 0.25 * 3.0)
    assert out["cfb_uncovered_share"] == pytest.approx(0.0)
    assert out["cfb_mean_distance"] == pytest.approx(7.75)
    assert out["nfl_mean_distance"] == pytest.approx(9.25)


def test_reweighting_drops_nfl_only_cells_and_reports_uncovered_cfb_mass():
    cfb = bucketed([_state(7), _state(8)])  # distance 8 has no NFL plays
    nfl = bucketed([_state(7, 2.0), _state(9, 100.0)])  # 9 has no CFB plays

    out = gap.reweight_nfl(cfb, nfl).row(0, named=True)

    assert out["nfl_rw_ep"] == pytest.approx(2.0)
    assert out["cfb_uncovered_share"] == pytest.approx(0.5)


# --- empirical EPA ------------------------------------------------------------


@pytest.mark.parametrize(
    ("td_type", "td_flag"),
    [("Passing Touchdown", None), ("Rush", True)],  # mapped type; text-attributed
)
def test_empirical_epa_handles_possession_change_and_scoring_play(td_type, td_flag):
    plays = gap.cfb_states(
        pl.DataFrame(
            {
                "game_id": [1, 1, 1],
                "season": [2016] * 3,
                "play_seq": [1, 2, 3],
                "period": [1, 1, 1],
                "clock_minutes": [10, 9, 8],
                "clock_seconds": [0, 0, 0],
                "down": [1, 4, 1],
                "distance": [10, 5, 10],
                "yards_to_goal": [75, 70, 15],
                "offense": ["A", "A", "B"],
                "play_type": ["Rush", "Punt", td_type],
                "scoring": [False, False, td_flag],
                "next_score_points": [-7, -7, 7],
            }
        )
    )
    ep = plays.select(*gap.BUCKET).with_columns(ep=pl.Series([0.5, 0.2, 4.0]))

    out = gap.empirical_epa(plays, ep).sort("play_seq")

    assert out["empirical_epa"].to_list() == pytest.approx(
        [0.2 - 0.5, -4.0 - 0.2, 7.0 - 4.0]
    )


def test_empirical_epa_is_minus_ep_at_end_of_half_and_skips_invalid_rows():
    plays = gap.cfb_states(
        pl.DataFrame(
            {
                "game_id": [1, 1, 1, 1],
                "season": [2016] * 4,
                "play_seq": [1, 2, 3, 4],
                "period": [2, 2, 2, 3],
                "clock_minutes": [1, 0, 0, 15],
                "clock_seconds": [0, 30, 0, 0],
                "down": [1, None, 2, 1],
                "distance": [10, None, 10, 10],
                "yards_to_goal": [50, None, 50, 75],
                "offense": ["A", "A", "A", "B"],
                "play_type": ["Rush", "Timeout", "Rush", "Rush"],
                "scoring": [False] * 4,
                "next_score_points": [0, 0, 0, 0],
            }
        )
    )
    ep = (
        plays.filter("valid_state")
        .select(*gap.BUCKET)
        .unique()
        .with_columns(
            ep=pl.when(pl.col("down") == 1)
            .then(pl.when(pl.col("half") == 1).then(1.0).otherwise(0.3))
            .otherwise(0.6)
        )
    )

    out = gap.empirical_epa(plays, ep).sort("play_seq")

    assert out["play_seq"].to_list() == [1, 3, 4]
    assert out["empirical_epa"].to_list() == pytest.approx([0.6 - 1.0, -0.6, -0.3])


def test_next_state_after_punt_skips_timeout_and_kickoff_rows():
    plays = gap.cfb_states(
        pl.DataFrame(
            {
                "game_id": [1] * 4,
                "season": [2016] * 4,
                "play_seq": [1, 2, 3, 4],
                "period": [1] * 4,
                "clock_minutes": [10, 9, 9, 9],
                "clock_seconds": [0] * 4,
                "down": [4, 2, 1, 1],
                "distance": [5, 3, 10, 10],
                "yards_to_goal": [60, 30, 65, 80],
                "offense": ["A", "B", "A", "B"],
                "play_type": ["Punt", "Timeout", "Kickoff", "Rush"],
                "scoring": [False] * 4,
                "next_score_points": [0] * 4,
            }
        )
    )
    # Every row gets a distinct bucket EP, so choosing a wrong next row shows.
    ep = plays.select(*gap.BUCKET).with_columns(ep=pl.Series([0.5, 3.0, 2.0, 1.2]))

    out = gap.empirical_epa(plays, ep).sort("play_seq")

    assert out["play_seq"].to_list() == [1, 4]
    assert out["empirical_epa"].to_list() == pytest.approx([-1.2 - 0.5, -1.2])


# --- drift model --------------------------------------------------------------


def _labelled(rows):
    return pl.DataFrame(
        [{"down": d, "yard_band": y, "next_score_class": c} for d, y, c in rows]
    )


def test_bucket_model_log_loss_and_brier_match_hand_computation():
    train = _labelled([(1, "21-30", "OFF_TD"), (1, "21-30", "NO_SCORE")])
    test = _labelled([(1, "21-30", "OFF_TD")])
    keys = ("down", "yard_band")

    model = gap.fit_bucket_model(train, keys=keys, coarse_keys=("down",))
    scores = gap.score_bucket_model(model, test, keys=keys, coarse_keys=("down",))

    # Laplace alpha=1 over 7 classes: OFF_TD and NO_SCORE 2/9, others 1/9.
    assert scores["log_loss"] == pytest.approx(-math.log(2 / 9))
    assert scores["brier"] == pytest.approx(
        (2 / 9 - 1) ** 2 + (2 / 9) ** 2 + 5 * (1 / 9) ** 2
    )
    assert scores["n"] == 1


def test_bucket_model_falls_back_to_coarse_then_global():
    train = _labelled([(1, "21-30", "OFF_FG")] * 2 + [(2, "4-10", "OFF_TD")])
    keys = ("down", "yard_band")
    model = gap.fit_bucket_model(train, keys=keys, coarse_keys=("down",))

    coarse = gap.score_bucket_model(
        model,
        _labelled([(1, "91-99", "OFF_FG")]),
        keys=keys,
        coarse_keys=("down",),
    )
    overall = gap.score_bucket_model(
        model,
        _labelled([(3, "91-99", "OFF_FG")]),
        keys=keys,
        coarse_keys=("down",),
    )

    assert coarse["log_loss"] == pytest.approx(-math.log(3 / 9))
    assert overall["log_loss"] == pytest.approx(-math.log(3 / 10))


# --- full run -----------------------------------------------------------------


def _run(plays, **kwargs):
    return gap.run_gap_test(
        gap.cfb_states(plays),
        gap.nfl_states(nfl_raw_from(plays)),
        gap.cfbfastr_states(cfbfastr_raw_from(plays)),
        n_boot=50,
        seed=0,
        **kwargs,
    )


def test_cfbd_comparison_reads_ppa_api_and_excludes_its_nulls():
    # No garbage time, so every next state has a bucket EP and EPA is defined.
    # The older ``ppa`` column is a constant that must never reach the output.
    plays = synthetic_plays().with_columns(
        flag_garbage_time=pl.lit(False), ppa=pl.lit(100.0)
    )
    result = _run(plays)

    kept = (
        gap.cfb_states(plays)
        .with_columns(reason=gap.drop_reason(False))
        .filter(
            (pl.col("reason") == gap.KEPT)
            & (pl.col("game_class") == FBS)
            & pl.col("ppa_api").is_not_null()
        )
        .group_by(gap.BUCKET)
        .agg(pl.len().alias("n_expected"), pl.col("ppa_api").mean().alias("expected"))
    )
    ppa = result.bucket_ep.filter(
        (pl.col("source") == "cfbd_ppa")
        & (pl.col("population") == FBS)
        & (pl.col("era") == gap.POOLED)
    ).join(kept, on=list(gap.BUCKET))

    assert plays["ppa_api"].null_count() > 0
    assert result.coverage["ppa_null"].sum() > 0
    assert result.coverage["mean_ppa"].max() < 10
    assert ppa.height == kept.height
    assert ppa["n"].to_list() == ppa["n_expected"].to_list()
    assert ppa["mean"].to_list() == pytest.approx(ppa["expected"].to_list())


def test_run_reports_filters_eras_populations_and_drift():
    plays = synthetic_plays().with_columns(game_reconciles=pl.col("game_id") != 201601)
    result = _run(plays)

    reasons = dict(
        result.filters.group_by("reason").agg(pl.col("rows").sum()).iter_rows()
    )
    assert reasons["game_not_reconciled"] == 16
    assert reasons["garbage_time"] == 12 - 1
    assert set(result.gaps["era"]) == {"2015-2019", "2021-2025", gap.POOLED}
    assert set(result.gaps["population"]) == {FBS, "FBS-FCS"}
    assert set(result.gaps["comparison"]) == {
        "cfb_vs_nflfastr",
        "cfb_vs_cfbd",
        "cfb_vs_cfbfastr",
    }
    assert set(result.bucket_ep["garbage_time"]) == {"excluded", "included"}
    assert result.coverage["cfbfastr_join_rate"].min() == pytest.approx(1.0)
    assert result.gaps.filter(pl.col("comparison") == "cfb_vs_cfbfastr")[
        "method"
    ].unique().to_list() == ["play_join"]
    assert result.drift.height == 2 * 3


def test_non_scrimmage_and_unknown_rows_are_counted_and_kept_out_of_bucket_ep():
    # Game 201601 (FBS-FBS): play 1 is a kickoff from the 35 (1st and 10 at 65,
    # a valid-looking state), play 2 a timeout and play 3 an unknown type.
    play_type = (
        pl.when(pl.col("game_id") != 201601)
        .then(pl.col("play_type"))
        .otherwise(
            pl.col("play_seq").replace_strict(
                {1: "Kickoff", 2: "Timeout", 3: "Brand New Type"}, default="Rush"
            )
        )
    )
    plays = (
        synthetic_plays()
        .with_columns(flag_garbage_time=pl.lit(False))
        .with_columns(
            play_type=play_type,
            yards_to_goal=pl.when(pl.col("id") == 201601001)
            .then(65)
            .otherwise(pl.col("yards_to_goal")),
        )
    )

    result = _run(plays)

    reasons = dict(
        result.filters.group_by("reason").agg(pl.col("rows").sum()).iter_rows()
    )
    assert reasons["non_scrimmage"] == 2
    assert reasons["unknown_play_type"] == 1
    cfb_ep = result.bucket_ep.filter(
        (pl.col("source") == "cfb_empirical_ep")
        & (pl.col("population") == FBS)
        & (pl.col("era") == gap.POOLED)
        & (pl.col("garbage_time") == "excluded")
    )
    fbs_plays = plays.filter(pl.col("game_class") == FBS).height
    assert cfb_ep["n"].sum() == fbs_plays - 3
    # No synthetic scrimmage play is 1st down at 61-70; only the kickoff was.
    assert cfb_ep.filter(
        (pl.col("down") == 1) & (pl.col("yard_band") == "61-70")
    ).is_empty()


def test_cfbfastr_falls_back_to_own_states_when_play_ids_do_not_join():
    plays = synthetic_plays()
    fastr = cfbfastr_raw_from(plays).with_columns(pl.col("id") + 10**9)

    result = gap.run_gap_test(
        gap.cfb_states(plays),
        gap.nfl_states(nfl_raw_from(plays)),
        gap.cfbfastr_states(fastr),
        n_boot=20,
    )

    fastr_gaps = result.gaps.filter(pl.col("comparison") == "cfb_vs_cfbfastr")
    assert fastr_gaps["method"].unique().to_list() == ["own_states"]
    assert fastr_gaps["other_value"].drop_nulls().to_list() == pytest.approx(
        [1.5] * fastr_gaps["other_value"].drop_nulls().len()
    )
    assert result.coverage["cfbfastr_join_rate"].max() == 0.0


def test_ranked_gaps_order_by_abs_delta_times_n():
    gaps = pl.DataFrame(
        {
            "comparison": ["c"] * 3,
            "population": ["p"] * 3,
            "era": ["e"] * 3,
            "delta": [0.5, -2.0, 1.0],
            "n": [1000, 100, 300],
        }
    )
    ranked = gap.rank_gaps(gaps, min_n=200)
    assert ranked["delta"].to_list() == [0.5, 1.0, -2.0]
    assert ranked["low_n"].to_list() == [False, False, True]


def test_heatmap_renders_png_bytes():
    gaps = pl.DataFrame(
        {
            "down": [1, 1],
            "distance_band": ["7-10", "1"],
            "yard_band": ["21-30", "1-3"],
            "half": [1, 2],
            "last_two_min": [False, True],
            "delta": [0.4, -1.2],
            "low_n": [False, True],
        }
    )
    png = gap.heatmap_png(gaps, "test")
    assert png[:8] == b"\x89PNG\r\n\x1a\n"


# --- filters and PPA versions -------------------------------------------------


def test_include_nonreconciling_keeps_a_game_the_default_drops():
    states = gap.cfb_states(
        synthetic_plays(games=2).with_columns(game_reconciles=pl.lit(None))
    ).filter(pl.col("id") == 201601000)

    default, included = (
        states.select(gap.drop_reason(False, flag)).item() for flag in (False, True)
    )

    assert default == "game_not_reconciled"
    assert included == gap.KEPT


def test_ppa_version_counts_compare_versions_on_identical_plays():
    kept = pl.DataFrame(
        {
            "ppa_api": [1.0, 2.0, None, 4.0],
            "ppa_r2_capture": [None, 3.0, 5.0, 6.0],
            "empirical_epa": [0.5, 0.1, 0.2, None],
        }
    )

    counts = gap.ppa_version_counts(kept)

    assert counts["mean_ppa_api"] == pytest.approx(7 / 3)
    assert counts["mean_ppa_r2_capture"] == pytest.approx(14 / 3)
    assert counts["n_both_versions"] == 1
    assert counts["mean_ppa_api_both"] == pytest.approx(2.0)
    assert counts["mean_ppa_r2_capture_both"] == pytest.approx(3.0)
    assert counts["mean_empirical_epa_both"] == pytest.approx(0.1)


def test_ppa_version_counts_are_null_not_zero_without_a_capture():
    kept = pl.DataFrame(
        {"ppa_api": [1.0], "ppa_r2_capture": [None], "empirical_epa": [0.5]},
        schema_overrides={"ppa_r2_capture": pl.Float64},
    )

    counts = gap.ppa_version_counts(kept)

    assert counts["mean_ppa_r2_capture"] is None
    assert counts["n_both_versions"] == 0
    assert counts["mean_ppa_api_both"] is None


# --- team strength -------------------------------------------------------------


def test_closing_spread_is_the_provider_median_ignoring_nulls():
    lines = pl.DataFrame(
        {
            "game_id": [1, 1, 1, 1, 2, 2, 3],
            "provider": ["a", "b", "c", "d", "a", "b", "a"],
            "spread": [-3.0, -4.0, -7.0, None, None, None, 10.0],
        }
    )

    out = gap.closing_spread(lines)

    assert dict(out.iter_rows()) == {1: -4.0, 3: 10.0}


def test_within_spread_drops_wide_and_spreadless_games():
    plays = pl.DataFrame({"game_id": [1, 1, 2, 3, 4]})
    spread = pl.DataFrame({"game_id": [1, 2, 3], "closing_spread": [-7.0, 7.5, 3.0]})

    out = gap.within_spread(plays, spread, 7)

    assert out["game_id"].to_list() == [1, 1, 3]


def test_first_and_ten_gap_is_cfb_mean_minus_reweighted_nfl():
    cfb = bucketed(
        [
            {**_state(10), "game_id": g, "next_score_points": p}
            for g, p in ((1, 7), (2, 0))
        ]
    )
    nfl = bucketed([_state(10, 2.0), _state(10, 4.0), _state(7, 9.0)])

    out = gap.first_and_ten_gap(cfb, nfl, n_boot=50, seed=0).row(0, named=True)

    assert (out["half"], out["yard_band"]) == (1, "71-80")
    assert (out["n_cfb"], out["n_nfl"]) == (2, 2)
    assert out["nfl_rw_ep"] == pytest.approx(3.0)
    assert out["delta"] == pytest.approx(0.5)
    assert out["delta_lo"] <= out["delta"] <= out["delta_hi"]


def _first_and_ten(plays, **kwargs):
    gaps = gap.first_and_ten_gaps(
        gap.cfb_states(plays),
        gap.nfl_states(nfl_raw_from(plays)),
        n_boot=20,
        **kwargs,
    )
    return gaps.filter(pl.col("era") == gap.POOLED)


def test_cfb_spread_limit_keeps_only_close_games_with_a_spread():
    plays = synthetic_plays()  # FBS-FBS games: 4 per season, 8 in all
    spread = pl.DataFrame(
        {"game_id": [201601, 201602, 202201], "closing_spread": [-3.0, 14.0, 7.0]}
    )

    every = _first_and_ten(plays)
    close = _first_and_ten(plays, closing_spread=spread, max_abs_spread=7)

    assert close["n_cfb"].sum() * 4 == every["n_cfb"].sum()
    assert close["n_nfl"].to_list() == every["n_nfl"].to_list()


def test_cfb_spread_limit_without_spreads_is_an_error():
    with pytest.raises(ValueError, match="closing_spread"):
        _first_and_ten(synthetic_plays(), max_abs_spread=7)


def test_nfl_spread_limit_keeps_only_close_nfl_games():
    plays = synthetic_plays()
    nfl = gap.nfl_states(nfl_raw_from(plays))
    close_nfl = nfl.filter(
        (pl.col("down") == 1)
        & (pl.col("distance") == 10)
        & (pl.col("spread_line").abs() <= 4)
    )

    every = _first_and_ten(plays)
    close = _first_and_ten(plays, nfl_max_abs_spread=4)

    assert close["n_nfl"].sum() == close_nfl.height
    assert close["n_nfl"].sum() < every["n_nfl"].sum()
    assert close["n_cfb"].to_list() == every["n_cfb"].to_list()


def test_spread_coverage_counts_games_and_plays_with_a_spread():
    kept = pl.DataFrame(
        {"game_id": [1, 1, 1, 2, 3], "era": ["2015-2019"] * 3 + ["2021-2025"] * 2}
    )
    spread = pl.DataFrame({"game_id": [1, 3], "closing_spread": [1.0, 2.0]})

    out = gap.spread_coverage(kept, spread)

    pooled = out.filter(pl.col("era") == gap.POOLED).row(0, named=True)
    assert (pooled["games"], pooled["games_with_spread"]) == (3, 2)
    assert (pooled["plays"], pooled["plays_with_spread"]) == (5, 4)
    assert pooled["play_share"] == pytest.approx(0.8)
    early = out.filter(pl.col("era") == "2015-2019").row(0, named=True)
    assert early["game_share"] == pytest.approx(1.0)


# --- reconciliation profile ----------------------------------------------------


def _profile_fixture():
    games = pl.DataFrame(
        {
            "id": [1, 2, 3, 4, 5],
            "season": [2023] * 5,
            "season_type": ["regular", "regular", "regular", "postseason", "regular"],
            "home_conference": ["SEC", "Mid-American", "FBS Independents", "SEC", "X"],
            "away_conference": ["Big Ten", "Big Sky", "ACC", "SEC", "Y"],
            "home_classification": ["fbs", "fbs", "fbs", "fbs", "fcs"],
            "away_classification": ["fbs", "fcs", "fbs", "fbs", "fcs"],
            "home_points": [30, 40, 21, 10, 3],
            "away_points": [20, 10, 14, 7, 0],
        }
    )
    reconciled = pl.DataFrame(
        {
            "game_id": [1, 2, 3, 4, 5],
            "game_class": [FBS, "FBS-FCS", FBS, FBS, "FCS-FCS"],
            "game_reconciles": [True, False, None, False, False],
        }
    )
    spread = pl.DataFrame({"game_id": [1, 3], "closing_spread": [-3.0, 10.0]})
    return gap.reconcile_profile(games, reconciled, spread)


def _by(table: pl.DataFrame, column: str) -> dict:
    return {
        (row[column], row["reconciles"]): row for row in table.iter_rows(named=True)
    }


def test_reconcile_profile_compares_excluded_and_kept_regular_season_games():
    season = _by(_profile_fixture()["season"], "season")

    excluded, kept = season[(2023, False)], season[(2023, True)]
    assert (excluded["games"], kept["games"]) == (2, 1)
    assert excluded["group_share"] == pytest.approx(2 / 3)
    assert excluded["mean_total_points"] == pytest.approx((50 + 35) / 2)
    assert excluded["spread_share"] == pytest.approx(0.5)
    assert excluded["mean_abs_spread"] == pytest.approx(10.0)
    assert kept["mean_abs_spread"] == pytest.approx(3.0)


def test_reconcile_profile_groups_p5_g5_fcs_and_conferences():
    profile = _profile_fixture()

    pairs = _by(profile["conference_pair"], "conference_pair")
    conferences = _by(profile["conference"], "conference")
    classes = _by(profile["game_class"], "game_class")

    assert set(pairs) == {("P5-P5", True), ("FCS-G5", False), ("G5-P5", False)}
    assert set(conferences) == {
        ("SEC", True),
        ("Big Ten", True),
        ("Mid-American", False),
        ("FCS", False),
        ("FBS Independents", False),
        ("ACC", False),
    }
    assert classes[(FBS, False)]["group_share"] == pytest.approx(0.5)
    assert classes[("FBS-FCS", False)]["games"] == 1
