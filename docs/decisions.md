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

## 2026-12-04 — cfbfastR comparison source
- **Decision:** cfbfastR comparison values come from `sportsdataverse/cfbfastR-cfb-data` (`cfb/pbp/parquet/play_by_play_{YYYY}.parquet`, columns `EP_start`/`EP_end`/`EPA`), cached under `external/cfbfastr/pbp/`.
- **Reason:** It is the line produced by the current cfbfastR EP model, and it covers all 10 seasons. The legacy `cfbfastR-data` repo stops at 2021. A CFBD-based alternative (`sportsdataverse-data` release `cfbfastR_cfb_pbp`, with `ep_before`) exists and may match CFBD play IDs better. Switching is a change to one constant.

## 2026-12-04 — Canonical schema and module placement
- **Decision:** The column maps and cross-check logic live in the package (`src/cfb_epa/columns.py`, `src/cfb_epa/crosscheck.py`), and `scripts/phase0/*` are thin CLIs. R2 plays drop `season`/`week`, which the API play payload lacks and which can be recovered from games. API games drop `playoff`, a nested struct that is null for almost every game and whose type varies by season. `season_type` already marks postseason games.
- **Reason:** The maps can be tested directly, and plays from the two sources get identical schemas by construction.

## 2026-12-04 — R2 `yardline` is all null
- **Decision:** `yardline` is left out of the 2023 cross-check fields. Field position comes from `yards_to_goal`.
- **Reason:** `yardline` was null on every R2 play checked (2019 week 3, 2023 week 8, 2025 week 12).

## 2026-12-04 — Play order key
- **Decision:** `play_seq` follows the CFBD play `id` order when every id in the game has the 9-digit ESPN suffix (period, inverted clock, sub-sequence) and no regulation play has an unknown clock. Every other game is ordered by `(drive_number, play_number)`.
- **Reason:** On the R2 seasons, id order had 69 period decreases and 673 same-period clock increases, against 255 and 1,903 for drive order. `play_number` restarts every drive, so it can't order a whole game. The games that fall back to drive order were 0/79/89/20/18/389 for 2019/2021–2025.

## 2026-12-04 — Scoring events from play type; unmapped scoring plays flagged, not raised
- **Decision:** Scoring events come from an explicit `play_type` map. Return TDs (kick, punt, interception, fumble, blocked kick) and safeties are credited to the play's defense, because CFBD lists the kicking team as offense. Plays with `scoring == True` and an unmapped type are counted and flagged. Their games fail reconciliation and are excluded from the gap test.
- **Reason:** A check against the next kickoff's team agreed 95–99% by type. Raising on unmapped plays would block every season: 27–497 rows per season, mostly real TDs typed as Rush, Pass Reception, Punt or Kickoff.

## 2026-12-04 — Text attribution layer for unmapped scoring plays
- **Decision:** Plays with `scoring == True` whose type isn't in the map are attributed from play text. The kicker named in the PAT clause is checked first (kicker-to-team learned per game). Otherwise the play is attributed only when exactly one rule in a small explicit rules table matches; ambiguous rows stay unmapped. Each event records `attribution` (`type_map` or `text`). The 2025 two-point text "pass attempt successful" is now parsed as good.
- **Reason:** Dropping games that contain unmapped scoring plays would bias the gap test against games with return and defensive scores. Validated against which team kicks off next: 768 of the 772 text events that could be checked agree. Reconcile rates moved 83.4→95.7 (2019), 76.1→83.6 (2021), 82.2→87.2 (2022), 90.7→93.4 (2023), 87.7→92.5 (2024) and 68.4→90.0 (2025). One game regressed because a cancelled TD was flagged `scoring`.

## 2026-12-04 — Gap-test conventions
- **Decision:** The NFL comparison uses nflverse regular-season plays and reweights them to the CFB mix within cells of (bucket, distance capped at 20, exact yards to goal, 30-second bins of time left). The uncovered CFB share is reported. CI for Δ vs NFL bootstraps CFB by game, with NFL held fixed. CFBD comparison: per-play empirical EPA (bucket-mean EP) minus `ppa`, on non-null `ppa` only, with a paired bootstrap by game. cfbfastR joins on (`game_id`, `id`), falling back to cfbfastR's own states if the join rate is below 0.5.
- **Reason:** These follow the Phase 0 plan. The NFL comparison may cover only part of each bucket: a one-season probe found 63% of CFB play mass in cells with no NFL plays at 30-second bins. Pooling 10 NFL seasons should reduce that, and `time_bin` is a parameter.

## 2026-12-04 — EP state population excludes non-scrimmage rows
- **Decision:** CFB EP states use an explicit keep-list: scrimmage plays, punts, field goals and penalties. Kickoffs, timeouts, tries and period markers are excluded and counted under `non_scrimmage`. A type that isn't classified is excluded and counted under `unknown_play_type`. nflverse is limited to rows with a down and a type in {pass, run, punt, field_goal, no_play, qb_kneel, qb_spike}.
- **Reason:** CFBD logs kickoffs as 1st-and-10 at 65 yards to goal. They made up about 26% of that bucket and pulled CFB EP at 61–70 below the 71–80 band. nflverse kickoffs have no down, so the comparison was asymmetric.

## 2026-12-04 — Phase 0 recommendation
- **Decision:** Recommend (b): refit the cfbfastR next-score design point-in-time on CFB only. Run the downstream margin test before any new model design. Details are in `docs/research/phase0-findings.md` §5.
- **Reason:** NFL EP undervalues CFB opponent-territory states by 0.6–1.0. CFBD PPA averages +0.14 per play above empirical EPA, the bias grows across eras, and historical values get revised. cfbfastR's design tracks empirical CFB values to a mean |Δ| of 0.14.
