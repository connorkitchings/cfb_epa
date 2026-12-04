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

Run from the repo root as a module:
  uv run python -m scripts.phase0.gap_test [--dry-run] [--bootstrap 1000]
"""

import argparse
import sys

import polars as pl

from cfb_epa import gap
from cfb_epa.config import MissingEnvVar, load_settings
from cfb_epa.plays import FBS_FBS
from cfb_epa.storage import ProjectStore
from scripts.phase0.build_plays import table_key
from scripts.phase0.fetch_external import planned_downloads

PREFIX = "derived/gap/v0"
PLAYS_SCRIPT = "scripts/phase0/build_plays.py"
FETCH_SCRIPT = "scripts/phase0/fetch_external.py"
NFL_PREFIX, CFBFASTR_PREFIX = "external/nflverse/pbp/", "external/cfbfastr/pbp/"
YEARS = tuple(year for years in gap.ERAS.values() for year in years)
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


def missing_inputs(project) -> dict[str, str]:
    return {k: s for k, s in required_keys().items() if not project.exists(k)}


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
    parser.add_argument("--min-n", type=int, default=200)
    args = parser.parse_args(argv)
    if args.bootstrap < 1 or args.min_n < 1:
        parser.error("--bootstrap and --min-n must be positive")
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
    filters = result.filters.pivot(
        "reason", index=["game_class", "era"], values="rows"
    ).fill_null(0)
    lines = [
        "# Phase 0 empirical gap test",
        "",
        f"Bootstrap B={args.bootstrap} (seed {args.seed}), garbage time "
        f"{garbage} in the primary run, low-n threshold n<{args.min_n}. "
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


def main(argv=None, *, settings=None, project=None) -> int:
    args = parse_args(argv)
    if project is None:
        if settings is None:
            try:
                settings = load_settings()
            except (MissingEnvVar, ValueError) as exc:
                print(f"error: {exc}", file=sys.stderr)
                return 2
        project = ProjectStore(settings.project)

    missing = missing_inputs(project)
    if missing:
        print(
            f"{len(missing)} input key(s) missing from the project bucket:\n"
            + "\n".join(f"  {key}  (run {script})" for key, script in missing.items())
            + "\nThis script never fetches.",
            file=sys.stderr,
        )
        return 1

    plays, nfl, fastr = load_inputs(project)
    result = gap.run_gap_test(
        plays,
        nfl,
        fastr,
        n_boot=args.bootstrap,
        seed=args.seed,
        include_garbage_time=args.include_garbage_time,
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
