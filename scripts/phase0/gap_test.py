"""Phase 0 empirical gap test: CFB empirical EP versus nflfastR, CFBD and cfbfastR.

Reads from the project bucket (never fetches; exits 1 listing any missing key):
  - derived/plays/v0/year=YYYY/part.parquet (scripts/phase0/build_plays.py)
  - external/nflverse/pbp/play_by_play_YYYY.parquet and
    external/cfbfastr/pbp/play_by_play_YYYY.parquet
    (scripts/phase0/fetch_external.py)
for 2015-2019 and 2021-2025. Writes (unless --dry-run) under derived/gap/v0/:
bucket_ep, gaps_ranked, drift, filters, coverage and first_and_ten parquet files plus
fig/*.png delta heatmaps, and prints a markdown summary. Method notes are in
the ``cfb_epa.gap`` module docstring.

--sensitivity runs the sensitivity checks instead and writes only under
derived/gap/v0/sensitivity/ (tables plus summary.md). It also reads betting
lines (CFBD cache raw/cfbd/lines/ for 2015-2018; the read-only source bucket's
raw/betting_lines/ CSVs for 2019 and 2021-2025) and the CFBD games cache.

Run from the repo root as a module:
  uv run python -m scripts.phase0.gap_test [--dry-run] [--bootstrap 1000]
  uv run python -m scripts.phase0.gap_test --sensitivity [--dry-run]
"""

import argparse
import io
import sys

import polars as pl

from cfb_epa import gap
from cfb_epa.cfbd import cache_key
from cfb_epa.columns import API_GAMES, R2_LINES, api_lines_to_canonical, to_canonical
from cfb_epa.config import MissingEnvVar, load_settings
from cfb_epa.plays import FBS_FBS
from cfb_epa.storage import ProjectStore, SourceStore
from scripts.phase0.build_plays import table_key
from scripts.phase0.fetch_cfbd import LINES_YEARS, build_requests, lines_requests
from scripts.phase0.fetch_external import planned_downloads

PREFIX = "derived/gap/v0"
SENSITIVITY_PREFIX = f"{PREFIX}/sensitivity"
PLAYS_SCRIPT = "scripts/phase0/build_plays.py"
FETCH_SCRIPT = "scripts/phase0/fetch_external.py"
CFBD_SCRIPT = "scripts/phase0/fetch_cfbd.py"
NFL_PREFIX, CFBFASTR_PREFIX = "external/nflverse/pbp/", "external/cfbfastr/pbp/"
SOURCE_LINES_PREFIX = "raw/betting_lines/"
YEARS = tuple(year for years in gap.ERAS.values() for year in years)
SOURCE_LINE_YEARS = tuple(year for year in YEARS if year not in LINES_YEARS)
SPREAD_LIMIT = 7.0
SPREAD_VARIANTS = {
    # name: (CFB |closing spread| limit, NFL |spread_line| limit)
    "all_games": (None, None),
    "cfb_spread_le_7": (SPREAD_LIMIT, None),
    "both_spread_le_7": (SPREAD_LIMIT, SPREAD_LIMIT),
}
PLAY_COLUMNS = (
    "game_id",
    "id",
    "season",
    "game_class",
    "is_regular_season",
    "period",
    "clock_minutes",
    "clock_seconds",
    "down",
    "distance",
    "yards_to_goal",
    "offense",
    "play_type",
    "scoring",
    "play_seq",
    "ppa",
    "ppa_api",
    "ppa_r2_capture",
    "next_score_class",
    "next_score_points",
    "flag_stale_period",
    "flag_garbage_time",
    "flag_unmapped_scoring",
    "game_reconciles",
)
HEATMAP_COMPARISONS = {"cfb_vs_nflfastr": "CFB − NFL", "cfb_vs_cfbd": "CFB − CFBD"}
TOP_N = 10


def _year_of(key: str) -> int:
    return int(key.removesuffix(".parquet").rsplit("_", 1)[-1])


def external_keys(prefix: str) -> list[str]:
    return [
        key
        for _, key in planned_downloads()
        if key.startswith(prefix) and _year_of(key) in YEARS
    ]


def required_keys() -> dict[str, str]:
    """Every input key mapped to the script that produces it."""
    keys = {table_key(year): PLAYS_SCRIPT for year in YEARS}
    for prefix in (NFL_PREFIX, CFBFASTR_PREFIX):
        keys.update(dict.fromkeys(external_keys(prefix), FETCH_SCRIPT))
    return keys


def sensitivity_keys() -> dict[str, str]:
    """Extra project-bucket inputs of --sensitivity: CFBD lines and games caches."""
    requests = [*lines_requests(), *build_requests(only="games", years=list(YEARS))]
    return {cache_key(req): CFBD_SCRIPT for req in requests}


def source_line_keys(source, year: int) -> list[str]:
    return [
        key
        for key in source.list(f"{SOURCE_LINES_PREFIX}year={year}/")
        if key.endswith("/data.csv")
    ]


def missing_inputs(project, source=None) -> dict[str, str]:
    """Missing input key -> where it comes from. Given the source bucket
    (--sensitivity), also the sensitivity inputs and source-bucket lines."""
    keys = required_keys() | (sensitivity_keys() if source is not None else {})
    missing = {k: f"run {s}" for k, s in keys.items() if not project.exists(k)}
    if source is not None:
        missing |= {
            f"{SOURCE_LINES_PREFIX}year={year}/week=*/data.csv": "source bucket"
            for year in SOURCE_LINE_YEARS
            if not source_line_keys(source, year)
        }
    return missing


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--dry-run", action="store_true", help="compute and print; write nothing"
    )
    parser.add_argument("--bootstrap", type=int, default=1000, metavar="N")
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument(
        "--include-garbage-time",
        action="store_true",
        help="keep garbage-time plays in the primary run (sensitivity flips)",
    )
    parser.add_argument(
        "--include-nonreconciling",
        action="store_true",
        help="keep games whose play-by-play score does not reconcile",
    )
    parser.add_argument(
        "--sensitivity",
        action="store_true",
        help=f"run the sensitivity checks; write only under {SENSITIVITY_PREFIX}/",
    )
    parser.add_argument("--min-n", type=int, default=200)
    args = parser.parse_args(argv)
    if args.bootstrap < 1 or args.min_n < 1:
        parser.error("--bootstrap and --min-n must be positive")
    if args.sensitivity and (args.include_garbage_time or args.include_nonreconciling):
        parser.error("--sensitivity uses the headline filters and runs both settings")
    return args


def load_inputs(project) -> tuple[pl.DataFrame, pl.DataFrame, pl.DataFrame]:
    """(CFB states, NFL states, cfbfastR states); each file narrowed on read."""
    plays = pl.concat(
        [project.get_parquet(table_key(year)).select(PLAY_COLUMNS) for year in YEARS],
        how="vertical_relaxed",
    )
    nfl = pl.concat(
        [gap.nfl_states(project.get_parquet(k)) for k in external_keys(NFL_PREFIX)],
        how="vertical_relaxed",
    )
    fastr = pl.concat(
        [
            gap.cfbfastr_states(project.get_parquet(k))
            for k in external_keys(CFBFASTR_PREFIX)
        ],
        how="vertical_relaxed",
    )
    return gap.cfb_states(plays), nfl, fastr


def load_lines(project, source) -> pl.DataFrame:
    """LINES rows: CFBD cache for LINES_YEARS, source-bucket CSVs otherwise."""
    api = [
        api_lines_to_canonical(project.get_parquet(cache_key(req)))
        for req in lines_requests()
    ]
    r2 = [
        to_canonical(
            pl.read_csv(io.BytesIO(source.get(key)), infer_schema_length=None),
            R2_LINES,
        )
        for year in SOURCE_LINE_YEARS
        for key in source_line_keys(source, year)
    ]
    return pl.concat([*api, *r2])


def load_games(project) -> pl.DataFrame:
    return pl.concat(
        to_canonical(project.get_parquet(cache_key(req)), API_GAMES)
        for req in build_requests(only="games", years=list(YEARS))
    )


def heatmaps(result: gap.GapResult) -> dict[str, bytes]:
    """fig/<comparison>_<population>_<era>.png -> PNG bytes."""
    figures = {}
    for (comparison, population, era), part in result.gaps.filter(
        pl.col("comparison").is_in(list(HEATMAP_COMPARISONS))
    ).group_by("comparison", "population", "era"):
        slug = f"{comparison}_{population}_{era}".lower().replace("-", "_")
        title = f"{HEATMAP_COMPARISONS[comparison]}: {population}, {era}"
        figures[f"fig/{slug}.png"] = gap.heatmap_png(part, title)
    return figures


# --- markdown summary -------------------------------------------------------------


def _table(df: pl.DataFrame) -> list[str]:
    def cell(value) -> str:
        if isinstance(value, float):
            return f"{value:.3f}"
        return "" if value is None else str(value)

    lines = ["| " + " | ".join(df.columns) + " |", "|" + "---|" * df.width]
    lines += ["| " + " | ".join(cell(v) for v in row) + " |" for row in df.rows()]
    return lines


def _gap_overview(gaps: pl.DataFrame) -> pl.DataFrame:
    usable = pl.col("delta").is_not_null()
    weight = pl.col("n").filter(usable)
    ci_excludes_zero = (pl.col("delta_lo") > 0) | (pl.col("delta_hi") < 0)
    return (
        gaps.group_by("comparison", "population", "era")
        .agg(
            buckets=usable.sum(),
            plays=weight.sum(),
            mean_delta=(pl.col("delta").filter(usable) * weight).sum() / weight.sum(),
            mean_abs_delta=(pl.col("delta").filter(usable).abs() * weight).sum()
            / weight.sum(),
            sig_buckets=(ci_excludes_zero & ~pl.col("low_n")).sum(),
        )
        .sort("comparison", "population", "era")
    )


def _top_gaps(gaps: pl.DataFrame, population: str) -> pl.DataFrame:
    return (
        gaps.filter(
            (pl.col("population") == population)
            & (pl.col("era") == gap.POOLED)
            & (pl.col("rank") <= TOP_N)
        )
        .sort("comparison", "rank")
        .select(
            "comparison",
            "rank",
            *gap.BUCKET,
            "n",
            "cfb_value",
            "other_value",
            "delta",
            "delta_lo",
            "delta_hi",
            "low_n",
        )
    )


def _nfl_uncovered(gaps: pl.DataFrame) -> pl.DataFrame:
    nfl = gaps.filter(pl.col("comparison") == "cfb_vs_nflfastr")
    share = pl.col("cfb_uncovered_share").fill_null(1.0)
    return (
        nfl.group_by("population", "era")
        .agg(
            uncovered_share=(share * pl.col("n")).sum() / pl.col("n").sum(),
            buckets_without_nfl=pl.col("nfl_rw_ep").is_null().sum(),
        )
        .sort("population", "era")
    )


def _garbage_sensitivity(bucket_ep: pl.DataFrame) -> pl.DataFrame:
    ep = bucket_ep.filter(pl.col("source") == "cfb_empirical_ep")
    keys = ["population", "era", *gap.BUCKET]
    paired = ep.filter(pl.col("garbage_time") == "excluded").join(
        ep.filter(pl.col("garbage_time") == "included"), on=keys, suffix="_incl"
    )
    diff = (pl.col("mean_incl") - pl.col("mean")).abs()
    return (
        paired.group_by("population", "era")
        .agg(
            buckets=pl.len(),
            mean_abs_change=(diff * pl.col("n")).sum() / pl.col("n").sum(),
            max_abs_change=diff.max(),
        )
        .sort("population", "era")
    )


def _first_and_ten_curve(first_and_ten: pl.DataFrame) -> pl.DataFrame:
    """Headline 1st-and-10 EP: one row per yard band, one column per half x era,
    plus pooled n per half."""
    rows = first_and_ten.filter(pl.col("population") == FBS_FBS)
    order = pl.DataFrame({"yard_band": gap.yard_band_order()})
    ep = rows.with_columns(column=pl.format("ep H{} {}", "half", "era")).pivot(
        "column", index="yard_band", values="ep"
    )
    n = (
        rows.filter(pl.col("era") == gap.POOLED)
        .with_columns(column=pl.format("n H{} pooled", "half"))
        .pivot("column", index="yard_band", values="n")
    )
    columns = [
        f"ep H{half} {era}" for half in (1, 2) for era in (*gap.ERAS, gap.POOLED)
    ]
    return (
        order.join(ep, on="yard_band", how="left", maintain_order="left")
        .join(n, on="yard_band", how="left", maintain_order="left")
        .select(
            "yard_band",
            *(pl.col(c) for c in columns if c in ep.columns),
            *(c for c in ("n H1 pooled", "n H2 pooled") if c in n.columns),
        )
    )


def markdown(result: gap.GapResult, args: argparse.Namespace) -> str:
    garbage = "included" if args.include_garbage_time else "excluded"
    nonreconciling = _included(args.include_nonreconciling)
    filters = result.filters.pivot(
        "reason", index=["game_class", "era"], values="rows"
    ).fill_null(0)
    lines = [
        "# Phase 0 empirical gap test",
        "",
        f"Bootstrap B={args.bootstrap} (seed {args.seed}), garbage time "
        f"{garbage} in the primary run, non-reconciling games {nonreconciling}, "
        f"low-n threshold n<{args.min_n}. "
        "Headline: regular season, FBS-FBS; FBS-FCS is reported separately.",
        "",
        "## Rows by filter outcome (first failed filter)",
        "",
        *_table(filters),
        "",
        "## Coverage (kept plays, CFBD ppa, cfbfastR join)",
        "",
        *_table(result.coverage),
        "",
        f"## Sanity: CFB empirical EP on 1st-and-10 by yard band, {FBS_FBS}",
        "",
        "Should fall as yards to goal grow (apart from noise).",
        "",
        *_table(_first_and_ten_curve(result.first_and_ten)),
        "",
        "## Sanity: mean empirical EPA over kept plays (should be near 0)",
        "",
        *_table(
            result.coverage.select(
                "population", "era", "mean_empirical_epa", "mean_ppa"
            )
        ),
        "",
        "## Gap overview (n-weighted over buckets; Δ = CFB − other)",
        "",
        *_table(_gap_overview(result.gaps)),
        "",
        f"## Largest gaps, {FBS_FBS}, pooled (|Δ| × n)",
        "",
        *_table(_top_gaps(result.gaps, FBS_FBS)),
        "",
        "## Largest gaps, FBS-FCS, pooled (separate population)",
        "",
        *_table(_top_gaps(result.gaps, "FBS-FCS")),
        "",
        "## NFL reweighting: CFB play share in cells with no NFL plays",
        "",
        *_table(_nfl_uncovered(result.gaps)),
        "",
        "## Garbage-time sensitivity of CFB empirical EP (included vs excluded)",
        "",
        *_table(_garbage_sensitivity(result.bucket_ep)),
        "",
        "## Drift: naive bucket model (Laplace-smoothed next-score class)",
        "",
        *_table(result.drift.select("population", pl.exclude("population"))),
    ]
    return "\n".join(lines)


# --- sensitivity checks ----------------------------------------------------------


def _included(flag: bool) -> str:
    return "included" if flag else "excluded"


def _first_and_ten_variants(plays, nfl, spread, *, include_nonreconciling, **boot):
    return pl.concat(
        gap._tag(
            gap.first_and_ten_gaps(
                plays,
                nfl,
                closing_spread=spread,
                max_abs_spread=cfb_limit,
                nfl_max_abs_spread=nfl_limit,
                include_nonreconciling=include_nonreconciling,
                **boot,
            ),
            variant=variant,
            nonreconciling=_included(include_nonreconciling),
        )
        for variant, (cfb_limit, nfl_limit) in SPREAD_VARIANTS.items()
    ).select("variant", "nonreconciling", pl.exclude("variant", "nonreconciling"))


def sensitivity_tables(
    plays: pl.DataFrame,
    nfl: pl.DataFrame,
    fastr: pl.DataFrame,
    lines: pl.DataFrame,
    games: pl.DataFrame,
    args: argparse.Namespace,
) -> dict[str, pl.DataFrame]:
    """Every --sensitivity table, by output name. ``plays``/``nfl``/``fastr``
    as from load_inputs; ``lines`` LINES rows; ``games`` canonical games."""
    boot = {"n_boot": args.bootstrap, "seed": args.seed}
    spread = gap.closing_spread(lines)
    runs = {
        flag: gap.run_gap_test(
            plays, nfl, fastr, include_nonreconciling=flag, min_n=args.min_n, **boot
        )
        for flag in (False, True)
    }
    reconciled = plays.select("game_id", "game_class", "game_reconciles").unique()
    profile = gap.reconcile_profile(games, reconciled, spread)
    return {
        "spread_coverage": gap.spread_coverage(gap.kept_plays(plays), spread),
        **{
            name: _first_and_ten_variants(
                plays, nfl, spread, include_nonreconciling=flag, **boot
            )
            for name, flag in (
                ("first_and_ten_spread", False),
                ("first_and_ten_nonreconciling", True),
            )
        },
        "overview_nonreconciling": pl.concat(
            gap._tag(_gap_overview(run.gaps), nonreconciling=_included(flag))
            for flag, run in runs.items()
        ),
        "cfbd_versions": runs[False].coverage.select(
            "population",
            "era",
            "ppa_compared",
            "mean_ppa",
            "mean_empirical_epa",
            "mean_ppa_api",
            "mean_ppa_r2_capture",
            "n_both_versions",
            "mean_ppa_api_both",
            "mean_ppa_r2_capture_both",
            "mean_empirical_epa_both",
        ),
        **{f"reconcile_profile_{key}": table for key, table in profile.items()},
    }


def _first_and_ten_summary(tables: dict[str, pl.DataFrame]) -> pl.DataFrame:
    """Delta weighted by CFB n over every half x yard band, per era and variant."""
    rows = pl.concat(
        [tables["first_and_ten_spread"], tables["first_and_ten_nonreconciling"]]
    ).filter(pl.col("delta").is_not_null())
    return (
        rows.group_by("era", "variant", "nonreconciling")
        .agg(
            n_cfb=pl.col("n_cfb").sum(),
            mean_delta=(pl.col("delta") * pl.col("n_cfb")).sum()
            / pl.col("n_cfb").sum(),
        )
        .sort("nonreconciling")  # pivot columns: excluded (default) first
        .pivot(
            "nonreconciling", index=["era", "variant"], values=["mean_delta", "n_cfb"]
        )
        .sort("era", "variant")
    )


def _first_and_ten_detail(rows: pl.DataFrame) -> pl.DataFrame:
    """Pooled delta [95% CI] (n CFB / n NFL) per half x yard band, one column
    per spread variant."""
    cell = pl.format(
        "{} [{}, {}] (n {} / {})",
        *(pl.col(c).round(2) for c in ("delta", "delta_lo", "delta_hi")),
        "n_cfb",
        "n_nfl",
    )
    return (
        rows.filter(pl.col("era") == gap.POOLED)
        .with_columns(cell=cell)
        .pivot("variant", index=["half", "yard_band"], values="cell")
        .sort("half", pl.col("yard_band").cast(pl.Enum(gap.yard_band_order())))
    )


def sensitivity_markdown(
    tables: dict[str, pl.DataFrame], args: argparse.Namespace
) -> str:
    overview = (
        tables["overview_nonreconciling"]
        .pivot(
            "nonreconciling",
            index=["comparison", "population", "era"],
            values=["plays", "mean_delta", "mean_abs_delta"],
        )
        .sort("comparison", "population", "era")
    )
    lines = [
        "# Phase 0 gap test: sensitivity checks",
        "",
        f"Bootstrap B={args.bootstrap} (seed {args.seed}). Headline filters "
        "(regular season, garbage time excluded); FBS-FBS unless stated. A CFB "
        "game's closing spread is the median across providers; spread variants "
        f"keep |spread| <= {SPREAD_LIMIT:g} for CFB only (`cfb_spread_le_7`) or "
        "for CFB and NFL (`both_spread_le_7`, NFL `spread_line`). Δ = CFB "
        "empirical EP − reweighted NFL EP on 1st-and-10; CI from the CFB game "
        "bootstrap with NFL held fixed.",
        "",
        "## Closing-spread coverage of kept FBS-FBS games and plays",
        "",
        *_table(tables["spread_coverage"]),
        "",
        "## 1st-and-10 Δ, CFB-n-weighted over half × yard band",
        "",
        "Columns `_excluded` / `_included`: non-reconciling games excluded "
        "(default) / included.",
        "",
        *_table(_first_and_ten_summary(tables)),
        "",
        "## 1st-and-10 Δ by yard band, pooled, non-reconciling games excluded",
        "",
        "Cells: Δ [95% CI] (n CFB / n NFL).",
        "",
        *_table(_first_and_ten_detail(tables["first_and_ten_spread"])),
        "",
        "## 1st-and-10 Δ by yard band, pooled, non-reconciling games included",
        "",
        *_table(_first_and_ten_detail(tables["first_and_ten_nonreconciling"])),
        "",
        "## Gap overview, non-reconciling games excluded (default) vs included",
        "",
        *_table(overview),
        "",
        "## CFBD PPA versions (comparison (b) uses `ppa_api`)",
        "",
        "`mean_ppa`: compared plays; `mean_<version>`: kept plays where it is "
        "non-null; `_both`: the identical plays where both versions and "
        "empirical EPA are non-null.",
        "",
        *_table(tables["cfbd_versions"]),
    ]
    for key in ("season", "game_class", "conference_pair", "conference"):
        lines += [
            "",
            f"## Reconciliation profile by {key.replace('_', ' ')} "
            "(regular season, FBS-FBS and FBS-FCS)",
            "",
            *_table(tables[f"reconcile_profile_{key}"]),
        ]
    lines += [
        "",
        "P5 = ACC, Big 12, Big Ten, Pac-12, SEC; G5 = other FBS conferences and "
        "FBS Independents (Notre Dame included); FCS = the FCS side.",
    ]
    return "\n".join(lines)


def run_sensitivity(args, project, source, plays, nfl, fastr) -> int:
    tables = sensitivity_tables(
        plays, nfl, fastr, load_lines(project, source), load_games(project), args
    )
    summary = sensitivity_markdown(tables, args)
    print(summary)
    if args.dry_run:
        print("\n--dry-run: nothing written")
        return 0
    for name, frame in tables.items():
        project.put_parquet(f"{SENSITIVITY_PREFIX}/{name}.parquet", frame)
    project.put(f"{SENSITIVITY_PREFIX}/summary.md", summary.encode())
    print(f"\nWrote {len(tables)} table(s) and summary.md under {SENSITIVITY_PREFIX}/")
    return 0


# --- entry point -----------------------------------------------------------------


def write_outputs(project, result: gap.GapResult, figures: dict[str, bytes]) -> None:
    for name, frame in (
        ("bucket_ep", result.bucket_ep),
        ("gaps_ranked", result.gaps),
        ("drift", result.drift),
        ("filters", result.filters),
        ("coverage", result.coverage),
        ("first_and_ten", result.first_and_ten),
    ):
        project.put_parquet(f"{PREFIX}/{name}.parquet", frame)
    for name, png in figures.items():
        project.put(f"{PREFIX}/{name}", png)


def main(argv=None, *, settings=None, project=None, source=None) -> int:
    args = parse_args(argv)
    needs_source = args.sensitivity and source is None
    if project is None or needs_source:
        if settings is None:
            try:
                settings = load_settings()
            except (MissingEnvVar, ValueError) as exc:
                print(f"error: {exc}", file=sys.stderr)
                return 2
        project = project or ProjectStore(settings.project)
        if needs_source:
            source = SourceStore(settings.source)

    missing = missing_inputs(project, source if args.sensitivity else None)
    if missing:
        print(
            f"{len(missing)} input key(s) missing:\n"
            + "\n".join(f"  {key}  ({hint})" for key, hint in missing.items())
            + "\nThis script never fetches.",
            file=sys.stderr,
        )
        return 1

    plays, nfl, fastr = load_inputs(project)
    if args.sensitivity:
        return run_sensitivity(args, project, source, plays, nfl, fastr)
    result = gap.run_gap_test(
        plays,
        nfl,
        fastr,
        n_boot=args.bootstrap,
        seed=args.seed,
        include_garbage_time=args.include_garbage_time,
        include_nonreconciling=args.include_nonreconciling,
        min_n=args.min_n,
    )
    figures = heatmaps(result)
    print(markdown(result, args))
    if args.dry_run:
        print(f"\n--dry-run: nothing written ({len(figures)} figures rendered)")
        return 0
    write_outputs(project, result, figures)
    print(
        f"\nWrote {PREFIX}/*.parquet and {len(figures)} figure(s) under {PREFIX}/fig/"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
