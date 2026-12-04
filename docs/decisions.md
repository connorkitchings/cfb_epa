# Decisions

Each entry: decision, reason, date.

## 2026-12-04 — Play sources
- **Decision:** 2019 and 2021–2025 plays come from the read-only R2 bucket `cfb-model-data` (`raw/plays/year=YYYY/week=W/game_id=ID/data.parquet`, games from `raw/games/year=YYYY/data.csv`). 2015–2018 plays come from the CFBD API `/plays` by year, week and season type. `/drives` and `/games` come from the CFBD API for all 10 seasons (R2 holds no raw drives). 2020 is skipped everywhere.
- **Reason:** R2 raw captures are checksum-verified but only cover 2019 and 2021–2025. 2020 is excluded by the project's hard constraints (COVID season).

## 2026-12-04 — Storage
- **Decision:** All outputs go to the `cfb-epa` R2 bucket (`CFB_EPA_R2_*`): the API cache under `raw/cfbd/...`, external comparison files under `external/...`, derived tables under `derived/...`. There is no local data directory, and the template's `data/` folder was deleted. Every required env var is checked at startup and a missing one raises `MissingEnvVar` naming the variable.
- **Reason:** Source data is read-only and no secrets or data are kept on local disk.

## 2026-12-04 — CFBD cache key includes season type
- **Decision:** The cache key is `raw/cfbd/{endpoint}/year=YYYY/season_type={regular|postseason|both}/[week=W/]part.parquet`.
- **Reason:** The plan's key (`raw/cfbd/{endpoint}/year=YYYY/[week=W/]part.parquet`) can't tell postseason week 1 from regular-season week 1, so one would silently overwrite the other in the cache.

## 2026-12-04 — Cross-check before trusting either source
- **Decision:** For 2–3 weeks of 2023, pull `/plays` from the API and diff row counts, play IDs and key fields against the R2 raw captures, after both go through the canonical column map.
- **Reason:** Both sources are the same provider, but the R2 captures went through another pipeline and the API may have been revised since they were captured.

## 2026-12-04 — Population
- **Decision:** FCS-vs-FCS games are excluded. Headline numbers use regular-season FBS-vs-FBS games, and FBS-vs-FCS games are reported separately and never blended.
- **Reason:** These are the project's evaluation-population constraints, and FCS-vs-FCS play-by-play coverage is sparse.

## 2026-12-04 — Tooling
- **Decision:** Python only. The NFL comparison uses nflverse parquet releases and the cfbfastR comparison uses cfbfastR-data files. No R.
- **Reason:** One runtime, and the published files already carry the EP values needed.

## 2026-12-04 — Next-score label: PAT simplification
- **Decision:** A touchdown is worth 7 points in the next-score label regardless of the try (PAT, 2-pt or miss). Classes and points from the offense's point of view: TD ±7, FG ±3, safety ±2, no score in the half 0.
- **Reason:** This is the standard next-score EP convention (nflfastR, Yurko et al.), and it keeps the target a 7-class multinomial. Actual try results are used only for the final-score reconciliation.

## 2026-12-04 — Overtime excluded
- **Decision:** Overtime plays (period ≥ 5) are excluded from next-score labels and from the gap test.
- **Reason:** CFB overtime is alternating possessions from the 25 with no game clock, followed by two-point shootouts, so its states aren't comparable to regulation states.

## 2026-12-04 — Next score comes from scoring events, not score deltas
- **Decision:** Next-score labels are derived from scoring plays and drive results. Games whose drive-based final score doesn't reconcile to `/games` are flagged and excluded from the gap test.
- **Reason:** Running scores in the provider feed sometimes go down within a game.

## 2026-12-04 — pyarrow ≥ 22
- **Decision:** Require `pyarrow>=22`.
- **Reason:** The project runs on Python 3.14, and pyarrow 20 has no wheel for it (a source build fails).

## 2026-12-04 — Stale template tests
- **Decision:** Template tests that need uninstalled optional extras (`fastapi`, `pydantic_settings`) skip with `pytest.importorskip`. The two `vibe_coding` logger tests that assert a name and level the template code never sets are marked `xfail(strict=True)`.
- **Reason:** `make test` now runs all of `tests/`, and the template package itself stays untouched.
