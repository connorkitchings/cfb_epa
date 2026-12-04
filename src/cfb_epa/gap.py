"""Phase 0 empirical gap test: CFB empirical EP versus NFL, CFBD and cfbfastR.

Every source is mapped to one state vocabulary (``down``, ``distance``,
``yards_to_goal``, ``half``, ``half_seconds_left``) and bucketed by ``BUCKET``.

Design choices (documented once, here):

- **State population.** A row is an EP state only if it has a valid bucket and
  is a scrimmage-type play. CFBD play types are classified explicitly
  (``SCRIMMAGE_PLAY_TYPES`` kept, ``NON_SCRIMMAGE_PLAY_TYPES`` dropped as
  ``non_scrimmage``): kickoffs carry down 1, distance 10 and the kicking team's
  65 yards to goal, and timeouts repeat the next play's state, so neither is a
  state. Punts, field goals and penalties are kept, as nflfastR keeps them. A
  play type in neither set (or null) is dropped as ``unknown_play_type`` and
  counted in the filter table, never silently kept. The same population feeds
  the CFB bucket means, the next-state lookup of empirical EPA, the ppa
  comparison and the cfbfastR join. cfbfastR's own states are classified the
  same way by ``orig_play_type`` (the CFBD type); nflverse states need a play
  type in ``NFL_STATE_PLAY_TYPES``.
- **CFB empirical EP** per bucket is the mean ``next_score_points``. Its 95% CI is
  a percentile bootstrap that resamples whole games with Poisson(1) weights.
- **NFL** (nflfastR ``ep``) uses regular-season (``REG``) plays only, mirroring the
  headline CFB population; overtime (``game_half == "Overtime"``) is excluded.
  Within each bucket NFL plays are reweighted to the CFB mix of cells (distance
  capped at ``DISTANCE_CAP``, exact yards_to_goal, ``TIME_BIN``-second bins of
  seconds left in the half): weight = CFB cell share / NFL cell share, so the
  reweighted mean is sum(CFB share x NFL cell mean) over covered cells divided
  by the covered CFB share. NFL cells without CFB plays get weight 0; the CFB
  share in cells with no NFL plays is reported as ``cfb_uncovered_share``.
  The delta CI bootstraps the CFB side by game and holds the NFL side (and the
  cell weights) fixed: NFL sampling error is not in the interval.
- **CFBD** exposes only ``ppa``. The comparison reads ``ppa_api`` (the current
  API version for every season), so both eras share one PPA version; the
  older capture ``ppa_r2_capture`` is only summarised next to it. Empirical
  EPA is EP(after) - EP(before) with bucket EP from the same population and
  era, where EP(after) is:
  the play's own ``next_score_points`` on a scoring-event row (see
  ``scoring_event``; labels count a TD as 7, so no kickoff term),
  otherwise EP of the next valid-state play in the same game and half by
  ``play_seq`` (non-state rows, such as kickoffs, timeouts and rows without a
  valid down/distance/yard line, are skipped),
  negated when that play's offense differs (change of possession), and 0 when
  the half has no later valid-state play. ``ppa_api`` is never filled: rows with
  null ``ppa_api`` (or null EPA) are dropped. The delta is the paired per-play
  difference EPA - ppa_api, bootstrapped by game.
- **cfbfastR** ``id`` has the CFBD play id format (game_id + 9-digit ESPN
  suffix), so plays join on (game_id, id). With a join rate of at least
  ``MIN_JOIN_RATE`` the delta is the paired per-play difference
  next_score_points - EP_start on joined plays; otherwise cfbfastR plays in the
  population's games are bucketed by their own state columns and compared
  against the full CFB bucket EP (cfbfastR held fixed).
- **Sensitivities.** Team strength: a game's closing spread is the median
  ``spread`` across providers; the 1st-and-10 CFB-vs-NFL delta is recomputed
  on CFB games within a |spread| limit (games without a spread dropped),
  optionally against NFL games within the same |``spread_line``| limit.
  Reconciliation: ``include_nonreconciling`` keeps games whose play-by-play
  score does not reconcile; ``reconcile_profile`` compares those games with
  the kept ones (season, game class, P5/G5/FCS, total points, spread).
"""

from __future__ import annotations

import io
from collections.abc import Iterator, Sequence
from dataclasses import dataclass

import numpy as np
import polars as pl

from cfb_epa.events import SCORING_PLAY_TYPES, TRY_PLAY_TYPES
from cfb_epa.labels import POINTS, half_of
from cfb_epa.plays import FBS_FBS, FBS_FCS

BUCKET = ("down", "distance_band", "yard_band", "half", "last_two_min")
COARSE_BUCKET = ("down", "yard_band")
SCORE_CLASSES = tuple(POINTS)
ERAS: dict[str, tuple[int, ...]] = {
    "2015-2019": (2015, 2016, 2017, 2018, 2019),
    "2021-2025": (2021, 2022, 2023, 2024, 2025),
}
POOLED = "pooled"
POPULATIONS = (FBS_FBS, FBS_FCS)
LAST_TWO_MIN_SECONDS = 120
DISTANCE_CAP = 20
TIME_BIN = 30
MIN_JOIN_RATE = 0.5
KEPT = "kept"
GAP_LEAD_COLUMNS = (
    "comparison",
    "population",
    "era",
    "garbage_time",
    "rank",
    *BUCKET,
    "n",
    "cfb_value",
    "other_value",
    "delta",
    "delta_lo",
    "delta_hi",
    "low_n",
    "score",
    "method",
)
SCRIMMAGE_PLAY_TYPES = frozenset(
    {
        "Rush",
        "Rushing Touchdown",
        "Pass",
        "Pass Completion",
        "Pass Reception",
        "Pass Incompletion",
        "Passing Touchdown",
        "Sack",
        "Interception",
        "Pass Interception Return",
        "Interception Return Touchdown",
        "Fumble",
        "Fumble Recovery (Own)",
        "Fumble Recovery (Opponent)",
        "Fumble Return Touchdown",
        "Safety",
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
"""CFBD play types that are EP states: scrimmage plays, punts, FGs, penalties.
"Punt Return" rows are punts typed from the punting offense (verified)."""

NON_SCRIMMAGE_PLAY_TYPES = frozenset(
    {
        "Kickoff",
        "Kickoff Return (Offense)",
        "Kickoff Return Touchdown",
        *TRY_PLAY_TYPES,
        "Timeout",
        "End Period",
        "End of Half",
        "End of Game",
        "End of Regulation",
        "Coin Toss",
        "placeholder",
        "Uncategorized",
    }
)
"""CFBD play types that are never EP states (free kicks, tries, administrative)."""

NFL_STATE_PLAY_TYPES = (
    "pass",
    "run",
    "punt",
    "field_goal",
    "no_play",
    "qb_kneel",
    "qb_spike",
)
SCRIMMAGE, NON_SCRIMMAGE, UNKNOWN_PLAY_TYPE = (
    "scrimmage",
    "non_scrimmage",
    "unknown_play_type",
)
_DIST_BREAKS = ((1, "1"), (3, "2-3"), (6, "4-6"), (10, "7-10"))
_YARD_BREAKS = ((3, "1-3"), (10, "4-10"), (20, "11-20"))


# --- Buckets and per-source states ----------------------------------------------


def distance_band(distance: pl.Expr) -> pl.Expr:
    """1, 2-3, 4-6, 7-10, 11+; null for distance < 1 or null."""
    expr = pl.when(distance < 1).then(None)
    for upper, label in _DIST_BREAKS:
        expr = expr.when(distance <= upper).then(pl.lit(label))
    return expr.when(distance > 10).then(pl.lit("11+"))


def yard_band(yards_to_goal: pl.Expr) -> pl.Expr:
    """1-3, 4-10, 11-20, then 21-30 ... 91-99; null outside 1-99."""
    expr = pl.when((yards_to_goal < 1) | (yards_to_goal > 99)).then(None)
    for upper, label in _YARD_BREAKS:
        expr = expr.when(yards_to_goal <= upper).then(pl.lit(label))
    tens = ((yards_to_goal - 1) // 10) * 10
    return expr.otherwise(
        (tens + 1).cast(pl.String)
        + pl.lit("-")
        + pl.min_horizontal(tens + 10, 99).cast(pl.String)
    )


def yard_band_order() -> list[str]:
    return [label for _, label in _YARD_BREAKS] + [
        f"{t + 1}-{min(t + 10, 99)}" for t in range(20, 100, 10)
    ]


def distance_band_order() -> list[str]:
    return [label for _, label in _DIST_BREAKS] + ["11+"]


def add_buckets(states: pl.DataFrame) -> pl.DataFrame:
    """Add BUCKET columns and ``valid_state`` (regulation, down 1-4, all bands)."""
    out = states.with_columns(
        distance_band=distance_band(pl.col("distance")),
        yard_band=yard_band(pl.col("yards_to_goal")),
        last_two_min=pl.col("half_seconds_left") <= LAST_TWO_MIN_SECONDS,
    )
    return out.with_columns(
        valid_state=pl.all_horizontal(
            pl.col("down").is_between(1, 4),
            *(pl.col(c).is_not_null() for c in BUCKET),
        ).fill_null(False)
    )


def era_of(season: pl.Expr) -> pl.Expr:
    expr = pl.when(False).then(None)
    for name, years in ERAS.items():
        expr = expr.when(season.is_in(years)).then(pl.lit(name))
    return expr


def play_class(play_type: pl.Expr) -> pl.Expr:
    """SCRIMMAGE, NON_SCRIMMAGE or UNKNOWN_PLAY_TYPE (also for null) per CFBD type."""
    return (
        pl.when(play_type.is_in(list(SCRIMMAGE_PLAY_TYPES)))
        .then(pl.lit(SCRIMMAGE))
        .when(play_type.is_in(list(NON_SCRIMMAGE_PLAY_TYPES)))
        .then(pl.lit(NON_SCRIMMAGE))
        .otherwise(pl.lit(UNKNOWN_PLAY_TYPE))
    )


def _scrimmage_only(states: pl.DataFrame) -> pl.DataFrame:
    """Add ``play_class`` and restrict ``valid_state`` to scrimmage play types."""
    return states.with_columns(play_class=play_class(pl.col("play_type"))).with_columns(
        valid_state=pl.col("valid_state") & (pl.col("play_class") == SCRIMMAGE)
    )


def cfb_states(plays: pl.DataFrame) -> pl.DataFrame:
    """The v0 play table with states, buckets, ``play_class`` and ``era``."""
    clock = pl.col("clock_minutes") * 60 + pl.col("clock_seconds")
    first_of_half = pl.col("period").is_in([1, 3])
    states = add_buckets(
        plays.with_columns(
            half=half_of(pl.col("period")),
            half_seconds_left=pl.when(first_of_half).then(clock + 900).otherwise(clock),
        )
    )
    return _scrimmage_only(states).with_columns(era=era_of(pl.col("season")))


def nfl_states(pbp: pl.DataFrame) -> pl.DataFrame:
    """nflverse regular-season regulation plays with a valid state, a play type
    in NFL_STATE_PLAY_TYPES and ``ep``. nflverse kickoffs, tries and timeout
    rows have a null down, so the population matches the CFB one. The
    game-level closing ``spread_line`` is kept for the team-strength filter."""
    half = pl.col("game_half").replace_strict(
        {"Half1": 1, "Half2": 2}, default=None, return_dtype=pl.Int8
    )
    states = pbp.filter(
        (pl.col("season_type") == "REG")
        & pl.col("play_type").is_in(NFL_STATE_PLAY_TYPES)
    ).select(
        "game_id",
        pl.col("season").cast(pl.Int64),
        pl.col("down").cast(pl.Int64),
        pl.col("ydstogo").cast(pl.Int64).alias("distance"),
        pl.col("yardline_100").cast(pl.Int64).alias("yards_to_goal"),
        half.alias("half"),
        pl.col("half_seconds_remaining").cast(pl.Int64).alias("half_seconds_left"),
        "ep",
        pl.col("spread_line").cast(pl.Float64),
    )
    return (
        add_buckets(states)
        .filter(pl.col("valid_state") & pl.col("ep").is_not_null())
        .with_columns(era=era_of(pl.col("season")))
    )


def cfbfastr_states(pbp: pl.DataFrame) -> pl.DataFrame:
    """cfbfastR regular-season regulation plays with a valid state and EP_start,
    restricted to scrimmage plays by ``orig_play_type`` (the CFBD type, so
    ``play_class`` applies; a null or unknown type is dropped).

    ``start.TimeSecsRem`` is seconds left in the half (verified: equals the
    clock plus 900 in periods 1 and 3 on the 2023 file).
    """
    states = pbp.filter(
        (pl.col("season_type") == "regular") & (pl.col("period") <= 4)
    ).select(
        pl.col("game_id").cast(pl.Int64),
        pl.col("id").cast(pl.Int64),
        pl.col("season").cast(pl.Int64),
        pl.col("down").cast(pl.Int64),
        pl.col("distance").cast(pl.Int64),
        pl.col("start.yardsToEndzone").cast(pl.Int64).alias("yards_to_goal"),
        half_of(pl.col("period")).alias("half"),
        pl.col("start.TimeSecsRem").cast(pl.Int64).alias("half_seconds_left"),
        pl.col("orig_play_type").alias("play_type"),
        "EP_start",
    )
    return (
        _scrimmage_only(add_buckets(states))
        .filter(pl.col("valid_state") & pl.col("EP_start").is_not_null())
        .with_columns(era=era_of(pl.col("season")))
    )


# --- Filters ----------------------------------------------------------------------


def drop_reason(
    include_garbage_time: bool, include_nonreconciling: bool = False
) -> pl.Expr:
    """First failed filter per CFB row, else ``KEPT``. Needs cfb_states columns.
    ``include_nonreconciling`` skips the ``game_not_reconciled`` step."""
    steps = [
        ("overtime", pl.col("half").is_null()),
        ("not_regular_season", ~pl.col("is_regular_season").fill_null(False)),
        ("unknown_play_type", pl.col("play_class") == UNKNOWN_PLAY_TYPE),
        ("non_scrimmage", pl.col("play_class") == NON_SCRIMMAGE),
        (
            "invalid_state",
            ~pl.col("valid_state") | pl.col("next_score_points").is_null(),
        ),
        ("game_not_reconciled", ~pl.col("game_reconciles").fill_null(False)),
        (
            "unmapped_scoring_game",
            pl.col("flag_unmapped_scoring").fill_null(False).any().over("game_id"),
        ),
        ("stale_period", pl.col("flag_stale_period").fill_null(False)),
        ("garbage_time", pl.col("flag_garbage_time").fill_null(False)),
    ]
    skipped = {
        name
        for name, include in (
            ("game_not_reconciled", include_nonreconciling),
            ("garbage_time", include_garbage_time),
        )
        if include
    }
    expr = pl.when(False).then(pl.lit(KEPT))
    for name, failed in steps:
        if name not in skipped:
            expr = expr.when(failed).then(pl.lit(name))
    return expr.otherwise(pl.lit(KEPT))


def filter_counts(states: pl.DataFrame) -> pl.DataFrame:
    """Rows per (game_class, era, reason) from a frame with ``reason``."""
    return (
        states.group_by("game_class", pl.col("era").fill_null("other"), "reason")
        .len("rows")
        .sort("game_class", "era", "reason")
    )


def era_slices(df: pl.DataFrame) -> Iterator[tuple[str, pl.DataFrame]]:
    """(era, rows) for each era in ERAS, then POOLED (all eras, nothing else)."""
    for name in ERAS:
        yield name, df.filter(pl.col("era") == name)
    yield POOLED, df.filter(pl.col("era").is_not_null())


# --- Game-level bootstrap ---------------------------------------------------------


def game_bootstrap(
    df: pl.DataFrame,
    keys: Sequence[str],
    values: Sequence[str],
    *,
    n_boot: int,
    seed: int,
    chunk: int = 100,
) -> pl.DataFrame:
    """Per-key means with 95% percentile CIs from a game-resampling bootstrap.

    Each replicate gives every game a Poisson(1) weight and recomputes each key's
    mean as weighted sum / weighted count from per-game sums and counts. All
    ``values`` share the replicate weights, so they are paired. Rows with a null
    in any value are dropped; ``n_boot`` must be at least 1. Returns long rows:
    keys, ``value``, ``n``, ``games``, ``mean``, ``ci_lo``, ``ci_hi``.
    """
    keys = list(keys)
    df = df.drop_nulls(list(values))
    cells = df.select(keys).unique().sort(keys).with_row_index("_k")
    games = df.select("game_id").unique().sort("game_id").with_row_index("_g")
    per_game = (
        df.join(cells, on=keys)
        .join(games, on="game_id")
        .group_by("_g", "_k")
        .agg(pl.len().alias("_n"), *(pl.col(v).sum() for v in values))
    )
    g, k = per_game["_g"].to_numpy(), per_game["_k"].to_numpy()
    shape = (games.height, cells.height)
    counts = np.zeros(shape)
    counts[g, k] = per_game["_n"].to_numpy()
    sums = {v: np.zeros(shape) for v in values}
    for v in values:
        sums[v][g, k] = per_game[v].to_numpy()

    rng = np.random.default_rng(seed)
    boot = {v: [] for v in values}
    for start in range(0, n_boot, chunk):
        weights = rng.poisson(1.0, size=(min(chunk, n_boot - start), shape[0]))
        denom = weights @ counts
        with np.errstate(invalid="ignore", divide="ignore"):
            for v in values:
                boot[v].append((weights @ sums[v]) / denom)

    games_per_cell = (counts > 0).sum(axis=0)
    frames = []
    for v in values:
        lo, hi = _nan_percentiles(np.vstack(boot[v]))
        frames.append(
            cells.drop("_k").with_columns(
                value=pl.lit(v),
                n=pl.Series(counts.sum(axis=0).astype(np.int64)),
                games=pl.Series(games_per_cell.astype(np.int64)),
                mean=pl.Series(sums[v].sum(axis=0) / counts.sum(axis=0)),
                ci_lo=pl.Series(lo),
                ci_hi=pl.Series(hi),
            )
        )
    return pl.concat(frames).fill_nan(None)


def _nan_percentiles(reps: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    lo = np.full(reps.shape[1], np.nan)
    hi = np.full(reps.shape[1], np.nan)
    finite = np.isfinite(reps).any(axis=0)
    if finite.any():
        lo[finite], hi[finite] = np.nanpercentile(reps[:, finite], [2.5, 97.5], axis=0)
    return lo, hi


# --- Comparison (a): nflfastR ep, reweighted to the CFB within-bucket mix ---------


def _with_cells(df: pl.DataFrame, distance_cap: int, time_bin: int) -> pl.DataFrame:
    return df.with_columns(
        _dist=pl.min_horizontal(pl.col("distance"), pl.lit(distance_cap)),
        _tbin=pl.col("half_seconds_left") // time_bin,
    )


def _state_mix(prefix: str) -> list[pl.Expr]:
    return [
        pl.col("distance").mean().alias(f"{prefix}_mean_distance"),
        pl.col("yards_to_goal").mean().alias(f"{prefix}_mean_yards_to_goal"),
        pl.col("half_seconds_left").mean().alias(f"{prefix}_mean_seconds_left"),
    ]


def reweight_nfl(
    cfb: pl.DataFrame,
    nfl: pl.DataFrame,
    *,
    keys: Sequence[str] = BUCKET,
    distance_cap: int = DISTANCE_CAP,
    time_bin: int = TIME_BIN,
) -> pl.DataFrame:
    """Per CFB ``keys`` group (default: bucket): NFL raw and reweighted ``ep``,
    coverage and state mixes."""
    keys = list(keys)
    cell = [*keys, "_dist", "yards_to_goal", "_tbin"]
    cfb_cells = (
        _with_cells(cfb, distance_cap, time_bin)
        .group_by(cell)
        .len("_n")
        .with_columns(_share=pl.col("_n") / pl.col("_n").sum().over(keys))
    )
    nfl_cells = (
        _with_cells(nfl, distance_cap, time_bin)
        .group_by(cell)
        .agg(_ep=pl.col("ep").mean())
    )
    covered = pl.col("_ep").is_not_null()
    reweighted = (
        cfb_cells.join(nfl_cells, on=cell, how="left")
        .group_by(keys)
        .agg(
            nfl_rw_ep=(pl.col("_share") * pl.col("_ep")).filter(covered).sum()
            / pl.col("_share").filter(covered).sum(),
            cfb_uncovered_share=pl.col("_share").filter(~covered).sum(),
        )
        .with_columns(pl.col("nfl_rw_ep").fill_nan(None))
    )
    nfl_raw = nfl.group_by(keys).agg(
        pl.len().alias("n_nfl"),
        pl.col("ep").mean().alias("nfl_raw_ep"),
        *_state_mix("nfl"),
    )
    cfb_mix = cfb.group_by(keys).agg(*_state_mix("cfb"))
    return (
        cfb_mix.join(reweighted, on=keys, how="left")
        .join(nfl_raw, on=keys, how="left")
        .with_columns(pl.col("n_nfl").fill_null(0))
    )


# --- Comparison (b): CFBD ppa versus empirical EPA --------------------------------


def scoring_event() -> pl.Expr:
    """Rows that are next-score events, as ``events.extract_events`` decides:
    a mapped scoring play_type, or a CFBD ``scoring`` row (text-attributed, e.g.
    2025 TDs typed "Rush") that is not a try. Games with unresolved scoring
    rows are excluded upstream, so every such row here is an event. The text
    test for try rows is approximated by TRY_PLAY_TYPES; EPA is computed only
    on valid down/distance rows, which try rows are not."""
    play_type = pl.col("play_type")
    return play_type.is_in(list(SCORING_PLAY_TYPES)) | (
        pl.col("scoring").fill_null(False) & ~play_type.is_in(list(TRY_PLAY_TYPES))
    )


def empirical_epa(states: pl.DataFrame, ep: pl.DataFrame) -> pl.DataFrame:
    """``states`` (valid-state regulation rows of whole games) plus ``ep_before``,
    ``ep_after`` and ``empirical_epa``; see the module docstring for the rule.

    ``ep``: BUCKET columns plus ``ep`` (CFB bucket means). A play whose own or
    next bucket has no EP gets a null EPA.
    """
    lookup = ep.select(*BUCKET, "ep")
    within = ["game_id", "half"]
    rows = (
        states.filter(pl.col("valid_state"))
        .join(lookup, on=list(BUCKET), how="left")
        .sort("game_id", "play_seq")
    )
    next_offense = pl.col("offense").shift(-1).over(within)
    next_ep = pl.col("ep").shift(-1).over(within)
    has_next = pl.col("play_seq").shift(-1).over(within).is_not_null()
    ep_after = (
        pl.when(scoring_event())
        .then(pl.col("next_score_points").cast(pl.Float64))
        .when(~has_next)
        .then(pl.lit(0.0))
        .when(next_offense == pl.col("offense"))
        .then(next_ep)
        .otherwise(-next_ep)
    )
    return rows.with_columns(ep_before=pl.col("ep"), ep_after=ep_after).with_columns(
        empirical_epa=pl.col("ep_after") - pl.col("ep_before")
    )


# --- Drift sanity check: naive per-bucket class model -----------------------------


def _class_counts(train: pl.DataFrame, keys: Sequence[str]) -> pl.DataFrame:
    labels = pl.col("next_score_class").cast(pl.String)
    return train.group_by(keys).agg(
        *((labels == c).sum().alias(c) for c in SCORE_CLASSES)
    )


def _probabilities(counts: pl.DataFrame, alpha: float) -> pl.DataFrame:
    total = pl.sum_horizontal(SCORE_CLASSES) + alpha * len(SCORE_CLASSES)
    return counts.with_columns(
        (pl.col(c) + alpha) / total for c in SCORE_CLASSES
    ).rename({c: f"p_{c}" for c in SCORE_CLASSES})


def fit_bucket_model(
    train: pl.DataFrame,
    *,
    keys: Sequence[str] = BUCKET,
    coarse_keys: Sequence[str] = COARSE_BUCKET,
    alpha: float = 1.0,
) -> tuple[pl.DataFrame, pl.DataFrame, pl.DataFrame]:
    """Laplace-smoothed class distributions: (bucket, coarse bucket, global)."""
    global_counts = _class_counts(train.with_columns(_all=pl.lit(1)), ["_all"])
    return (
        _probabilities(_class_counts(train, keys), alpha),
        _probabilities(_class_counts(train, coarse_keys), alpha),
        _probabilities(global_counts, alpha).drop("_all"),
    )


def score_bucket_model(
    model: tuple[pl.DataFrame, pl.DataFrame, pl.DataFrame],
    test: pl.DataFrame,
    *,
    keys: Sequence[str] = BUCKET,
    coarse_keys: Sequence[str] = COARSE_BUCKET,
) -> dict[str, float]:
    """Mean multiclass log loss and Brier (sum over classes) on ``test``.

    A test row whose bucket is absent from training uses its coarse bucket, and
    the global distribution if that is absent too.
    """
    fine, coarse, overall = model
    probs = [f"p_{c}" for c in SCORE_CLASSES]
    scored = (
        test.select(*dict.fromkeys([*keys, *coarse_keys]), "next_score_class")
        .join(fine, on=list(keys), how="left")
        .join(coarse, on=list(coarse_keys), how="left", suffix="_coarse")
        .join(overall, how="cross", suffix="_global")
    )
    chosen = scored.select(
        pl.col("next_score_class").cast(pl.String).alias("y"),
        *(pl.coalesce(p, f"{p}_coarse", f"{p}_global").alias(p) for p in probs),
    )
    truth = [(pl.col("y") == c).cast(pl.Float64) for c in SCORE_CLASSES]
    p_true = pl.sum_horizontal(t * pl.col(p) for t, p in zip(truth, probs))
    brier = pl.sum_horizontal((pl.col(p) - t) ** 2 for t, p in zip(truth, probs))
    result = chosen.select(
        log_loss=-p_true.log().mean(), brier=brier.mean(), n=pl.len()
    ).row(0, named=True)
    return {**result, "n": int(result["n"])}


def drift_table(kept: pl.DataFrame) -> pl.DataFrame:
    """Fit/eval log loss and Brier: early->late, early in-sample, late self-fit."""
    early, late = (kept.filter(pl.col("era") == era) for era in ERAS)
    early_name, late_name = ERAS
    rows = []
    for fit_era, train, eval_era, test in (
        (early_name, early, late_name, late),
        (early_name, early, early_name, early),
        (late_name, late, late_name, late),
    ):
        if train.is_empty() or test.is_empty():
            continue
        scores = score_bucket_model(fit_bucket_model(train), test)
        rows.append({"fit_era": fit_era, "eval_era": eval_era, **scores})
    return pl.DataFrame(
        rows,
        schema={
            "fit_era": pl.String,
            "eval_era": pl.String,
            "log_loss": pl.Float64,
            "brier": pl.Float64,
            "n": pl.Int64,
        },
    )


# --- Orchestration ---------------------------------------------------------------


@dataclass(frozen=True)
class GapResult:
    bucket_ep: pl.DataFrame
    gaps: pl.DataFrame
    drift: pl.DataFrame
    filters: pl.DataFrame
    coverage: pl.DataFrame
    first_and_ten: pl.DataFrame


def first_and_ten_ep(kept: pl.DataFrame) -> pl.DataFrame:
    """Sanity curve: mean next_score_points on 1st-and-10 by half and yard band."""
    return (
        kept.filter((pl.col("down") == 1) & (pl.col("distance") == 10))
        .group_by("half", "yard_band")
        .agg(n=pl.len(), ep=pl.col("next_score_points").mean())
        .sort("half", "yard_band")
    )


def _long(boot: pl.DataFrame, source: str, value: str) -> pl.DataFrame:
    return boot.filter(pl.col("value") == value).select(
        pl.lit(source).alias("source"), *BUCKET, "n", "mean", "ci_lo", "ci_hi"
    )


def _gap_rows(
    comparison: str,
    base: pl.DataFrame,
    cfb_value: pl.Expr,
    other_value: pl.Expr,
    delta_lo: pl.Expr,
    delta_hi: pl.Expr,
    method: str,
) -> pl.DataFrame:
    return base.with_columns(
        comparison=pl.lit(comparison),
        method=pl.lit(method),
        cfb_value=cfb_value,
        other_value=other_value,
        delta_lo=delta_lo,
        delta_hi=delta_hi,
    ).with_columns(delta=pl.col("cfb_value") - pl.col("other_value"))


def _cfb_ep(kept: pl.DataFrame, n_boot: int, seed: int) -> pl.DataFrame:
    boot = game_bootstrap(kept, BUCKET, ["next_score_points"], n_boot=n_boot, seed=seed)
    return _long(boot, "cfb_empirical_ep", "next_score_points")


def _compare_nfl(cfb_ep: pl.DataFrame, kept: pl.DataFrame, nfl: pl.DataFrame):
    keys = list(BUCKET)
    weighted = reweight_nfl(kept, nfl)
    base = cfb_ep.select(*keys, "n", "mean", "ci_lo", "ci_hi").join(
        weighted, on=keys, how="left"
    )
    gaps = _gap_rows(
        "cfb_vs_nflfastr",
        base,
        pl.col("mean"),
        pl.col("nfl_rw_ep"),
        pl.col("ci_lo") - pl.col("nfl_rw_ep"),
        pl.col("ci_hi") - pl.col("nfl_rw_ep"),
        "nfl_fixed_reweighted",
    ).drop("mean", "ci_lo", "ci_hi")
    bucket_rows = pl.concat(
        [
            weighted.select(
                pl.lit(source).alias("source"),
                *keys,
                pl.col("n_nfl").alias("n"),
                pl.col(column).alias("mean"),
                pl.lit(None, pl.Float64).alias("ci_lo"),
                pl.lit(None, pl.Float64).alias("ci_hi"),
            )
            for source, column in (
                ("nflfastr_ep_raw", "nfl_raw_ep"),
                ("nflfastr_ep_reweighted", "nfl_rw_ep"),
            )
        ]
    )
    return bucket_rows, gaps


PPA_VERSIONS = ("ppa_api", "ppa_r2_capture")
VERSION_VALUES = (*PPA_VERSIONS, "empirical_epa")


def ppa_version_counts(kept: pl.DataFrame) -> dict[str, float | int | None]:
    """PPA version summary over kept rows with ``empirical_epa``.

    ``mean_<v>``: mean of each of ``ppa_api``, ``ppa_r2_capture`` over the rows
    where it is non-null (None if there are none). ``n_both_versions`` and
    ``mean_<v>_both`` (also for ``empirical_epa``): the same means on the
    identical plays where all three are non-null, so the version effect is
    not confounded by which plays each version covers. Nulls are never 0.
    """
    both = kept.drop_nulls(list(VERSION_VALUES))
    return {
        **{f"mean_{v}": kept[v].mean() for v in PPA_VERSIONS},
        "n_both_versions": both.height,
        **{f"mean_{v}_both": both[v].mean() for v in VERSION_VALUES},
    }


def _compare_cfbd(
    cfb_ep: pl.DataFrame,
    population_rows: pl.DataFrame,
    n_boot: int,
    seed: int,
):
    ep = cfb_ep.select(*BUCKET, pl.col("mean").alias("ep"))
    kept = empirical_epa(population_rows, ep).filter(pl.col("reason") == KEPT)
    scored = kept.filter(
        pl.col("ppa_api").is_not_null() & pl.col("empirical_epa").is_not_null()
    ).with_columns(_diff=pl.col("empirical_epa") - pl.col("ppa_api"))
    counts = {
        "ppa_null": kept["ppa_api"].null_count(),
        "epa_null": kept["empirical_epa"].null_count(),
        "ppa_compared": scored.height,
        "mean_empirical_epa": kept["empirical_epa"].mean(),
        "mean_ppa": scored["ppa_api"].mean(),
        **ppa_version_counts(kept),
    }
    boot = game_bootstrap(
        scored, BUCKET, ["empirical_epa", "ppa_api", "_diff"], n_boot=n_boot, seed=seed
    )
    epa, ppa = (
        _long(boot, "cfb_empirical_epa", "empirical_epa"),
        _long(boot, "cfbd_ppa", "ppa_api"),
    )
    diff = boot.filter(pl.col("value") == "_diff").select(
        *BUCKET, "n", pl.col("ci_lo").alias("_lo"), pl.col("ci_hi").alias("_hi")
    )
    base = diff.join(
        epa.select(*BUCKET, pl.col("mean").alias("_epa")), on=list(BUCKET)
    ).join(ppa.select(*BUCKET, pl.col("mean").alias("_ppa")), on=list(BUCKET))
    gaps = _gap_rows(
        "cfb_vs_cfbd",
        base,
        pl.col("_epa"),
        pl.col("_ppa"),
        pl.col("_lo"),
        pl.col("_hi"),
        "paired_play_bootstrap",
    ).drop("_lo", "_hi", "_epa", "_ppa")
    return pl.concat([epa, ppa]), gaps, counts


def _compare_cfbfastr(
    cfb_ep: pl.DataFrame,
    kept: pl.DataFrame,
    fastr: pl.DataFrame,
    n_boot: int,
    seed: int,
):
    joined = kept.join(
        fastr.select("game_id", "id", "EP_start"), on=["game_id", "id"], how="inner"
    )
    rate = joined.height / kept.height if kept.height else 0.0
    if rate >= MIN_JOIN_RATE:
        boot = game_bootstrap(
            joined.with_columns(_diff=pl.col("next_score_points") - pl.col("EP_start")),
            BUCKET,
            ["next_score_points", "EP_start", "_diff"],
            n_boot=n_boot,
            seed=seed,
        )
        ours = _long(boot, "cfb_empirical_ep_joined", "next_score_points")
        theirs = _long(boot, "cfbfastr_ep_start", "EP_start")
        diff = boot.filter(pl.col("value") == "_diff").select(
            *BUCKET, "n", pl.col("ci_lo").alias("_lo"), pl.col("ci_hi").alias("_hi")
        )
        method, lo, hi = "play_join", pl.col("_lo"), pl.col("_hi")
    else:
        ours = cfb_ep
        theirs = (
            fastr.filter(pl.col("game_id").is_in(kept["game_id"].unique().implode()))
            .group_by(BUCKET)
            .agg(pl.len().alias("n"), pl.col("EP_start").mean().alias("mean"))
            .select(
                pl.lit("cfbfastr_ep_start").alias("source"),
                *BUCKET,
                "n",
                "mean",
                pl.lit(None, pl.Float64).alias("ci_lo"),
                pl.lit(None, pl.Float64).alias("ci_hi"),
            )
        )
        diff = cfb_ep.select(
            *BUCKET, "n", pl.col("ci_lo").alias("_lo"), pl.col("ci_hi").alias("_hi")
        )
        method = "own_states"
        lo = pl.col("_lo") - pl.col("_theirs")
        hi = pl.col("_hi") - pl.col("_theirs")
    keys = list(BUCKET)
    base = diff.join(
        ours.select(*keys, pl.col("mean").alias("_ours")), on=keys, how="left"
    ).join(theirs.select(*keys, pl.col("mean").alias("_theirs")), on=keys, how="left")
    gaps = _gap_rows(
        "cfb_vs_cfbfastr", base, pl.col("_ours"), pl.col("_theirs"), lo, hi, method
    ).drop("_lo", "_hi", "_ours", "_theirs")
    bucket_rows = theirs if method == "own_states" else pl.concat([ours, theirs])
    return (
        bucket_rows,
        gaps,
        {"cfbfastr_join_rate": rate, "cfbfastr_joined": joined.height},
    )


def _tag(df: pl.DataFrame, **tags) -> pl.DataFrame:
    return df.with_columns(pl.lit(v).alias(k) for k, v in tags.items())


def rank_gaps(gaps: pl.DataFrame, min_n: int) -> pl.DataFrame:
    """Add ``low_n``, ``score`` = |delta| x n and ``rank`` (1 = largest score)
    within each (comparison, population, era); sorted by that rank."""
    group = ["comparison", "population", "era"]
    return (
        gaps.with_columns(
            low_n=pl.col("n") < min_n,
            score=pl.col("delta").abs() * pl.col("n"),
        )
        .with_columns(
            rank=pl.col("score")
            .rank("ordinal", descending=True)
            .over(group)
            .cast(pl.Int64)
        )
        .sort(*group, "rank", nulls_last=True)
    )


def run_gap_test(
    plays: pl.DataFrame,
    nfl: pl.DataFrame,
    fastr: pl.DataFrame,
    *,
    n_boot: int = 1000,
    seed: int = 0,
    include_garbage_time: bool = False,
    include_nonreconciling: bool = False,
    min_n: int = 200,
) -> GapResult:
    """Run every comparison. ``plays``: cfb_states output; ``nfl``: nfl_states
    output; ``fastr``: cfbfastr_states output. ``include_nonreconciling`` keeps
    games whose score does not reconcile (in both garbage-time runs)."""
    garbage = "included" if include_garbage_time else "excluded"
    other_garbage = "excluded" if include_garbage_time else "included"
    plays = plays.with_columns(
        reason=drop_reason(include_garbage_time, include_nonreconciling),
        _other_reason=drop_reason(not include_garbage_time, include_nonreconciling),
    )
    filters = _tag(filter_counts(plays), garbage_time=garbage)
    buckets, gaps, coverage, drift, first_and_ten = [], [], [], [], []
    for population in POPULATIONS:
        pop = plays.filter(pl.col("game_class") == population)
        for era, rows in era_slices(pop):
            tags = {"population": population, "era": era}
            kept = rows.filter(pl.col("reason") == KEPT)
            if kept.is_empty():
                continue
            cfb_ep = _cfb_ep(kept, n_boot, seed)
            sensitivity = _cfb_ep(
                rows.filter(pl.col("_other_reason") == KEPT), n_boot, seed
            )
            nfl_rows, nfl_gaps = _compare_nfl(
                cfb_ep, kept, nfl.filter(pl.col("era").is_in(_seasons_era(era)))
            )
            cfbd_rows, cfbd_gaps, cfbd_counts = _compare_cfbd(
                cfb_ep, rows, n_boot, seed
            )
            fastr_rows, fastr_gaps, join = _compare_cfbfastr(
                cfb_ep, kept, fastr, n_boot, seed
            )
            primary = pl.concat(
                [cfb_ep, nfl_rows, cfbd_rows, fastr_rows], how="diagonal_relaxed"
            )
            buckets += [
                _tag(primary, **tags, garbage_time=garbage),
                _tag(sensitivity, **tags, garbage_time=other_garbage),
            ]
            gaps += [_tag(g, **tags) for g in (nfl_gaps, cfbd_gaps, fastr_gaps)]
            coverage.append({**tags, "kept": kept.height, **cfbd_counts, **join})
            first_and_ten.append(_tag(first_and_ten_ep(kept), **tags))
        drift.append(
            _tag(
                drift_table(pop.filter(pl.col("reason") == KEPT)), population=population
            )
        )
    bucket_ep = pl.concat(buckets, how="diagonal_relaxed").with_columns(
        low_n=pl.col("n") < min_n
    )
    return GapResult(
        bucket_ep=bucket_ep,
        gaps=_tag(
            rank_gaps(pl.concat(gaps, how="diagonal_relaxed"), min_n),
            garbage_time=garbage,
        ).select(*GAP_LEAD_COLUMNS, pl.exclude(GAP_LEAD_COLUMNS)),
        drift=pl.concat(drift),
        filters=filters,
        coverage=pl.DataFrame(coverage),
        first_and_ten=pl.concat(first_and_ten),
    )


def _seasons_era(era: str) -> list[str]:
    return list(ERAS) if era == POOLED else [era]


# --- Sensitivity: team strength and reconciliation --------------------------------

FIRST_AND_TEN_KEYS = ("half", "yard_band")
P5_CONFERENCES = ("ACC", "Big 12", "Big Ten", "Pac-12", "SEC")
"""Power-five conferences. FBS Independents (Notre Dame included) count as G5."""


def closing_spread(lines: pl.DataFrame) -> pl.DataFrame:
    """``game_id``, ``closing_spread``: the median ``spread`` across providers
    per game, nulls ignored. Games with no non-null spread are absent.
    ``lines``: one row per (game, provider), as ``cfb_epa.columns.LINES``."""
    return (
        lines.drop_nulls("spread")
        .group_by("game_id")
        .agg(closing_spread=pl.col("spread").median())
        .sort("game_id")
    )


def within_spread(
    df: pl.DataFrame, closing_spread: pl.DataFrame, max_abs_spread: float
) -> pl.DataFrame:
    """Rows of ``df`` whose game has |closing_spread| <= ``max_abs_spread``.
    Games without a closing spread are dropped."""
    close = closing_spread.filter(pl.col("closing_spread").abs() <= max_abs_spread)
    return df.join(close.select("game_id"), on="game_id", how="semi")


def kept_plays(
    plays: pl.DataFrame,
    *,
    population: str = FBS_FBS,
    include_nonreconciling: bool = False,
) -> pl.DataFrame:
    """Headline-filtered rows (garbage time excluded) of one population.
    ``plays``: cfb_states output."""
    return plays.filter(
        (pl.col("game_class") == population)
        & (drop_reason(False, include_nonreconciling) == KEPT)
    )


def first_and_ten_gap(
    kept: pl.DataFrame, nfl: pl.DataFrame, *, n_boot: int, seed: int
) -> pl.DataFrame:
    """1st-and-10 CFB empirical EP minus reweighted NFL ``ep`` per half x yard
    band, by the ``_compare_nfl`` method (NFL reweighted to the CFB cell mix and
    held fixed; CFB CI from the game bootstrap). ``kept``: kept CFB rows;
    ``nfl``: nfl_states rows."""
    keys = list(FIRST_AND_TEN_KEYS)
    first_and_ten = (pl.col("down") == 1) & (pl.col("distance") == 10)
    cfb, nfl = kept.filter(first_and_ten), nfl.filter(first_and_ten)
    boot = game_bootstrap(cfb, keys, ["next_score_points"], n_boot=n_boot, seed=seed)
    weighted = reweight_nfl(cfb, nfl, keys=keys).select(*keys, "n_nfl", "nfl_rw_ep")
    nfl_ep = pl.col("nfl_rw_ep")
    return (
        boot.join(weighted, on=keys, how="left")
        .select(
            *keys,
            pl.col("n").alias("n_cfb"),
            "n_nfl",
            pl.col("mean").alias("cfb_ep"),
            "nfl_rw_ep",
            delta=pl.col("mean") - nfl_ep,
            delta_lo=pl.col("ci_lo") - nfl_ep,
            delta_hi=pl.col("ci_hi") - nfl_ep,
        )
        .sort("half", pl.col("yard_band").cast(pl.Enum(yard_band_order())))
    )


def first_and_ten_gaps(
    plays: pl.DataFrame,
    nfl: pl.DataFrame,
    *,
    n_boot: int = 1000,
    seed: int = 0,
    closing_spread: pl.DataFrame | None = None,
    max_abs_spread: float | None = None,
    nfl_max_abs_spread: float | None = None,
    include_nonreconciling: bool = False,
) -> pl.DataFrame:
    """``first_and_ten_gap`` on FBS-FBS kept plays per era and pooled (``era``).

    ``max_abs_spread`` keeps CFB games with |closing spread| within it (needs
    ``closing_spread``; games without one are dropped). ``nfl_max_abs_spread``
    keeps NFL games with |``spread_line``| within it. ``plays``: cfb_states
    output; ``nfl``: nfl_states output.
    """
    kept = kept_plays(plays, include_nonreconciling=include_nonreconciling)
    if max_abs_spread is not None:
        if closing_spread is None:
            raise ValueError("max_abs_spread needs closing_spread")
        kept = within_spread(kept, closing_spread, max_abs_spread)
    if nfl_max_abs_spread is not None:
        nfl = nfl.filter(pl.col("spread_line").abs() <= nfl_max_abs_spread)
    return pl.concat(
        _tag(
            first_and_ten_gap(
                rows,
                nfl.filter(pl.col("era").is_in(_seasons_era(era))),
                n_boot=n_boot,
                seed=seed,
            ),
            era=era,
        ).select("era", pl.exclude("era"))
        for era, rows in era_slices(kept)
        if not rows.is_empty()
    )


def spread_coverage(kept: pl.DataFrame, closing_spread: pl.DataFrame) -> pl.DataFrame:
    """Per era and pooled: games and plays in ``kept`` and the share of each
    whose game has a closing spread."""
    has = pl.col("game_id").is_in(closing_spread["game_id"].implode())
    return pl.concat(
        rows.select(
            era=pl.lit(era),
            games=pl.col("game_id").n_unique().cast(pl.Int64),
            games_with_spread=pl.col("game_id").filter(has).n_unique().cast(pl.Int64),
            plays=pl.len().cast(pl.Int64),
            plays_with_spread=has.sum().cast(pl.Int64),
        )
        for era, rows in era_slices(kept)
    ).with_columns(
        game_share=pl.col("games_with_spread") / pl.col("games"),
        play_share=pl.col("plays_with_spread") / pl.col("plays"),
    )


def _conference_label(classification: pl.Expr, conference: pl.Expr) -> pl.Expr:
    """ "FCS" for an FCS side, else the side's conference."""
    return (
        pl.when(classification.str.to_lowercase() == "fcs")
        .then(pl.lit("FCS"))
        .otherwise(conference.fill_null("FBS (no conference)"))
    )


def _conference_group(label: pl.Expr) -> pl.Expr:
    """P5, FCS, or G5 (other FBS conferences and FBS Independents)."""
    return (
        pl.when(label.is_in(P5_CONFERENCES))
        .then(pl.lit("P5"))
        .when(label == "FCS")
        .then(label)
        .otherwise(pl.lit("G5"))
    )


def _profile(games: pl.DataFrame, by: str) -> pl.DataFrame:
    lead = [by, "reconciles", "games", "group_share"]
    return (
        games.group_by(by, "reconciles")
        .agg(
            games=pl.len().cast(pl.Int64),
            mean_total_points=pl.col("total_points").mean(),
            spread_share=pl.col("abs_spread").is_not_null().mean(),
            mean_abs_spread=pl.col("abs_spread").mean(),
        )
        .with_columns(group_share=pl.col("games") / pl.col("games").sum().over(by))
        .select(*lead, pl.exclude(lead))
        .sort(by, "reconciles")
    )


def reconcile_profile(
    games: pl.DataFrame,
    reconciled: pl.DataFrame,
    closing_spread: pl.DataFrame | None = None,
) -> dict[str, pl.DataFrame]:
    """Games kept (``game_reconciles`` true) versus excluded (false or null) by
    the reconciliation filter: regular season, FBS-FBS and FBS-FCS.

    ``games``: canonical games (``cfb_epa.columns.GAMES``); ``reconciled``: one
    row per game with ``game_id``, ``game_class``, ``game_reconciles``.
    Returns tables keyed ``season``, ``game_class``, ``conference_pair`` (the
    P5/G5/FCS groups of both sides, sorted and joined by "-") and
    ``conference`` (a game counts once for each distinct conference playing in
    it; an FCS side counts as "FCS"). Each row: the group, ``reconciles``,
    ``games``, ``group_share`` (share of the group's games), ``mean_total_points``
    (official home + away), ``spread_share`` (games with a closing spread) and
    ``mean_abs_spread``. Without ``closing_spread`` the spread columns are 0/null.
    """
    if closing_spread is None:
        closing_spread = pl.DataFrame(
            schema={"game_id": pl.Int64, "closing_spread": pl.Float64}
        )
    side = {
        s: _conference_label(pl.col(f"{s}_classification"), pl.col(f"{s}_conference"))
        for s in ("home", "away")
    }
    status = reconciled.select("game_id", "game_class", "game_reconciles").unique()
    base = (
        games.filter(pl.col("season_type") == "regular")
        .rename({"id": "game_id"})
        .join(status, on="game_id")
        .filter(pl.col("game_class").is_in(POPULATIONS))
        .join(closing_spread, on="game_id", how="left")
        .select(
            "game_id",
            "season",
            "game_class",
            reconciles=pl.col("game_reconciles").fill_null(False),
            total_points=pl.col("home_points") + pl.col("away_points"),
            abs_spread=pl.col("closing_spread").abs(),
            home=side["home"],
            away=side["away"],
        )
        .with_columns(
            conference_pair=pl.concat_list(
                _conference_group(pl.col("home")), _conference_group(pl.col("away"))
            )
            .list.sort()
            .list.join("-")
        )
    )
    conferences = pl.concat(
        base.with_columns(conference=pl.col(s)) for s in ("home", "away")
    ).unique(["game_id", "conference"])
    return {
        "season": _profile(base, "season"),
        "game_class": _profile(base, "game_class"),
        "conference_pair": _profile(base, "conference_pair"),
        "conference": _profile(conferences, "conference"),
    }


# --- Heatmaps --------------------------------------------------------------------


def heatmap_png(gaps: pl.DataFrame, title: str) -> bytes:
    """Delta heatmap PNG: rows down x distance band, columns yard band, panels
    half x (rest of half, last 2:00). Low-n cells are grey; Delta is annotated.
    ``gaps``: one comparison/population/era with BUCKET, delta and low_n."""
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.colors import LinearSegmentedColormap

    cmap = LinearSegmentedColormap.from_list("delta", ["#2166ac", "#efefef", "#b2182b"])
    cmap.set_bad("#ffffff")
    yards, dists = yard_band_order(), distance_band_order()
    rows = [(d, b) for d in range(1, 5) for b in dists]
    scaled = gaps.filter(pl.col("delta").is_not_null() & ~pl.col("low_n"))
    limit = float(scaled["delta"].abs().max() or 0.0) or 1.0
    lookup = {
        (r["down"], r["distance_band"], r["yard_band"], r["half"], r["last_two_min"]): (
            r["delta"],
            r["low_n"],
        )
        for r in gaps.iter_rows(named=True)
    }

    fig, axes = plt.subplots(2, 2, figsize=(18, 16), sharex=True, sharey=True)
    for (i, half), (j, late) in (
        (h, t) for h in enumerate((1, 2)) for t in enumerate((False, True))
    ):
        ax = axes[i][j]
        grid = np.full((len(rows), len(yards)), np.nan)
        for y, (down, band) in enumerate(rows):
            for x, yard in enumerate(yards):
                delta, low = lookup.get((down, band, yard, half, late), (None, None))
                if delta is None:
                    continue
                if not low:
                    grid[y, x] = delta
                else:
                    ax.add_patch(
                        plt.Rectangle(
                            (x - 0.5, y - 0.5),
                            1,
                            1,
                            facecolor="#d9d9d9",
                            edgecolor="#9e9e9e",
                            hatch="//",
                            linewidth=0,
                        )
                    )
                ax.text(
                    x,
                    y,
                    f"{delta:+.2f}",
                    ha="center",
                    va="center",
                    fontsize=6,
                    color="#6b6b6b" if low else "#1a1a1a",
                )
        image = ax.imshow(grid, cmap=cmap, vmin=-limit, vmax=limit, aspect="auto")
        ax.set_title(f"Half {half}, {'last 2:00' if late else 'before last 2:00'}")
        ax.set_xticks(range(len(yards)), yards, rotation=45, fontsize=7)
        ax.set_yticks(range(len(rows)), [f"{d} & {b}" for d, b in rows], fontsize=7)
        for boundary in range(len(dists), len(rows), len(dists)):
            ax.axhline(boundary - 0.5, color="#ffffff", linewidth=2)
    fig.supxlabel("Yards to goal")
    fig.supylabel("Down & distance")
    fig.suptitle(
        f"{title}\n(grey hatched: n below threshold, not colour-scaled; blank: no data)"
    )
    fig.colorbar(image, ax=axes, shrink=0.6, label="Δ (expected points)")
    buffer = io.BytesIO()
    fig.savefig(buffer, format="png", dpi=110)
    plt.close(fig)
    return buffer.getvalue()
