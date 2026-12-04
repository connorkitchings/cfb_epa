"""Scoring events, try (PAT / two-point) results and final-score reconciliation.

Scoring events come from an explicit play_type map; the scoring team is never
inferred from running-score changes (CFBD running scores sometimes go down).
Scoring rows whose play_type is outside the map (e.g. 2025 TDs typed "Rush") go
through a second, text-based layer: the PAT kicker named in the row, else exactly
one of TEXT_RULES. Rows neither layer resolves stay unmapped.

Attribution, verified on the source-bucket plays (2019, 2021-2025): on every
return / blocked-kick touchdown CFBD lists the *kicking or turning-over* team as
the play's offense, so the scoring team is the play's defense. On kickoff and
punt return TDs the next kickoff is made by the play's defense (the scorer), and
play_text names the returner from the defense. A safety is scored by the play's
defense.

Try plays (extra points, two-point tries, defensive two-point returns) are not
next-score events. Their results are read from play_text, either embedded in the
touchdown row ("(Name KICK)", "(Two-Point Conversion failed)", "kick attempt
good") or from a separate try row, and only feed the final-score reconciliation.
"""

from dataclasses import dataclass

import polars as pl

from cfb_epa.labels import FG, SAFETY, TD

OFFENSE, DEFENSE = "offense", "defense"

SCORING_PLAY_TYPES: dict[str, tuple[str, str]] = {
    # play_type: (scoring side relative to the play's offense, kind)
    "Passing Touchdown": (OFFENSE, TD),
    "Rushing Touchdown": (OFFENSE, TD),
    "Field Goal Good": (OFFENSE, FG),
    "Interception Return Touchdown": (DEFENSE, TD),
    "Fumble Return Touchdown": (DEFENSE, TD),
    "Kickoff Return Touchdown": (DEFENSE, TD),
    "Punt Return Touchdown": (DEFENSE, TD),
    "Blocked Punt Touchdown": (DEFENSE, TD),
    "Blocked Field Goal Touchdown": (DEFENSE, TD),
    "Missed Field Goal Return Touchdown": (DEFENSE, TD),
    "Safety": (DEFENSE, SAFETY),
}
"""Every scoring play_type seen in the source bucket, plus none invented."""

TRY_PLAY_TYPES = frozenset(
    {
        "Two Point Pass",
        "Two Point Rush",
        "Defensive 2pt Conversion",
        "Extra Point Good",
        "Extra Point Missed",
    }
)
"""play_types that are always a try, never a next-score event."""

TYPE_MAP, TEXT = "type_map", "text"
"""Values of the event ``attribution`` column: which layer produced the event."""


@dataclass(frozen=True)
class TextRule:
    """Second attribution layer, for ``scoring == True`` rows whose play_type is
    not in SCORING_PLAY_TYPES. A rule matches when the play_type is in
    ``play_types``, the lower-cased play_text matches ``requires`` and does not
    match ``forbids``. A row is attributed only when exactly one rule matches."""

    name: str
    play_types: frozenset[str]
    requires: str
    forbids: str
    side: str
    kind: str


_TD_TEXT = r"\btd\b|touchdown"
# A PAT or two-point try written into the row: a touchdown was scored on it.
_TRY_TEXT = r"\bkick\)|\bpat\b|two-point|kick attempt"
_SAFETY_TEXT = r"\bsafety\b"
# A change of possession (or a nullified play) inside the row: the scorer is no
# longer the side the play_type implies, so the offense rules must not fire.
_TURNOVER_TEXT = r"fumble|intercept|muff|blocked|punt|kickoff|recovered|no play"
_KICK_TYPES = frozenset(
    {"Punt", "Punt Return", "Kickoff", "Blocked Punt", "Blocked Field Goal"}
)
_SCRIMMAGE_TYPES = frozenset({"Rush", "Pass Reception", "Pass Completion"})

TEXT_RULES: tuple[TextRule, ...] = (
    # Punt / kickoff / blocked-kick return TD. CFBD lists the kicking team as
    # offense on kick plays, so the returner is the defense. A muff or fumble
    # can hand the ball back to the kicking team, and a penalty in the row
    # ("for a TD SMU Penalty, Offensive Holding") can wipe the score out, so
    # those rows stay unmapped.
    TextRule(
        "kick_return_td",
        _KICK_TYPES,
        _TD_TEXT,
        rf"fumble|muff|recovered|penalty|{_SAFETY_TEXT}",
        DEFENSE,
        TD,
    ),
    # Punt (blocked or not) ending in the kicking team's end zone: safety for
    # the defense. A return in the row could mean the returner was downed in
    # his own end zone (safety for the kicking team), so those stay unmapped.
    TextRule(
        "punt_safety",
        frozenset({"Punt", "Blocked Punt"}),
        _SAFETY_TEXT,
        rf"{_TD_TEXT}|return",
        DEFENSE,
        SAFETY,
    ),
    # Pick six; a second turnover (fumble on the return) stays unmapped.
    TextRule(
        "interception_td",
        frozenset({"Interception", "Pass Interception Return", "Uncategorized"}),
        rf"intercept.*({_TD_TEXT})",
        r"fumble",
        DEFENSE,
        TD,
    ),
    # Fumble recovered and scored by the opponent, typed as such. Older feed
    # rows often omit "TD" ("return for 57 yds, (K KICK)"), so a try counts.
    TextRule(
        "fumble_recovery_opponent_td",
        frozenset({"Fumble Recovery (Opponent)"}),
        rf"{_TD_TEXT}|{_TRY_TEXT}",
        r"intercept",
        DEFENSE,
        TD,
    ),
    # Plain offensive TD (2025 feed types most TDs "Rush" / "Pass Reception").
    TextRule(
        "scrimmage_td",
        _SCRIMMAGE_TYPES,
        _TD_TEXT,
        rf"{_TURNOVER_TEXT}|{_SAFETY_TEXT}",
        OFFENSE,
        TD,
    ),
    # Ball carrier downed / holding in his own end zone: safety for the
    # defense, including after an own fumble recovered there. An interception
    # or return in the row could put the safety on the other side.
    TextRule(
        "scrimmage_safety",
        _SCRIMMAGE_TYPES | {"Sack", "Pass Incompletion"},
        _SAFETY_TEXT,
        rf"{_TD_TEXT}|intercept|return|no play",
        DEFENSE,
        SAFETY,
    ),
    # Made field goal filed under a non-kick type (or appended to a rush row).
    TextRule(
        "field_goal_good",
        frozenset({"Uncategorized", "placeholder", "End of Game", "Rush"}),
        r"\bfg good|field goal (is )?good|yd field goal\s*$",
        r"miss|block|no good",
        OFFENSE,
        FG,
    ),
)

# PAT kicker named in a touchdown row, lower-cased: "(Will Reichard KICK)",
# "(Tim Horn Kick)", "(Ben Freehill PAT failed)", "#40 S.Renfroe kick attempt".
_PAT_KICKER = r"\(([a-z.' -]+?) (?:kick|pat\b[^)]*)\)|#\d+ ([a-z.' -]+?) kick attempt"
_ROSTER_PLAY_TYPES = ("Passing Touchdown", "Rushing Touchdown")
"""Type-map offensive TDs, whose PAT kicker is known to kick for the offense."""

EVENT_POINTS = {TD: 6, FG: 3, SAFETY: 2}

XP_GOOD, XP_MISS = "XP_GOOD", "XP_MISS"
TWO_GOOD, TWO_FAIL, DEF_TWO = "TWO_GOOD", "TWO_FAIL", "DEF_TWO"
TRY_POINTS: dict[str, tuple[str, int]] = {
    # try result: (side relative to the touchdown team, points)
    XP_GOOD: (OFFENSE, 1),
    TWO_GOOD: (OFFENSE, 2),
    DEF_TWO: (DEFENSE, 2),
}

# A whole row that is a try (not a TD with an embedded try), in either feed:
# "A.Felkins extra point is good.", "TWO-POINT CONVERSION ATTEMPT. ...",
# "Michael Carter two-point rush attempt failed", "... defensive PAT conversion".
_TRY_ROW = (
    r"extra point is |two-point conversion attempt\.|two-point (pass|rush) attempt"
    r"|defensive pat|return for defensive|conversion is no good"
)
# Ordered most specific first; the first matching pattern wins.
_TRY_PATTERNS: tuple[tuple[str, str], ...] = (
    (
        DEF_TWO,
        r"defensive pat|defensive two-point|defensive 2pt|return for defensive"
        r"|defensive conversion recovery succeeds",
    ),
    (
        TWO_FAIL,
        r"two-point[^()]*?(failed|fails|no good)|conversion (failed|is no good)"
        r"|two-point (pass|rush) attempt failed",
    ),
    (
        TWO_GOOD,
        r"for two-point conversion|two-point conversion\)|two-point attempt succeeds"
        r"|two-point conversion \w+ attempt good|(pass|rush) attempt successful",
    ),
    (
        XP_MISS,
        r"pat (missed|blocked|failed)|kick attempt (failed|blocked|missed|no good)"
        r"|extra point is (no good|blocked)|kick\) (missed|blocked|no good)",
    ),
    (XP_GOOD, r"\bkick\)|kick attempt (is )?good|extra point is good|\bpat good"),
)

EVENT_SCHEMA = pl.Schema(
    {
        "game_id": pl.Int64,
        "play_id": pl.Int64,
        "drive_id": pl.Int64,
        "period": pl.Int64,
        "play_seq": pl.Int64,
        "play_type": pl.String,
        "scoring_team": pl.String,
        "kind": pl.String,
        "side": pl.String,
        "try_result": pl.String,
        "attribution": pl.String,
    }
)
EVENT_PLAY_COLUMNS = (
    "id",
    "game_id",
    "drive_id",
    "period",
    "play_seq",
    "offense",
    "defense",
    "play_type",
    "play_text",
    "scoring",
)


def try_result(text: pl.Expr) -> pl.Expr:
    """Try outcome parsed from play_text (one of TRY_POINTS keys, XP_MISS,
    TWO_FAIL) or null when the text describes no try."""
    lowered = text.str.to_lowercase()
    expr = pl.lit(None, dtype=pl.String)
    for result, pattern in reversed(_TRY_PATTERNS):
        expr = (
            pl.when(lowered.str.contains(pattern)).then(pl.lit(result)).otherwise(expr)
        )
    return expr


def is_try_row(play_type: pl.Expr, text: pl.Expr) -> pl.Expr:
    """True for rows that are a try on their own (never a next-score event)."""
    return play_type.is_in(list(TRY_PLAY_TYPES)) | text.str.to_lowercase().str.contains(
        _TRY_ROW
    ).fill_null(False)


def text_rule(play_type: pl.Expr, text: pl.Expr) -> pl.Expr:
    """Name of the single TEXT_RULES rule matching the row, or null when none or
    more than one matches (ambiguous rows are never guessed)."""
    lowered = text.str.to_lowercase().fill_null("")
    matches = [
        (
            play_type.is_in(list(rule.play_types))
            & lowered.str.contains(rule.requires)
            & ~lowered.str.contains(rule.forbids)
        ).fill_null(False)
        for rule in TEXT_RULES
    ]
    name = pl.lit(None, dtype=pl.String)
    for rule, match in zip(TEXT_RULES, matches, strict=True):
        name = pl.when(match).then(pl.lit(rule.name)).otherwise(name)
    return pl.when(pl.sum_horizontal(matches) == 1).then(name)


def pat_kicker(text: pl.Expr) -> pl.Expr:
    """Lower-cased name of the PAT kicker in play_text, or null."""
    groups = text.str.to_lowercase().str.extract_groups(_PAT_KICKER)
    return pl.coalesce(
        groups.struct.field("1"), groups.struct.field("2")
    ).str.strip_chars()


def kicker_teams(plays: pl.DataFrame) -> pl.DataFrame:
    """(game_id, kicker, kicker_team): PAT kickers seen after type-map offensive
    TDs (Passing/Rushing Touchdown) of exactly one team in the game."""
    return (
        plays.filter(pl.col("play_type").is_in(_ROSTER_PLAY_TYPES))
        .select(
            "game_id",
            pat_kicker(pl.col("play_text")).alias("kicker"),
            pl.col("offense").alias("kicker_team"),
        )
        .drop_nulls()
        .unique()
        .filter(pl.len().over("game_id", "kicker") == 1)
    )


def _side_team(side: pl.Expr) -> pl.Expr:
    return pl.when(side == OFFENSE).then(pl.col("offense")).otherwise(pl.col("defense"))


def extract_events(plays: pl.DataFrame) -> tuple[pl.DataFrame, pl.DataFrame]:
    """Return (events, unmapped) from plays that already carry ``play_seq``.

    events: one row per scoring play (EVENT_SCHEMA), try rows excluded. Rows
    whose play_type is in SCORING_PLAY_TYPES are events as typed (``attribution``
    = "type_map"). Other ``scoring == True`` rows are events by text
    (``attribution`` = "text"): a touchdown by the team of the PAT kicker the row
    names, when kicker_teams() knows that kicker in the game and no rule says the
    row is a field goal or safety; otherwise the single matching TEXT_RULES rule.
    unmapped: plays with ``scoring == True`` that are neither of those nor a try
    row. They are returned for counting and reporting rather than raised; their
    games usually fail reconciliation and are excluded downstream.
    Raises ValueError if two events share a game_id/play_seq.
    """
    rules = {rule.name: rule for rule in TEXT_RULES}
    sides = {k: v[0] for k, v in SCORING_PLAY_TYPES.items()}
    sides |= {name: rule.side for name, rule in rules.items()}
    kinds = {k: v[1] for k, v in SCORING_PLAY_TYPES.items()}
    kinds |= {name: rule.kind for name, rule in rules.items()}
    mapped = pl.col("play_type").is_in(list(SCORING_PLAY_TYPES))
    by_text = pl.col("scoring").fill_null(False) & ~mapped
    # Key into sides/kinds: the play_type, or the matching text rule's name.
    key_side = pl.col("_key").replace_strict(sides, default=None)
    key_kind = pl.col("_key").replace_strict(kinds, default=None)
    kicker_side = (
        pl.when(pl.col("kicker_team") == pl.col("offense"))
        .then(pl.lit(OFFENSE))
        .when(pl.col("kicker_team") == pl.col("defense"))
        .then(pl.lit(DEFENSE))
    )
    by_kicker = (
        by_text & kicker_side.is_not_null() & (key_kind.is_null() | (key_kind == TD))
    )
    tagged = (
        plays.select(EVENT_PLAY_COLUMNS)
        .with_columns(kicker=pat_kicker(pl.col("play_text")))
        .join(
            kicker_teams(plays),
            on=["game_id", "kicker"],
            how="left",
            maintain_order="left",
        )
        .with_columns(
            is_try=is_try_row(pl.col("play_type"), pl.col("play_text")),
            _key=pl.when(mapped)
            .then(pl.col("play_type"))
            .when(by_text)
            .then(text_rule(pl.col("play_type"), pl.col("play_text"))),
        )
        .with_columns(
            attribution=pl.when(mapped)
            .then(pl.lit(TYPE_MAP))
            .when(by_kicker | pl.col("_key").is_not_null())
            .then(pl.lit(TEXT)),
            kind=pl.when(by_kicker).then(pl.lit(TD)).otherwise(key_kind),
            side=pl.when(by_kicker).then(kicker_side).otherwise(key_side),
        )
        .with_columns(scoring_team=_side_team(pl.col("side")))
    )
    events = (
        tagged.filter(pl.col("attribution").is_not_null() & ~pl.col("is_try"))
        .select(
            "game_id",
            pl.col("id").alias("play_id"),
            "drive_id",
            "period",
            "play_seq",
            "play_type",
            "scoring_team",
            "kind",
            "side",
            pl.when(pl.col("kind") == TD)
            .then(try_result(pl.col("play_text")))
            .alias("try_result"),
            "attribution",
        )
        .cast(dict(EVENT_SCHEMA))
        .sort("game_id", "play_seq")
    )
    if events.select("game_id", "play_seq").is_duplicated().any():
        raise ValueError("more than one scoring event at the same game_id/play_seq")
    unmapped = tagged.filter(
        pl.col("scoring").fill_null(False)
        & pl.col("attribution").is_null()
        & ~pl.col("is_try")
    ).select(EVENT_PLAY_COLUMNS)
    return events, unmapped


def points_ledger(plays: pl.DataFrame, events: pl.DataFrame) -> pl.DataFrame:
    """Every point in each game: (game_id, team, points, source).

    Sources: the events themselves (TD 6, FG 3, safety 2), try results embedded in
    touchdown rows (credited relative to the TD team) and separate try rows
    (credited relative to the try row's offense). Overtime is included.
    """
    try_side = {k: v[0] for k, v in TRY_POINTS.items()}
    try_pts = {k: v[1] for k, v in TRY_POINTS.items()}
    scored = events.select(
        "game_id",
        pl.col("scoring_team").alias("team"),
        pl.col("kind")
        .replace_strict(EVENT_POINTS, return_dtype=pl.Int64)
        .alias("points"),
        pl.lit("event").alias("source"),
    )
    teams = plays.select("game_id", "id", "offense", "defense").unique("id")
    embedded = (
        events.filter(pl.col("try_result").is_in(list(TRY_POINTS)))
        .join(teams, left_on="play_id", right_on="id")
        .select(
            "game_id",
            pl.when(pl.col("try_result").replace_strict(try_side) == OFFENSE)
            .then(pl.col("scoring_team"))
            .when(pl.col("scoring_team") == pl.col("offense"))
            .then(pl.col("defense"))
            .otherwise(pl.col("offense"))
            .alias("team"),
            pl.col("try_result")
            .replace_strict(try_pts, return_dtype=pl.Int64)
            .alias("points"),
            pl.lit("embedded_try").alias("source"),
        )
    )
    rows = (
        plays.filter(is_try_row(pl.col("play_type"), pl.col("play_text")))
        .with_columns(
            result=pl.when(pl.col("play_type") == "Defensive 2pt Conversion")
            .then(pl.lit(DEF_TWO))
            .otherwise(try_result(pl.col("play_text")))
        )
        .filter(pl.col("result").is_in(list(TRY_POINTS)))
        .select(
            "game_id",
            _side_team(pl.col("result").replace_strict(try_side)).alias("team"),
            pl.col("result")
            .replace_strict(try_pts, return_dtype=pl.Int64)
            .alias("points"),
            pl.lit("try_row").alias("source"),
        )
    )
    return pl.concat([scored, embedded, rows])


def reconcile(ledger: pl.DataFrame, games: pl.DataFrame) -> pl.DataFrame:
    """Per game: points rebuilt from the ledger vs games home/away_points.

    ``game_reconciles`` is True only when both teams' totals match exactly; a game
    with unknown official points never reconciles.
    """
    totals = ledger.group_by("game_id", "team").agg(pl.col("points").sum())

    def side(team_col: str, name: str) -> pl.DataFrame:
        return totals.rename({"team": team_col, "points": name})

    out = (
        games.select("id", "home_team", "away_team", "home_points", "away_points")
        .rename({"id": "game_id"})
        .join(
            side("home_team", "home_points_events"),
            on=["game_id", "home_team"],
            how="left",
        )
        .join(
            side("away_team", "away_points_events"),
            on=["game_id", "away_team"],
            how="left",
        )
        .with_columns(pl.col("home_points_events", "away_points_events").fill_null(0))
    )
    return out.with_columns(
        game_reconciles=(
            (pl.col("home_points") == pl.col("home_points_events"))
            & (pl.col("away_points") == pl.col("away_points_events"))
        ).fill_null(False)
    )


def drive_result_score(result: pl.Expr) -> tuple[pl.Expr, pl.Expr]:
    """(kind, side relative to the drive offense) implied by a CFBD drive_result;
    both null for non-scoring results. "TD"/"PASSING TD"/"RUSHING TD" are offense
    touchdowns; any other "... TD" (INT TD, PUNT TD, BLOCKED FG TD, ...) is a
    defensive/return touchdown. "MISSED FG"/"BLOCKED FG" score nothing."""
    upper = result.str.to_uppercase()
    is_td = upper.str.contains(r"\bTD\b|TOUCHDOWN")
    is_sf = upper.str.contains(r"\bSF\b|SAFETY")
    is_fg = upper.str.contains(r"\bFG\b|FIELD GOAL") & ~upper.str.contains(
        r"MISSED|BLOCKED|NO GOOD"
    )
    kind = (
        pl.when(is_td)
        .then(pl.lit(TD))
        .when(is_sf)
        .then(pl.lit(SAFETY))
        .when(is_fg)
        .then(pl.lit(FG))
    )
    side = (
        pl.when(is_td & upper.is_in(["TD", "PASSING TD", "RUSHING TD"]))
        .then(pl.lit(OFFENSE))
        .when(is_td | is_sf)
        .then(pl.lit(DEFENSE))
        .when(is_fg)
        .then(pl.lit(OFFENSE))
    )
    return kind, side


def crosscheck_drives(events: pl.DataFrame, drives: pl.DataFrame) -> pl.DataFrame:
    """Compare each event with its drive's result (canonical DRIVES columns).

    Returns one row per event with ``drive_kind``, ``drive_scoring_team`` and a
    ``status``: ``agree``, ``no_drive`` (drive missing), ``drive_not_scoring``,
    ``kind_differs`` or ``team_differs``.
    """
    kind, side = drive_result_score(pl.col("drive_result"))
    drive_scores = drives.select(
        pl.col("id").alias("drive_id"),
        kind.alias("drive_kind"),
        pl.when(side == OFFENSE)
        .then(pl.col("offense"))
        .when(side == DEFENSE)
        .then(pl.col("defense"))
        .alias("drive_scoring_team"),
        pl.lit(True).alias("_has_drive"),
    )
    joined = events.join(drive_scores, on="drive_id", how="left")
    status = (
        pl.when(pl.col("_has_drive").is_null())
        .then(pl.lit("no_drive"))
        .when(pl.col("drive_kind").is_null())
        .then(pl.lit("drive_not_scoring"))
        .when(pl.col("drive_kind") != pl.col("kind"))
        .then(pl.lit("kind_differs"))
        .when(pl.col("drive_scoring_team") != pl.col("scoring_team"))
        .then(pl.lit("team_differs"))
        .otherwise(pl.lit("agree"))
    )
    return joined.with_columns(status=status).drop("_has_drive")
