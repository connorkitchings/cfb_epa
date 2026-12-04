import numpy as np
import polars as pl
import pytest

from cfb_epa import downstream
from cfb_epa.downstream import SOURCES

TEAMS = ("A", "B", "C", "D", "E", "F")


def schedule(n_teams: int, weeks: int) -> list[tuple[int, int, int]]:
    """(week, home, away) round-robin by the circle method, repeated as needed."""
    order = list(range(n_teams))
    out = []
    for week in range(1, weeks + 1):
        for i in range(n_teams // 2):
            home, away = order[i], order[-1 - i]
            out.append((week, *((home, away) if week % 2 else (away, home))))
        order = [order[0], order[-1], *order[1:-1]]
    return out


def synthetic(seasons=(2015, 2016), weeks=8, seed=0):
    """(plays, cfbfastR EPA, canonical games) with team strengths driving plays
    and margins; every game is FBS-FBS and the first game of each week neutral."""
    rng = np.random.default_rng(seed)
    plays, fastr, games = [], [], []
    for season in seasons:
        strength = dict(zip(TEAMS, rng.normal(0, 1, len(TEAMS)), strict=True))
        for g, (week, h, a) in enumerate(schedule(len(TEAMS), weeks)):
            home, away = TEAMS[h], TEAMS[a]
            game_id = season * 1000 + g
            margin = 10 * (strength[home] - strength[away]) + rng.normal(3, 8)
            games.append(
                {
                    "id": game_id,
                    "season": season,
                    "week": week,
                    "season_type": "regular",
                    "neutral_site": g % 3 == 0,
                    "home_team": home,
                    "away_team": away,
                    "home_points": 30 + round(margin),
                    "away_points": 30,
                    "home_classification": "fbs",
                    "away_classification": "fbs",
                }
            )
            for i in range(20):
                offense, defense = (home, away) if i % 2 else (away, home)
                edge = strength[offense] - strength[defense]
                yards = round(5 + 3 * edge + rng.normal(0, 4))
                play_id = game_id * 100 + i
                plays.append(
                    {
                        "game_id": game_id,
                        "id": play_id,
                        "season": season,
                        "week": week,
                        "is_regular_season": True,
                        "game_class": "FBS-FBS",
                        "offense": offense,
                        "defense": defense,
                        "home": home,
                        "away": away,
                        "down": 1 + i % 4,
                        "distance": 10,
                        "yards_gained": yards,
                        "play_type": "Rush" if i % 3 else "Pass Reception",
                        "flag_garbage_time": False,
                        "ppa_api": 0.1 * yards - 0.4 + rng.normal(0, 0.3),
                    }
                )
                fastr.append(
                    {
                        "game_id": game_id,
                        "id": play_id,
                        "EPA": 0.12 * yards - 0.5 + rng.normal(0, 0.3),
                    }
                )
    return pl.DataFrame(plays), pl.DataFrame(fastr), pl.DataFrame(games)


def predictions_for(plays, fastr, games, lam=downstream.RIDGE_LAMBDA):
    population, _ = downstream.build_population(plays, fastr)
    return downstream.predict_margins(
        downstream.rating_rows(population, games, lam)
    ).sort("season", "week", "game_id", "source")


def week_rows(predictions, season, week) -> pl.DataFrame:
    return predictions.filter((pl.col("season") == season) & (pl.col("week") == week))


# --- success rate ----------------------------------------------------------------


@pytest.mark.parametrize(
    ("down", "distance", "gained", "expected"),
    [
        (1, 10, 5, 1.0),
        (1, 10, 4, 0.0),
        (2, 10, 7, 1.0),
        (2, 10, 6, 0.0),
        (3, 10, 10, 1.0),
        (3, 10, 9, 0.0),
        (4, 2, 2, 1.0),
        (4, 2, 1, 0.0),
        (None, 10, 20, 0.0),
    ],
)
def test_success_at_down_thresholds_matches_definition(
    down, distance, gained, expected
):
    df = pl.DataFrame(
        {"down": [down], "distance": [distance], "yards_gained": [gained]},
        schema={"down": pl.Int64, "distance": pl.Int64, "yards_gained": pl.Int64},
    )

    result = df.select(
        downstream.success(pl.col("down"), pl.col("distance"), pl.col("yards_gained"))
    ).item()

    assert result == expected


# --- play population -------------------------------------------------------------


def test_population_keeps_only_plays_every_source_sees_and_reports_drops():
    plays, fastr, _ = synthetic(seasons=(2016,), weeks=2)
    plays = plays.with_columns(
        ppa_api=pl.when(pl.col("id") % 10 == 1).then(None).otherwise("ppa_api"),
        play_type=pl.when(pl.col("id") % 10 == 2)
        .then(pl.lit("Punt"))
        .otherwise("play_type"),
    )
    fastr = fastr.filter(pl.col("id") % 10 != 3)

    population, drops = downstream.build_population(plays, fastr)

    assert population.select(SOURCES).null_count().sum_horizontal().item() == 0
    row = drops.row(0, named=True)
    assert row["eligible"] == plays.height * 9 // 10
    assert row["kept"] == population.height == plays.height * 7 // 10
    assert row["dropped_share"] == pytest.approx(2 / 9)


def test_rush_pass_types_exclude_punts_field_goals_and_penalties():
    assert "Rush" in downstream.RUSH_PASS_PLAY_TYPES
    assert "Sack" in downstream.RUSH_PASS_PLAY_TYPES
    assert not {"Punt", "Field Goal Good", "Penalty"} & downstream.RUSH_PASS_PLAY_TYPES


# --- point-in-time walk-forward -------------------------------------------------


def test_week_w_plays_and_outcomes_never_change_week_w_predictions():
    plays, fastr, games = synthetic()
    baseline = predictions_for(plays, fastr, games)
    in_week = (pl.col("season") == 2016) & (pl.col("week") == 6)
    week_ids = plays.filter(in_week)["id"].implode()
    altered_plays = plays.with_columns(
        yards_gained=pl.when(in_week).then(99).otherwise("yards_gained"),
        ppa_api=pl.when(in_week).then(9.0).otherwise("ppa_api"),
    )
    altered_fastr = fastr.with_columns(
        EPA=pl.when(pl.col("id").is_in(week_ids)).then(-9.0).otherwise("EPA")
    )
    altered_games = games.with_columns(
        home_points=pl.when(in_week).then(0).otherwise("home_points"),
        away_points=pl.when(in_week).then(70).otherwise("away_points"),
    )

    altered = predictions_for(altered_plays, altered_fastr, altered_games)

    before, after = week_rows(baseline, 2016, 6), week_rows(altered, 2016, 6)
    np.testing.assert_allclose(after["pred"], before["pred"])
    # The same alteration does reach the following week, so the check has teeth.
    later_before, later_after = (
        week_rows(baseline, 2016, 7),
        week_rows(altered, 2016, 7),
    )
    assert not np.allclose(later_before["pred"], later_after["pred"])


def test_positive_affine_rescaling_of_a_metric_leaves_predictions_unchanged():
    plays, fastr, games = synthetic()
    rescaled = plays.with_columns(ppa_api=pl.col("ppa_api") * 7.5 + 3.0)

    before = predictions_for(plays, fastr, games)
    after = predictions_for(rescaled, fastr, games)

    np.testing.assert_allclose(after["pred"], before["pred"], rtol=1e-8, atol=1e-8)


def test_burn_in_season_games_are_never_scored():
    plays, fastr, games = synthetic()

    predictions = predictions_for(plays, fastr, games)

    assert not predictions.filter(pl.col("season") == 2015)["scored"].any()
    assert predictions.filter(pl.col("season") == 2015)["pred"].is_not_null().any()
    assert predictions.filter(pl.col("season") == 2016)["scored"].all()


def test_first_prediction_week_without_history_has_no_prediction():
    plays, fastr, games = synthetic()

    predictions = predictions_for(plays, fastr, games)

    assert predictions["week"].min() == downstream.FIRST_PREDICTION_WEEK
    assert week_rows(predictions, 2015, 5)["pred"].is_null().all()


def test_fit_ratings_recovers_team_order():
    rows = []
    strength = {"A": 2.0, "B": 0.0, "C": -2.0}
    for offense in strength:
        for defense in strength:
            if offense != defense:
                rows.append(
                    {
                        "offense": offense,
                        "defense": defense,
                        "home_off": 0.0,
                        **dict.fromkeys(SOURCES, strength[offense] - strength[defense]),
                    }
                )

    ratings = downstream.fit_ratings(pl.DataFrame(rows), lam=0.1)

    cfbd = ratings.filter(pl.col("source") == "cfbd").sort("net", descending=True)
    assert cfbd["team"].to_list() == ["A", "B", "C"]


# --- scoring ---------------------------------------------------------------------


def scored_predictions(seed=0) -> pl.DataFrame:
    rng = np.random.default_rng(seed)
    rows = []
    for season in (2016, 2022):
        for week in range(5, 10):
            for game in range(6):
                actual = float(rng.normal(0, 14))
                for k, source in enumerate(SOURCES):
                    rows.append(
                        {
                            "season": season,
                            "week": week,
                            "game_id": season * 1000 + week * 10 + game,
                            "source": source,
                            "pred": actual + float(rng.normal(0, 10 + k)),
                            "actual": actual,
                            "scored": True,
                        }
                    )
    return pl.DataFrame(rows)


def test_mae_table_reports_pooled_and_each_era():
    mae = downstream.mae_table(scored_predictions())

    assert set(mae["era"]) == {"pooled", "2016-2019", "2021-2025"}
    assert mae.filter(pl.col("era") == "pooled")["n_games"].to_list() == [60] * 4


def test_paired_bootstrap_is_deterministic_for_a_seed_and_varies_across_seeds():
    predictions = scored_predictions()

    first = downstream.paired_bootstrap(predictions, n_boot=200, seed=3)
    again = downstream.paired_bootstrap(predictions, n_boot=200, seed=3)
    other = downstream.paired_bootstrap(predictions, n_boot=200, seed=4)

    assert first.equals(again)
    assert not first["ci_lo"].equals(other["ci_lo"])
    assert first["delta_mae"].equals(other["delta_mae"])
    assert first.filter(pl.col("source") == pl.col("baseline")).is_empty()
    # 4 sources x 3 baselines minus 3 self-pairs, for pooled and both eras.
    assert first.height == 9 * 3


def paired_row(baseline: str, delta: float, lo: float, hi: float) -> dict:
    return {
        "era": "pooled",
        "source": "cfbfastr",
        "baseline": baseline,
        "delta_mae": delta,
        "ci_lo": lo,
        "ci_hi": hi,
    }


def test_stop_rule_passes_when_both_baseline_cis_are_below_zero():
    paired = pl.DataFrame(
        [
            paired_row("success_rate", -0.21, -0.30, -0.12),
            paired_row("ypp", -0.4, -0.6, -0.2),
        ]
    )

    verdict, line = downstream.stop_rule_verdict(paired)

    assert verdict == "PASS"
    assert line.startswith("VERDICT: PASS")
    assert "success_rate (ΔMAE -0.210 [-0.300, -0.120])" in line


def test_stop_rule_stops_when_one_ci_straddles_zero():
    paired = pl.DataFrame(
        [
            paired_row("success_rate", -0.21, -0.30, -0.12),
            paired_row("ypp", -0.1, -0.3, 0.1),
        ]
    )

    verdict, line = downstream.stop_rule_verdict(paired)

    assert verdict == "STOP"
    assert "does not beat ypp (ΔMAE -0.100 [-0.300, +0.100])" in line
    assert "beats success_rate" in line


def test_stop_rule_stops_when_cfbfastr_is_worse():
    paired = pl.DataFrame(
        [
            paired_row("success_rate", 0.5, 0.2, 0.8),
            paired_row("ypp", 0.4, 0.1, 0.7),
        ]
    )

    verdict, line = downstream.stop_rule_verdict(paired)

    assert verdict == "STOP"
    assert "success_rate" in line and "ypp" in line


# --- totals ----------------------------------------------------------------------


def totals_for(plays, fastr, games):
    population, _ = downstream.build_population(plays, fastr)
    return downstream.predict_totals(downstream.rating_rows(population, games))


def test_week_w_plays_and_scores_never_change_week_w_total_predictions():
    plays, fastr, games = synthetic()
    baseline = totals_for(plays, fastr, games)
    in_week = (pl.col("season") == 2016) & (pl.col("week") == 6)
    week_ids = plays.filter(in_week)["id"].implode()
    altered_plays = plays.with_columns(
        yards_gained=pl.when(in_week).then(99).otherwise("yards_gained"),
        ppa_api=pl.when(in_week).then(9.0).otherwise("ppa_api"),
    )
    altered_fastr = fastr.with_columns(
        EPA=pl.when(pl.col("id").is_in(week_ids)).then(-9.0).otherwise("EPA")
    )
    altered_games = games.with_columns(
        home_points=pl.when(in_week).then(70).otherwise("home_points"),
        away_points=pl.when(in_week).then(70).otherwise("away_points"),
    )

    altered = totals_for(altered_plays, altered_fastr, altered_games)

    before, after = week_rows(baseline, 2016, 6), week_rows(altered, 2016, 6)
    np.testing.assert_allclose(after["pred"], before["pred"])
    # The same alteration does reach the following week, so the check has teeth.
    assert not np.allclose(
        week_rows(baseline, 2016, 7)["pred"], week_rows(altered, 2016, 7)["pred"]
    )


def test_positive_affine_rescaling_of_a_metric_leaves_total_predictions_unchanged():
    plays, fastr, games = synthetic()
    rescaled = plays.with_columns(ppa_api=pl.col("ppa_api") * 7.5 + 3.0)

    before = totals_for(plays, fastr, games).filter(pl.col("source") == "cfbd")
    after = totals_for(rescaled, fastr, games).filter(pl.col("source") == "cfbd")

    np.testing.assert_allclose(after["pred"], before["pred"], rtol=1e-8, atol=1e-8)


def test_burn_in_season_totals_are_never_scored():
    plays, fastr, games = synthetic()

    totals = totals_for(plays, fastr, games)

    assert not totals.filter(pl.col("season") == 2015)["scored"].any()
    assert totals.filter(pl.col("season") == 2015)["pred"].is_not_null().any()
    assert totals.filter(pl.col("season") == 2016)["scored"].all()


def test_total_index_is_higher_for_strong_offenses_against_weak_defenses():
    # A-C move the ball easily and concede easily; D-F do neither.
    quality = {"A": 1.0, "B": 1.0, "C": 1.0, "D": -1.0, "E": -1.0, "F": -1.0}
    matchups = [(w, TEAMS[h], TEAMS[a]) for w, h, a in schedule(len(TEAMS), 4)]
    matchups += [(5, "A", "B"), (5, "D", "E")]
    high_scoring, low_scoring = len(matchups) - 2, len(matchups) - 1
    rng = np.random.default_rng(0)
    games, plays = [], []
    for game_id, (week, home, away) in enumerate(matchups):
        games.append(
            {
                "id": game_id,
                "season": 2016,
                "week": week,
                "season_type": "regular",
                "neutral_site": False,
                "home_team": home,
                "away_team": away,
                "home_points": 30,
                "away_points": 20,
                "home_classification": "fbs",
                "away_classification": "fbs",
            }
        )
        for i in range(10 if week < 5 else 0):
            offense, defense = (home, away) if i % 2 else (away, home)
            value = quality[offense] + quality[defense] + rng.normal(0, 0.1)
            plays.append(
                {
                    "season": 2016,
                    "week": week,
                    "game_id": game_id,
                    "offense": offense,
                    "defense": defense,
                    "home": home,
                    **dict.fromkeys(SOURCES, value),
                }
            )

    rows = downstream.rating_rows(pl.DataFrame(plays), pl.DataFrame(games))

    for source in SOURCES:
        week5 = rows.filter((pl.col("week") == 5) & (pl.col("source") == source))
        t = dict(week5.select("game_id", "t").rows())
        assert t[high_scoring] > 0 > t[low_scoring]


def calibration_rows(preds, actuals) -> pl.DataFrame:
    return pl.DataFrame(
        {
            "season": [2016 if i % 2 else 2022 for i in range(len(preds))],
            "source": "cfbd",
            "pred": preds,
            "actual": actuals,
            "scored": True,
        }
    )


def test_totals_calibration_reports_slope_and_sds():
    pred = np.random.default_rng(0).normal(55, 6, 40)

    calibration = downstream.totals_calibration(calibration_rows(pred, 2 * pred + 1))

    pooled = calibration.filter(pl.col("era") == "pooled").row(0, named=True)
    assert set(calibration["era"]) == {"pooled", "2016-2019", "2021-2025"}
    assert pooled["n_games"] == 40
    assert pooled["slope"] == pytest.approx(2.0)
    assert pooled["sd_actual"] == pytest.approx(2 * pooled["sd_pred"])


def test_totals_calibration_slope_is_null_for_a_constant_prediction():
    calibration = downstream.totals_calibration(
        calibration_rows([50.0] * 4, [40.0, 50.0, 60.0, 70.0])
    )

    assert calibration["slope"].is_null().all()


def test_mean_total_is_the_walk_forward_mean_of_earlier_game_totals():
    totals = pl.DataFrame(
        {
            "season": [2016] * 6,
            "week": [5, 5, 5, 5, 6, 6],
            "game_id": [1, 1, 2, 2, 3, 3],
            "source": ["cfbd", "ypp"] * 3,
            "pred": [1.0] * 6,
            "actual": [40.0, 40.0, 60.0, 60.0, 99.0, 99.0],
            "scored": [False, False, False, False, True, True],
        }
    )

    context = downstream.mean_total_context(totals)

    assert context.select("game_id", "source", "pred", "actual").rows() == [
        (3, "mean_total", 50.0, 99.0)
    ]


def test_verdict_line_names_totals_and_leaves_margins_line_unlabelled():
    paired = pl.DataFrame(
        [
            paired_row("success_rate", 0.5, 0.2, 0.8),
            paired_row("ypp", 0.4, 0.1, 0.7),
        ]
    )

    _, margins = downstream.stop_rule_verdict(paired)
    _, totals = downstream.stop_rule_verdict(paired, "totals")

    assert margins.startswith("VERDICT: STOP")
    assert totals == margins.replace("VERDICT:", "VERDICT (totals):", 1)
