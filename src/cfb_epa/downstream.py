"""Phase 0 downstream test: do EP-based team ratings predict game margins better
than success rate or yards per play?

Pre-registered method (documented once, here):

- **Play population.** Regular-season plays in FBS-FBS and FBS-FCS games (all
  games, reconciled or not), garbage time excluded (``flag_garbage_time`` must be
  false), rush/pass plays only (``RUSH_PASS_PLAY_TYPES``: the gap test's
  scrimmage types minus punts, field goals and penalties). Only plays where both
  CFBD ``ppa_api`` and cfbfastR ``EPA`` (joined on ``game_id``, ``id``) are
  non-null are kept, so every source rates teams from identical plays; the
  share dropped by that restriction is reported per season.
- **Per-play metrics** (``SOURCES``): ``cfbd`` = ``ppa_api``, ``cfbfastr`` =
  ``EPA``, ``success_rate`` (see ``success``), ``ypp`` = ``yards_gained``.
- **Ratings, point-in-time.** For each season and prediction week W from
  ``FIRST_PREDICTION_WEEK`` through the season's last regular-season week, the
  training plays are that season's plays with week < W. Each metric is z-scored
  with the training plays' mean and sd; a team-game observation is the mean
  z-score of a team's offensive plays in one game. Per source a ridge model
  obs = intercept + off[offense] + def[defense] + hfa x home_offense (0 at
  neutral sites) is fit with penalty lambda x sum(off^2 + def^2) (intercept and
  hfa unpenalised). Net rating = off - def.
- **Margins.** For each regular-season FBS-FBS or FBS-FCS game in week W whose
  teams both have ratings, x = net_home - net_away and the predicted home margin
  is a x x + b x home_ind (home_ind = 0 at neutral sites). (a, b) per source are
  an OLS fit without intercept on every row with a known margin from strictly
  earlier (season, week) prediction weeks, across seasons; a week with no
  earlier rows gets no prediction.
- **Scoring.** Regular-season FBS-FBS games outside the ``BURN_IN_SEASON``
  (which only feeds the (a, b) fits) that every source predicts and that have a
  final score. MAE per source; paired ΔMAE = MAE(source) - MAE(baseline) with a
  95% percentile CI from a bootstrap over (season, week) blocks.
- **Stop rule.** cfbfastR beats a baseline only if the pooled ΔMAE CI is
  entirely below 0; PASS only if it beats both ``success_rate`` and ``ypp``.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import polars as pl

from cfb_epa import gap
from cfb_epa.plays import FBS_FBS, game_class

SOURCES = ("cfbd", "cfbfastr", "success_rate", "ypp")
BASELINES = ("success_rate", "ypp", "cfbd")
STOP_RULE_BASELINES = ("success_rate", "ypp")
RIDGE_LAMBDA = 2.0
FIRST_PREDICTION_WEEK = 5
BURN_IN_SEASON = 2015
SCORED_ERAS: dict[str, tuple[int, ...]] = {
    "2016-2019": (2016, 2017, 2018, 2019),
    "2021-2025": (2021, 2022, 2023, 2024, 2025),
}
NON_RUSH_PASS_PLAY_TYPES = frozenset(
    {
        "Penalty",
        "Punt",
        "Punt Return",
        "Punt Return Touchdown",
        "Blocked Punt",
        "Blocked Punt Touchdown",
        "Field Goal Good",
        "Field Goal Missed",
        "Blocked Field Goal",
        "Blocked Field Goal Touchdown",
        "Missed Field Goal Return",
        "Missed Field Goal Return Touchdown",
    }
)
RUSH_PASS_PLAY_TYPES = gap.SCRIMMAGE_PLAY_TYPES - NON_RUSH_PASS_PLAY_TYPES
"""Scrimmage rush/pass plays, including sacks, turnovers and safeties on them."""

_BLOCK = ("season", "week")


@dataclass(frozen=True)
class DownstreamResult:
    predictions: pl.DataFrame
    mae: pl.DataFrame
    paired: pl.DataFrame
    drops: pl.DataFrame
    verdict: str
    verdict_line: str


# --- play population and metrics ---------------------------------------------


def success(down: pl.Expr, distance: pl.Expr, yards_gained: pl.Expr) -> pl.Expr:
    """1.0 if the play gains 50% (1st down), 70% (2nd) or 100% (3rd/4th) of the
    distance, else 0.0 (also for a null down, distance or gain)."""
    needed = (
        pl.when(down == 1)
        .then(0.5 * distance)
        .when(down == 2)
        .then(0.7 * distance)
        .when(down.is_in([3, 4]))
        .then(distance)
    )
    return (yards_gained >= needed).fill_null(False).cast(pl.Float64)


def build_population(
    plays: pl.DataFrame, fastr: pl.DataFrame
) -> tuple[pl.DataFrame, pl.DataFrame]:
    """(plays with one column per source, per-season drop counts)."""
    eligible = plays.filter(
        pl.col("is_regular_season")
        & pl.col("game_class").is_in(gap.POPULATIONS)
        & (pl.col("flag_garbage_time") == False)  # noqa: E712 (null is not false)
        & pl.col("play_type").is_in(list(RUSH_PASS_PLAY_TYPES))
    ).join(
        fastr.select(
            pl.col("game_id", "id").cast(pl.Int64), pl.col("EPA").cast(pl.Float64)
        ),
        on=["game_id", "id"],
        how="left",
        validate="m:1",
    )
    has_both = pl.col("ppa_api").is_not_null() & pl.col("EPA").is_not_null()
    drops = (
        eligible.group_by("season")
        .agg(
            eligible=pl.len(),
            no_ppa_api=pl.col("ppa_api").is_null().sum(),
            no_cfbfastr_epa=pl.col("EPA").is_null().sum(),
            kept=has_both.sum(),
        )
        .with_columns(dropped_share=1 - pl.col("kept") / pl.col("eligible"))
        .sort("season")
    )
    population = eligible.filter(has_both).select(
        "season",
        "week",
        "game_id",
        "offense",
        "defense",
        "home",
        cfbd=pl.col("ppa_api"),
        cfbfastr=pl.col("EPA"),
        success_rate=success(
            pl.col("down"), pl.col("distance"), pl.col("yards_gained")
        ),
        ypp=pl.col("yards_gained").cast(pl.Float64),
    )
    return population, drops


# --- ratings -----------------------------------------------------------------


def standardise(plays: pl.DataFrame, sources=SOURCES) -> pl.DataFrame:
    """Z-score each source column with the mean and sd of ``plays`` itself."""
    return plays.with_columns(
        (pl.col(s) - pl.col(s).mean()) / pl.col(s).std() for s in sources
    )


def team_games(z_plays: pl.DataFrame, sources=SOURCES) -> pl.DataFrame:
    """One row per (game, offense): mean z-score per source and ``home_off``."""
    home_off = (pl.col("offense") == pl.col("home")) & ~pl.col("neutral_site")
    return (
        z_plays.group_by("game_id", "offense", "defense")
        .agg(
            home_off.first().cast(pl.Float64).alias("home_off"),
            *(pl.col(s).mean() for s in sources),
        )
        .sort("game_id", "offense")
    )


def fit_ratings(
    games: pl.DataFrame, lam: float = RIDGE_LAMBDA, sources=SOURCES
) -> pl.DataFrame:
    """Ridge off/def ratings per source: columns team, source, off, def, net.

    Solved as least squares on the design stacked over sqrt(penalty) rows, so an
    unidentified unpenalised term (e.g. no home offenses) cannot fail the solve.
    """
    teams = sorted(set(games["offense"]) | set(games["defense"]))
    index = {team: i for i, team in enumerate(teams)}
    n, k = games.height, len(teams)
    design = np.zeros((n, 2 + 2 * k))
    design[:, 0] = 1.0
    design[:, 1] = games["home_off"].to_numpy()
    rows = np.arange(n)
    design[rows, [2 + index[t] for t in games["offense"]]] = 1.0
    design[rows, [2 + k + index[t] for t in games["defense"]]] = 1.0
    penalty = np.sqrt(lam) * np.eye(2 + 2 * k)[2:]
    target = games.select(sources).to_numpy()
    beta, *_ = np.linalg.lstsq(
        np.vstack([design, penalty]),
        np.vstack([target, np.zeros((2 * k, len(sources)))]),
        rcond=None,
    )
    off, dfn = beta[2 : 2 + k], beta[2 + k :]
    return pl.concat(
        pl.DataFrame(
            {
                "team": teams,
                "source": [source] * k,
                "off": off[:, j],
                "def": dfn[:, j],
                "net": off[:, j] - dfn[:, j],
            }
        )
        for j, source in enumerate(sources)
    )


# --- walk-forward margins ----------------------------------------------------


def _prediction_games(games: pl.DataFrame) -> pl.DataFrame:
    return games.filter(pl.col("season_type") == "regular").select(
        "season",
        "week",
        pl.col("id").alias("game_id"),
        "home_team",
        "away_team",
        pl.col("neutral_site").fill_null(False),
        game_class=game_class(
            pl.col("home_classification"), pl.col("away_classification")
        ),
        actual=(pl.col("home_points") - pl.col("away_points")).cast(pl.Float64),
    )


def rating_rows(
    population: pl.DataFrame, games: pl.DataFrame, lam: float = RIDGE_LAMBDA
) -> pl.DataFrame:
    """Per prediction week, x = net_home - net_away for each game whose teams
    both have ratings from that season's earlier weeks (one row per source)."""
    schedule = _prediction_games(games).filter(
        pl.col("game_class").is_in(gap.POPULATIONS)
    )
    plays = population.join(
        schedule.select("game_id", "neutral_site"), on="game_id", how="left"
    ).with_columns(pl.col("neutral_site").fill_null(False))
    out = []
    for season in sorted(population["season"].unique()):
        season_games = schedule.filter(pl.col("season") == season)
        last_week = season_games["week"].max() or 0
        for week in range(FIRST_PREDICTION_WEEK, last_week + 1):
            train = plays.filter((pl.col("season") == season) & (pl.col("week") < week))
            if train.is_empty():
                continue
            net = fit_ratings(team_games(standardise(train)), lam).select(
                "team", "source", "net"
            )
            out.append(
                season_games.filter(pl.col("week") == week)
                .join(net, left_on="home_team", right_on="team")
                .join(net, left_on=["away_team", "source"], right_on=["team", "source"])
                .select(
                    "season",
                    "week",
                    "game_id",
                    "game_class",
                    "source",
                    x=pl.col("net") - pl.col("net_right"),
                    home_ind=(~pl.col("neutral_site")).cast(pl.Float64),
                    actual="actual",
                )
            )
    return pl.concat(out) if out else pl.DataFrame()


def fit_scale(rows: pl.DataFrame) -> tuple[float, float]:
    """(a, b) of actual ~ a x x + b x home_ind by OLS without intercept."""
    usable = rows.filter(pl.col("actual").is_not_null())
    (a, b), *_ = np.linalg.lstsq(
        usable.select("x", "home_ind").to_numpy(),
        usable["actual"].to_numpy(),
        rcond=None,
    )
    return float(a), float(b)


def predict_margins(rows: pl.DataFrame) -> pl.DataFrame:
    """Add ``pred`` (from (a, b) fit on strictly earlier weeks) and ``scored``."""
    known = rows.filter(pl.col("actual").is_not_null())
    out = []
    for (season, week, source), current in rows.group_by(
        *_BLOCK, "source", maintain_order=True
    ):
        history = known.filter(
            (pl.col("source") == source)
            & (
                (pl.col("season") < season)
                | ((pl.col("season") == season) & (pl.col("week") < week))
            )
        )
        pred = pl.lit(None, pl.Float64)
        if not history.is_empty():
            a, b = fit_scale(history)
            pred = a * pl.col("x") + b * pl.col("home_ind")
        out.append(current.with_columns(pred=pred))
    every_source = (pl.col("pred").is_not_null().sum() == len(SOURCES)).over("game_id")
    return (
        pl.concat(out)
        .with_columns(
            scored=every_source
            & (pl.col("game_class") == FBS_FBS)
            & (pl.col("season") != BURN_IN_SEASON)
            & pl.col("actual").is_not_null()
        )
        .select(
            *_BLOCK, "game_id", "source", "x", "home_ind", "pred", "actual", "scored"
        )
        .sort(*_BLOCK, "game_id", "source")
    )


# --- scoring -----------------------------------------------------------------


def _era_slices(df: pl.DataFrame):
    yield gap.POOLED, df
    for era, years in SCORED_ERAS.items():
        yield era, df.filter(pl.col("season").is_in(years))


def mae_table(predictions: pl.DataFrame) -> pl.DataFrame:
    """MAE per source over scored games, pooled and by era."""
    scored = predictions.filter(pl.col("scored"))
    return pl.concat(
        part.group_by("source")
        .agg(n_games=pl.len(), mae=(pl.col("pred") - pl.col("actual")).abs().mean())
        .select(pl.lit(era).alias("era"), "source", "n_games", "mae")
        .sort("source")
        for era, part in _era_slices(scored)
    )


def paired_bootstrap(
    predictions: pl.DataFrame,
    baselines=BASELINES,
    n_boot: int = 2000,
    seed: int = 0,
    by_era: bool = True,
) -> pl.DataFrame:
    """Paired ΔMAE (source - baseline) with a 95% CI from resampling (season,
    week) blocks with replacement; every pair shares the same resamples."""
    errors = (
        predictions.filter(pl.col("scored"))
        .with_columns(err=(pl.col("pred") - pl.col("actual")).abs())
        .pivot("source", index=[*_BLOCK, "game_id"], values="err")
    )
    sources = [s for s in SOURCES if s in errors.columns]
    blocks = (
        errors.group_by(_BLOCK)
        .agg(pl.len().alias("n"), *(pl.col(s).sum() for s in sources))
        .sort(_BLOCK)
    )
    slices = _era_slices(blocks) if by_era else [(gap.POOLED, blocks)]
    out = []
    for era, part in slices:
        if part.is_empty():
            continue
        n_blocks = part.height
        draws = np.random.default_rng(seed).integers(0, n_blocks, (n_boot, n_blocks))
        counts = np.zeros((n_boot, n_blocks))
        np.add.at(counts, (np.arange(n_boot)[:, None], draws), 1.0)
        sums, n = part.select(sources).to_numpy(), part["n"].to_numpy()
        point = sums.sum(axis=0) / n.sum()
        boot = (counts @ sums) / (counts @ n)[:, None]
        for i, source in enumerate(sources):
            for baseline in baselines:
                if baseline == source or baseline not in sources:
                    continue
                j = sources.index(baseline)
                lo, hi = np.percentile(boot[:, i] - boot[:, j], [2.5, 97.5])
                out.append(
                    {
                        "era": era,
                        "source": source,
                        "baseline": baseline,
                        "n_games": int(n.sum()),
                        "n_blocks": n_blocks,
                        "delta_mae": float(point[i] - point[j]),
                        "ci_lo": float(lo),
                        "ci_hi": float(hi),
                    }
                )
    return pl.DataFrame(out)


def stop_rule_verdict(paired: pl.DataFrame) -> tuple[str, str]:
    """("PASS" | "STOP", one verdict line) from the pooled cfbfastR rows."""
    rows = {
        r["baseline"]: r
        for r in paired.filter(
            (pl.col("era") == gap.POOLED) & (pl.col("source") == "cfbfastr")
        ).iter_rows(named=True)
    }

    def describe(baseline: str) -> str:
        r = rows.get(baseline)
        if r is None:
            return f"{baseline} (no comparison)"
        return (
            f"{baseline} (ΔMAE {r['delta_mae']:+.3f} "
            f"[{r['ci_lo']:+.3f}, {r['ci_hi']:+.3f}])"
        )

    beaten = [b for b in STOP_RULE_BASELINES if b in rows and rows[b]["ci_hi"] < 0]
    failed = [b for b in STOP_RULE_BASELINES if b not in beaten]
    if not failed:
        return "PASS", "VERDICT: PASS — cfbfastR beats " + " and ".join(
            describe(b) for b in beaten
        )
    line = "VERDICT: STOP — cfbfastR does not beat " + " or ".join(
        describe(b) for b in failed
    )
    if beaten:
        line += "; it beats " + describe(beaten[0])
    return "STOP", line


def run_downstream(
    plays: pl.DataFrame,
    fastr: pl.DataFrame,
    games: pl.DataFrame,
    *,
    lam: float = RIDGE_LAMBDA,
    n_boot: int = 2000,
    seed: int = 0,
) -> DownstreamResult:
    population, drops = build_population(plays, fastr)
    predictions = predict_margins(rating_rows(population, games, lam))
    paired = paired_bootstrap(predictions, n_boot=n_boot, seed=seed)
    verdict, line = stop_rule_verdict(paired)
    return DownstreamResult(
        predictions, mae_table(predictions), paired, drops, verdict, line
    )
