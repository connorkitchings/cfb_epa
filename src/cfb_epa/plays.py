"""Unified play table: dedupe, within-game order, game classes, drives and flags.

Within-game order (``play_seq``), chosen on source-bucket plays 2019 and
2021-2025. Most CFBD play ids are ``game_id`` followed by a 9-digit ESPN suffix
``1 PP MM SS NN``: period PP, (99 - clock minutes), (99 - clock seconds) and a
sub-sequence NN. Ordering by that id is ordering by the feed's own
period/clock/sequence and is more consistent than (drive_number, play_number):
over all six seasons it gives 69 period decreases and 673 same-period clock
increases versus 255 and 1,903 for drive order, because drive numbers are
misassigned in hundreds of games. A game uses id order only when every id has
that format and no regulation play has the unknown-clock code (MMSS = 0000,
which would sort the play to the start of its period). All other games
(negative ids, short un-padded suffixes, mixed formats, unknown clocks) use
(drive_number, play_number); short suffixes were checked and order worse than
drive order. ``play_seq`` is the 1-based rank and ``play_seq_source`` records
the key used.
"""

from dataclasses import dataclass

import polars as pl

from cfb_epa.events import crosscheck_drives, extract_events, points_ledger, reconcile
from cfb_epa.labels import label_next_score

FBS_FBS, FBS_FCS, FCS_FCS, UNKNOWN = "FBS-FBS", "FBS-FCS", "FCS-FCS", "unknown"
EXCLUDED_CLASSES = (FCS_FCS, UNKNOWN)
SEQ_ESPN, SEQ_DRIVE = "espn_id", "drive_play_number"
ESPN_SUFFIX_LEN = 9
PERIOD_SECONDS = 15 * 60
GAME_COLUMNS = (
    "id",
    "season",
    "week",
    "season_type",
    "home_team",
    "away_team",
    "home_classification",
    "away_classification",
    "home_points",
    "away_points",
)


def dedupe_plays(plays: pl.DataFrame) -> tuple[pl.DataFrame, dict[str, int]]:
    """Keep the first row per provider play ``id``; never dedupe on play_number.

    Returns (deduped, stats) with ``dupes_dropped`` (rows removed) and
    ``dupe_ids_conflicting`` (duplicated ids whose rows differ in any column).
    """
    dup = plays.filter(pl.col("id").is_duplicated())
    conflicting = dup.unique().group_by("id").len().filter(pl.col("len") > 1).height
    deduped = plays.unique("id", keep="first", maintain_order=True)
    return deduped, {
        "dupes_dropped": plays.height - deduped.height,
        "dupe_ids_conflicting": conflicting,
    }


PPA_DIFF_TOLERANCE = 1e-9
PPA_OVERLAY_REPORT = pl.Schema(
    {
        "season": pl.Int64,
        "plays": pl.Int64,
        "ppa_api_null": pl.Int64,
        "ppa_api_ne_r2": pl.Int64,
        "api_plays_not_in_r2": pl.Int64,
    }
)


def overlay_api_ppa(
    r2_plays: pl.DataFrame, api_plays: pl.DataFrame
) -> tuple[pl.DataFrame, pl.DataFrame]:
    """Add the CFBD API's current ppa to source-bucket plays, joined on ``id``.

    Both frames need ``id``, ``ppa`` and ``season``. Adds ``ppa_api`` (the API
    value; null when the play is absent from the API or its API ppa is null,
    never filled) and ``ppa_r2_capture`` (the source-bucket ``ppa``); ``ppa``
    itself is unchanged, as are the rows and their order. API rows repeating an
    ``id`` collapse to its non-null value; differing non-null values raise.

    Returns (plays, report), the report per season of ``r2_plays``: ``plays``
    (rows), ``ppa_api_null``, ``ppa_api_ne_r2`` (both non-null and differing by
    more than PPA_DIFF_TOLERANCE, so float round-trips are not counted) and
    ``api_plays_not_in_r2`` (distinct API ids absent from ``r2_plays``).
    """
    values = pl.col("ppa").drop_nulls()
    api = api_plays.group_by("id").agg(
        values.first().alias("ppa_api"),
        values.n_unique().alias("_values"),
        pl.col("season").first(),
    )
    conflicting = api.filter(pl.col("_values") > 1)["id"]
    if conflicting.len():
        raise ValueError(
            f"{conflicting.len()} play id(s) with conflicting API ppa, e.g. "
            f"{conflicting.sort().head(5).to_list()}"
        )
    plays = r2_plays.join(
        api.select("id", "ppa_api"), on="id", how="left", maintain_order="left"
    ).with_columns(ppa_r2_capture=pl.col("ppa"))
    differs = (pl.col("ppa_api") - pl.col("ppa")).abs() > PPA_DIFF_TOLERANCE
    report = (
        plays.group_by("season")
        .agg(
            pl.len().alias("plays"),
            pl.col("ppa_api").is_null().sum().alias("ppa_api_null"),
            differs.fill_null(False).sum().alias("ppa_api_ne_r2"),
        )
        .join(
            api.join(r2_plays, on="id", how="anti")
            .group_by("season")
            .len("api_plays_not_in_r2"),
            on="season",
            how="left",
        )
        .with_columns(pl.col("api_plays_not_in_r2").fill_null(0))
        .select(pl.col(n).cast(t) for n, t in PPA_OVERLAY_REPORT.items())
        .sort("season")
    )
    return plays, report


def add_play_seq(plays: pl.DataFrame) -> pl.DataFrame:
    """Add ``play_seq`` (1-based within game) and ``play_seq_source``."""
    ids, game = pl.col("id").cast(pl.String), pl.col("game_id").cast(pl.String)
    suffix = ids.str.slice(game.str.len_chars())
    espn = ids.str.starts_with(game) & (suffix.str.len_chars() == ESPN_SUFFIX_LEN)
    unknown_clock = (suffix.str.slice(3, 4) == "0000") & (pl.col("period") <= 4)
    source = (
        pl.when((espn.all() & ~unknown_clock.any()).over("game_id"))
        .then(pl.lit(SEQ_ESPN))
        .otherwise(pl.lit(SEQ_DRIVE))
    )
    espn_key = pl.when(pl.col("play_seq_source") == SEQ_ESPN).then(pl.col("id"))
    ordered = plays.with_columns(play_seq_source=source).sort(
        "game_id", espn_key, "drive_number", "play_number", "id", nulls_last=True
    )
    return ordered.with_columns(
        play_seq=pl.int_range(1, pl.len() + 1, dtype=pl.Int64).over("game_id")
    )


def game_class(home: pl.Expr, away: pl.Expr) -> pl.Expr:
    """FBS-FBS, FBS-FCS (either side), FCS-FCS, else (null/other levels) unknown."""
    pair = pl.concat_list(home.str.to_lowercase(), away.str.to_lowercase()).list.sort()
    return (
        pl.when(pair == ["fbs", "fbs"])
        .then(pl.lit(FBS_FBS))
        .when(pair == ["fbs", "fcs"])
        .then(pl.lit(FBS_FCS))
        .when(pair == ["fcs", "fcs"])
        .then(pl.lit(FCS_FCS))
        .otherwise(pl.lit(UNKNOWN))
    )


def flag_stale_period(plays: pl.DataFrame) -> pl.Series:
    """Rows carrying the previous quarter's period label under a fresh clock.

    Within a game in play_seq order, a "label run" is a stretch of consecutive
    plays with the same period label. A stale run starts at a play whose clock
    reads 15:00 after the clock had already run down within the same label run
    (the prior play's clock is below 15:00 and below an earlier clock in the
    run). That play and every later play in the label run are flagged; the flag
    ends when the period label changes. Requires play_seq.
    """
    clock = pl.col("clock_minutes") * 60 + pl.col("clock_seconds")
    new_label = (pl.col("period") != pl.col("period").shift()).fill_null(True)
    run = ["game_id", "_run"]
    prev_clock = clock.shift().over(run)
    start = (
        (clock == PERIOD_SECONDS)
        & (prev_clock < PERIOD_SECONDS)
        & (clock.cum_max().shift().over(run) > prev_clock)
    ).fill_null(False)
    flagged = (
        plays.with_row_index("_row")
        .sort("game_id", "play_seq")
        .with_columns(_run=new_label.cum_sum().over("game_id"))
        .with_columns(flag=start.cum_max().over(run))
        .sort("_row")
    )
    return flagged["flag"].alias("flag_stale_period")


def garbage_time(df: pl.DataFrame, q3_lead: int = 35, q4_lead: int = 27) -> pl.Series:
    """True where the absolute score margin is at least ``q3_lead`` in the 3rd
    quarter or at least ``q4_lead`` in the 4th. Uses the row's running
    ``offense_score`` and ``defense_score`` as served; on CFBD scoring rows these
    already include the play's own points. Overtime and the first half are never
    garbage time."""
    margin = (pl.col("offense_score") - pl.col("defense_score")).abs()
    flag = ((pl.col("period") == 3) & (margin >= q3_lead)) | (
        (pl.col("period") == 4) & (margin >= q4_lead)
    )
    return df.select(flag.fill_null(False).alias("flag_garbage_time")).to_series()


RETURN_PLAY_TYPES = (
    "Punt Return",
    "Kickoff Return (Offense)",
    "Punt Return Touchdown",
    "Kickoff Return Touchdown",
)


def play_type_audit(plays: pl.DataFrame) -> pl.DataFrame:
    """play_type x (offense == drive offense) counts.

    ``is_return_type`` marks punt and kickoff return rows, whose listed offense
    is the returning team; comparing their split with the drive offense shows
    how often a return is filed as the drive team's offensive play. Plays without
    a drive have ``matches_drive_offense`` null.
    """
    return (
        plays.group_by(
            "play_type",
            (pl.col("offense") == pl.col("drive_offense")).alias(
                "matches_drive_offense"
            ),
        )
        .len("plays")
        .with_columns(is_return_type=pl.col("play_type").is_in(RETURN_PLAY_TYPES))
        .sort("play_type", "matches_drive_offense")
    )


@dataclass(frozen=True)
class BuildResult:
    table: pl.DataFrame
    events: pl.DataFrame
    unmapped: pl.DataFrame
    reconciliation: pl.DataFrame
    drive_check: pl.DataFrame
    audit: pl.DataFrame
    dq: pl.DataFrame


def _dedupe_by_season(plays: pl.DataFrame) -> tuple[pl.DataFrame, pl.DataFrame]:
    frames, stats = [], []
    for (season,), part in plays.partition_by("season", as_dict=True).items():
        deduped, counts = dedupe_plays(part)
        frames.append(deduped)
        stats.append({"season": season, "raw_rows": part.height, **counts})
    return pl.concat(frames), pl.DataFrame(stats)


def _labels(table: pl.DataFrame, events: pl.DataFrame) -> pl.DataFrame:
    plays = table.select(
        "game_id",
        pl.col("id").alias("play_id"),
        "period",
        "play_seq",
        "offense",
        "defense",
    )
    return label_next_score(plays, events).select(
        "play_id", "half", "next_score_class", "next_score_points"
    )


def build(
    plays: pl.DataFrame, games: pl.DataFrame, drives: pl.DataFrame
) -> BuildResult:
    """Build the play table and its data-quality outputs.

    ``plays``: canonical PLAYS plus ``season`` (the load year). ``games``: at
    least GAME_COLUMNS. ``drives``: canonical DRIVES. Plays in games classed
    FCS-FCS or unknown (including plays with no games row) are dropped from the
    table and counted; every other row is kept and flagged.
    """
    plays, dupe_stats = _dedupe_by_season(plays)
    games = games.select(GAME_COLUMNS).with_columns(
        game_class=game_class(
            pl.col("home_classification"), pl.col("away_classification")
        ),
        is_regular_season=pl.col("season_type") == "regular",
    )
    plays = plays.join(
        games.select("id", "week", "season_type", "is_regular_season", "game_class"),
        left_on="game_id",
        right_on="id",
        how="left",
    ).with_columns(pl.col("game_class").fill_null(UNKNOWN))
    pre_filter = plays.group_by("season").agg(
        pl.struct("game_id", "drive_id", "play_number")
        .is_duplicated()
        .sum()
        .alias("play_number_collisions_in_drive"),
        *(
            pl.col("game_id")
            .filter(pl.col("game_class") == c)
            .n_unique()
            .alias(f"games_{c.lower().replace('-', '_')}")
            for c in (FBS_FBS, FBS_FCS, FCS_FCS, UNKNOWN)
        ),
        pl.col("game_class")
        .is_in(EXCLUDED_CLASSES)
        .sum()
        .alias("plays_in_excluded_games"),
    )

    drive_cols = drives.select(
        pl.col("id").alias("drive_id"),
        pl.col("offense").alias("drive_offense"),
        "drive_result",
        pl.lit(True).alias("_drive"),
    )
    table = (
        add_play_seq(plays.filter(~pl.col("game_class").is_in(EXCLUDED_CLASSES)))
        .join(drive_cols, on="drive_id", how="left")
        .with_columns(flag_missing_drive=pl.col("_drive").is_null())
        .drop("_drive")
        .sort("game_id", "play_seq")
    )
    table = table.with_columns(flag_stale_period(table), garbage_time(table))

    events, unmapped = extract_events(table)
    kept_games = games.join(
        table.select(pl.col("game_id").alias("id")).unique(), on="id"
    )
    reconciliation = reconcile(points_ledger(table, events), kept_games)
    drive_check = crosscheck_drives(events, drives)
    table = (
        table.with_columns(
            flag_unmapped_scoring=pl.col("id").is_in(unmapped["id"].implode())
        )
        .join(
            reconciliation.select("game_id", "game_reconciles"),
            on="game_id",
            how="left",
        )
        .join(_labels(table, events), left_on="id", right_on="play_id", how="left")
        .sort("game_id", "play_seq")
    )
    dq = _dq_report(
        table, dupe_stats, pre_filter, unmapped, reconciliation, drive_check
    )
    return BuildResult(
        table, events, unmapped, reconciliation, drive_check, play_type_audit(table), dq
    )


def _dq_report(
    table: pl.DataFrame,
    dupe_stats: pl.DataFrame,
    pre_filter: pl.DataFrame,
    unmapped: pl.DataFrame,
    reconciliation: pl.DataFrame,
    drive_check: pl.DataFrame,
) -> pl.DataFrame:
    season_of = table.select("game_id", "season").unique()
    per_season = [
        dupe_stats,
        pre_filter,
        table.group_by("season").agg(
            pl.len().alias("rows"),
            pl.col("game_id")
            .filter(pl.col("play_seq_source") == SEQ_DRIVE)
            .n_unique()
            .alias("play_seq_fallback_games"),
            pl.col("flag_stale_period").sum().alias("stale_period_flagged"),
            pl.col("flag_garbage_time").sum().alias("garbage_time_flagged"),
            pl.col("flag_missing_drive").sum().alias("missing_drive_plays"),
        ),
        unmapped.join(season_of, on="game_id")
        .group_by("season")
        .len("unmapped_scoring_plays"),
        drive_check.join(season_of, on="game_id")
        .group_by("season")
        .agg(
            pl.len().alias("events"),
            (pl.col("status") != "no_drive").sum().alias("events_checked_vs_drive"),
            pl.col("status")
            .is_in(["drive_not_scoring", "kind_differs", "team_differs"])
            .sum()
            .alias("event_drive_disagreements"),
        ),
        reconciliation.join(season_of, on="game_id")
        .group_by("season")
        .agg(
            pl.col("game_reconciles").sum().alias("games_reconciled"),
            pl.len().alias("games_total"),
        ),
    ]
    out = per_season[0]
    for frame in per_season[1:]:
        out = out.join(frame, on="season", how="left")
    return (
        out.with_columns(pl.exclude("season").fill_null(0).cast(pl.Int64))
        .with_columns(reconcile_rate=pl.col("games_reconciled") / pl.col("games_total"))
        .sort("season")
    )
