# Phase 0 findings: CFB-native EPA

**Status (2026-12-04): incomplete.** §1, §2 and §4 are written. The data-quality results in §0 cover only the R2 seasons (2019, 2021–2025). §3 (gap test) and §5 (recommendation) are pending the CFBD fetch for 2015–2018 plays and for drives and games for all seasons. Nothing in §3 or §5 should be read as a result until this banner is removed.

Decision log: [`docs/decisions.md`](../decisions.md). Full literature review with every citation: [`phase0-lit-review.md`](phase0-lit-review.md).

## §0 Data quality and reconciliation

### Sources
| Seasons | Plays | Drives, games |
|---|---|---|
| 2015–2018 | CFBD API `/plays` (cached in `cfb-epa` under `raw/cfbd/`) | CFBD API |
| 2019, 2021–2025 | R2 `cfb-model-data` `raw/plays/` (read-only) | CFBD API |

2020 is skipped everywhere. The CFBD fetch is 88 calls (plays 4 seasons × 17 weeks, plus drives and games 2 × 10 seasons), plus 3 calls for the 2023 cross-check. **Not yet run.**

### 2023 API vs R2 cross-check
**Pending.** It needs `fetch_cfbd.py --crosscheck-2023 --yes`, then `crosscheck_2023.py`. Output: `derived/qa/crosscheck_2023_{diff,games}.parquet`.

### Measured on R2 data (2019, 2021–2025), read-only
These use R2 `raw/games` as the games source. API drives weren't available, so the event-vs-drive-result cross-check is not done yet.

- **Duplicate play ids:** 0 in every season.
- **Play order:** the CFBD play `id` encodes period and inverted clock, and orders plays better than `(drive_number, play_number)`: 69 vs 255 period reversals and 673 vs 1,903 clock reversals. Games without a usable id format fall back to drive order: 0/79/89/20/18/389 games in 2019/2021/2022/2023/2024/2025.
- **Stale period labels** (15:00 clock reset under the previous quarter's label): 0/104/159/106/39/267 rows, which is rare. The flagged rows are excluded from the gap test.
- **`yardline` is entirely null** in the R2 plays. Field position comes from `yards_to_goal`.
- **Scoring attribution:** return TDs and safeties are credited to the defense, because CFBD lists the kicking team as offense. Against the next kickoff's team, agreement is 95–99% by type for type-mapped events and 768/772 for text-attributed events (see `decisions.md`).
- **Final-score reconciliation** (scoring events plus try results vs official points):

| Season | Type map only | With text layer | Reconciled / games |
|---|---|---|---|
| 2019 | 83.4% | 95.7% | 756 / 790 |
| 2021 | 76.1% | 83.6% | 710 / 849 |
| 2022 | 82.2% | 87.2% | 745 / 854 |
| 2023 | 90.7% | 93.4% | 811 / 868 |
| 2024 | 87.7% | 92.5% | 757 / 818 |
| 2025 | 68.4% | 90.0% | 798 / 887 |

The remaining 489 failures come mostly from the provider feed:
- a TD row missing (101 games);
- PAT text missing (92);
- a duplicate or extra scoring row (88);
- a two-point try or safety missing (48);
- a FG missing (23).

Non-reconciling games are excluded from the gap test. 2021 is the weakest season (83.6%), and 2015–2018 are not measured yet.

## §1 How EPA models are built

EP is the expected value of the next score in the half, from the offense's point of view, given the game state. EPA is the change in EP across a play. Carter & Machol (1971) tabulated it by field position. nflfastR and cfbfastR fit a 7-class next-score-in-half classifier (XGBoost; nflfastR now distils it into a spline multinomial logit). Yurko et al. (nflWAR) use multinomial logistic regression. CFBD PPA is described only as the change in "Predicted Points" from down, distance and field position. Each model's target, features, training seasons, refit policy and end-of-half handling are in the [lit review table](phase0-lit-review.md#1-how-epa-models-are-built), with a link for every cell or "unverified".

## §2 Is a CFB-specific model already public and adequate?

- **cfbfastR's current EP model is trained only on CFB data, but it is not point-in-time safe.** It is one XGBoost model (8 features) trained on ESPN play-by-play pooled from 2004 to the present, refit each year on the full history. Every season it scores is inside its own training data. Its training code (`train_ep`) accepts any frame, so a per-season refit on prior seasons only would be cheap.
- **CFBD PPA** is documented as "one consistent PPA model across the historical and current values", with no published training seasons, refit date or lookup table. Leakage is likely, but the docs can neither confirm nor rule it out. `/plays` exposes `ppa` but no EP before or after.
- **Gap:** no public CFB EP model is documented as fit only on seasons before the one it scores. Whether point-in-time safety is the *only* gap, or whether the state values themselves are also off, is what §3 tests.

Rule-change years were checked against NCAA sources (table in the lit review). Verified: the 2023 first-down clock rule; the 2018 rule that a fair catch inside the 25 on a kickoff is a touchback; the 2024 helmet communications and two-minute timeout; the 2025–26 injury timeouts; hash marks 40 ft (CFB) vs 18'6" (NFL). Unverified at the primary source: the 2019 and 2021 overtime changes, the 2012 touchback to the 25, and the one-foot catch rule.

## §3 Empirical gap test

**Pending data.** The code (`scripts/phase0/gap_test.py`, `src/cfb_epa/gap.py`) is built and tested on synthetic data. Design summary:
- **Buckets:** down × distance (1, 2–3, 4–6, 7–10, 11+) × yards to goal (1–3, 4–10, 11–20, then 10-yard bands) × half × last 2:00 of the half.
- **CFB empirical EP:** mean next-score points, with 95% CIs from a game-level bootstrap. Buckets with n < 200 are greyed out.
- **Filters:** headline is regular-season FBS-vs-FBS games, excluding overtime, non-reconciling games, games with unmapped scoring plays, stale-period rows, and (by default) garbage time. Garbage time is run as a sensitivity. FBS-vs-FCS games are a separate table.
- **Comparisons:**
  - (a) nflfastR `ep`, reweighted to the CFB within-bucket state mix. The raw mean and both state mixes are reported. A one-season probe left much CFB play mass uncovered by NFL cells, so the uncovered share is reported for each bucket.
  - (b) CFBD `ppa` vs empirical EPA, on non-null `ppa` only, with a paired bootstrap.
  - (c) cfbfastR `EP_start`, joined on (`game_id`, `id`).
- **Eras:** 2015–2019, 2021–2025, and pooled.
- **Drift check:** a naive bucket model fit on 2015–2019 and scored on 2021–2025, reporting log loss and Brier score.

## §4 Downstream test design (outline only, not run)

- **Question:** does a better EP source improve team ratings that predict game margins?
- **Inputs:** for each EP source (CFBD PPA; cfbfastR EPA; a point-in-time refit of an EP model trained only on seasons before the scored season), compute per-play EPA, then team-season offensive and defensive EPA/play. Ratings are opponent-adjusted with an iterative or ridge adjustment, from regular-season FBS-FBS plays with garbage time excluded.
- **Setup:** for each week W of each season (2015–2019, 2021–2025), fit ratings using only games in weeks before W of the same season. For early weeks, optionally include a prior from the previous season. Predict week-W margins as (offense rating − opponent defense rating), plus home field. Only regular-season FBS-FBS games are scored.
- **Baselines:** the same pipeline using success rate and yards per play in place of EPA/play.
- **Metric:** out-of-sample margin MAE per source, with 95% CIs from a block bootstrap over (season, week) blocks. Report paired differences vs CFBD PPA and vs the success-rate baseline, by era.
- **Point-in-time rule:** every EP model and rating used to predict week W of season Y may only see data from before that week. The refit EP model sees only seasons before Y.

## §5 Recommendation

**Pending §3.** The options are:
- (a) don't build: use an existing model as-is;
- (b) refit an existing method (for example cfbfastR's `train_ep`) point-in-time on CFB only;
- (c) build a new model with specific changes.

§2 already rules out using cfbfastR or CFBD as-is for anything that needs point-in-time safety, which leaves (b) or (c) unless the downstream test shows leakage doesn't matter for margins. §3 decides between (b) and (c): whether CFB state values differ in ways the existing feature sets can't capture (for example era drift, or the end-of-half structure).
