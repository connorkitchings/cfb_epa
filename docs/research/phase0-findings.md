# Phase 0 findings: CFB-native EPA

**Status (2026-12-04): complete, awaiting owner review.** All numbers below come from the run recorded in `cfb-epa` under `derived/` (play table `derived/plays/v0/`, gap test `derived/gap/v0/`, cross-check `derived/qa/`).

Decision log: [`docs/decisions.md`](../decisions.md). Full literature review with every citation: [`phase0-lit-review.md`](phase0-lit-review.md).

**Bottom line.** Recommendation (b): refit an existing CFB-only method point-in-time, using the cfbfastR XGBoost next-score design, trained on seasons strictly before the season being scored. Then run the downstream margin test (§4) before building anything new. Three findings support it:
- NFL EP does not transfer to CFB. CFB EP is 0.6–1.0 points higher on 1st-and-10 in opponent territory.
- cfbfastR's CFB-trained values are close to the empirical CFB values: mean |Δ| of 0.14 points.
- CFBD PPA is biased upward (+0.14 points per play against an empirical mean of 0.005), the bias differs by era, and CFBD revises historical values after publication.

## §0 Data quality and reconciliation

### Sources and fetch
| Seasons | Plays | Drives, games |
|---|---|---|
| 2015–2018 | CFBD API `/plays` (cached under `raw/cfbd/`) | CFBD API |
| 2019, 2021–2025 | R2 `cfb-model-data` `raw/plays/` (read-only) | CFBD API |

2020 is skipped everywhere. The CFBD fetch took 91 calls (88 for the main list, 3 for the cross-check) against a monthly limit of 30,000. The source bucket was unchanged before and after the work: 36,138 objects, identical listing.

### 2023 API vs R2 cross-check (weeks 3, 8, 12)
| Item | Result |
|---|---|
| Games | 341. The 197 games in both sources are 172 FBS-FBS and 25 FBS-FCS. The 144 API-only games are all FCS-FCS (or FCS vs non-FBS), and R2 doesn't capture them. |
| Plays matched on `id` | 34,401 |
| API-only plays inside shared games | 0 |
| R2-only plays inside shared games | 47, across 10 games (removed from the API since the R2 capture) |
| Mismatches: scores, period, clock | 0 |
| Mismatches: `ppa` | 681 (2.0%), all value-vs-value, mean \|Δ\| 2.3 points |

**CFBD has revised historical `ppa`.** Values changed on 47% of `Interception`, 56% of `Fumble Recovery (Opponent)` and 67% of `Pass Interception Return` plays, but on only 0.2–2.5% of rushes, receptions, incompletions and sacks. The API values are more negative. Published PPA is therefore not a fixed historical record. In this dataset, the 2015–2018 `ppa` (fetched 2026-12-04) and the 2019+ `ppa` (R2 capture) come from different PPA versions. That mostly affects turnover plays, and it is a caveat on the era split in comparison (b).

### Play table (`derived/plays/v0/`)
| Metric | 2015 | 2016 | 2017 | 2018 | 2019 | 2021 | 2022 | 2023 | 2024 | 2025 |
|---|---|---|---|---|---|---|---|---|---|---|
| Plays | 160,127 | 158,487 | 158,464 | 160,503 | 142,212 | 151,769 | 152,806 | 151,739 | 144,798 | 157,815 |
| Games FBS-FBS / FBS-FCS | 758 / 105 | 747 / 110 | 772 / 97 | 770 / 111 | 685 / 105 | 732 / 117 | 734 / 120 | 750 / 118 | 700 / 118 | 761 / 126 |
| Duplicate ids | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| Games ordered by drive (fallback) | 1 | 1 | 0 | 0 | 0 | 79 | 89 | 20 | 18 | 389 |
| Stale-period rows | 0 | 0 | 0 | 0 | 0 | 104 | 159 | 106 | 39 | 267 |
| Unmapped scoring plays | 4 | 5 | 4 | 20 | 7 | 3 | 3 | 1 | 2 | 10 |
| Event vs drive-result disagreements | 80 | 112 | 78 | 70 | 58 | 170 | 109 | 108 | 80 | 128 |
| **Final score reconciles** | **97.8%** | **97.1%** | **97.6%** | **91.9%** | **95.7%** | **83.5%** | **87.2%** | **93.3%** | **92.4%** | **89.9%** |

- **Scoring events vs drive results:** 98.7% agree overall (77,915 of 78,915). Of the rest, 650 events fall on a drive whose result isn't a score, 263 credit the other team, 80 are a different kind of score, and 7 have no drive.
- **Scoring attribution:** return TDs and safeties are credited to the defense, because CFBD lists the kicking team as offense. Plays whose type isn't mapped are attributed from play text. Against the next kickoff's team, agreement is 768 of the 772 text-attributed events that could be checked (see `decisions.md`).
- **Why games don't reconcile:** almost always the provider feed is missing a play: a TD row, PAT text, a try or a safety. Duplicated scoring rows are the other common cause. 2021 is the weakest season. Non-reconciling games are excluded from the gap test.
- **`yardline` is null** in the R2 plays, so field position uses `yards_to_goal`.
- **Unresolved:** 217 1st-and-10 rows at 1–3 yards to goal, mostly `Penalty` and 210 of them from 2021 onward, look like reversed `yards_to_goal`. They sit in low-n cells and don't affect the headline, but `plays.py` should check them in Phase 1.

## §1 How EPA models are built

EP is the expected value of the next score in the half, from the offense's point of view, given the game state. EPA is the change in EP across a play. The approaches:
- Carter & Machol (1971) tabulated it by field position.
- nflfastR and cfbfastR fit a 7-class next-score-in-half classifier with XGBoost; nflfastR now distils its classifier into a spline multinomial logit.
- Yurko et al. (nflWAR) use multinomial logistic regression.
- CFBD describes PPA only as the change in "Predicted Points" from down, distance and field position.

Each model's target, features, training seasons, refit policy and end-of-half handling are in the [lit review table](phase0-lit-review.md#1-how-epa-models-are-built), with a link for every cell or "unverified".

## §2 Is a CFB-specific model already public and adequate?

- **cfbfastR's current EP model is trained only on CFB data, but it is not point-in-time safe.** It is one XGBoost model (8 features) trained on ESPN play-by-play pooled from 2004 to the present, and it is refit yearly on the full history. Every season it scores is inside its own training data. Its training code (`train_ep`) accepts any frame, so refitting it per season would be cheap.
- **CFBD PPA** is documented as "one consistent PPA model across the historical and current values", with no published training seasons, refit date or lookup table. The cross-check in §0 also shows that its historical values change after publication.
- **No public CFB EP model is documented as fit only on prior seasons.** §3 measures whether the state values are also off.

Rule-change years were checked against NCAA sources (table in the lit review).
- **Verified:**
  - 2023: the clock no longer stops after first downs
  - 2018: a fair catch inside the 25 on a kickoff is a touchback
  - 2024: helmet communications and the two-minute timeout
  - 2025–26: injury timeouts
  - hash marks: 40 ft in CFB vs 18'6" in the NFL
- **Not verified at the primary source:**
  - the 2019 and 2021 overtime changes
  - the 2012 touchback to the 25
  - the one-foot catch rule

## §3 Empirical gap test

### Setup
- **Buckets:** down × distance (1, 2–3, 4–6, 7–10, 11+) × yards to goal (1–3, 4–10, 11–20, then 10-yard bands) × half × last 2:00 of the half.
- **CFB empirical EP:** mean next-score points per bucket, with 95% CIs from a game-level bootstrap (B = 1000). Buckets with n < 200 are greyed out.
- **State population:** scrimmage plays, punts, field goals and penalties only. Kickoffs, timeouts, tries and period markers are excluded: CFBD logs kickoffs as 1st-and-10 at 65 yards to goal, which corrupted the first run.
- **Headline filters:** regular-season FBS-vs-FBS games. Excluded: overtime, non-reconciling games, games with an unmapped scoring play, stale-period rows, and garbage time (Q3 lead ≥ 35, Q4 lead ≥ 27).
- **Headline sample:** 1,003,975 plays (519,441 from 2015–2019; 484,534 from 2021–2025). FBS-FCS (126,090 plays) is reported separately.
- **Comparisons:**
  - (a) nflfastR `ep` on nflverse regular-season plays, reweighted to the CFB within-bucket mix of distance, yards to goal and 30-second time bins.
  - (b) CFBD `ppa` vs empirical EPA on the same plays, non-null `ppa` only, paired bootstrap. CFBD exposes no per-play EP, so this compares EPA, not EP.
  - (c) cfbfastR `EP_start`, joined on (`game_id`, `id`). The join rate is 99.3%.

### Sanity checks (passed)
- **1st-and-10 EP falls with yards to goal** in both halves and both eras. First half, pooled: 5.16 (4–10) → 4.88 (11–20) → 4.23 → 3.55 → 2.85 → 2.22 → 1.51 (61–70) → 0.73 (71–80) → 0.53 → −0.09 (91–99).
- **Mean empirical EPA on headline plays:** 0.002 (2015–2019), 0.008 (2021–2025). It should be near 0, and it is.
- **FBS-FCS mean empirical EPA is 0.09**, which is not near 0. The cause is not found; garbage time is ruled out. FBS-FCS results are therefore less reliable.

### Gap overview, FBS-FBS (n-weighted over buckets, Δ = CFB empirical − other)
| Comparison | Era | Buckets | Plays | Mean Δ | Mean \|Δ\| | Buckets with CI excluding 0 |
|---|---|---|---|---|---|---|
| vs nflfastR EP | 2015–2019 | 686 | 518,932 | +0.171 | 0.402 | 201 |
| vs nflfastR EP | 2021–2025 | 689 | 483,955 | +0.188 | 0.459 | 222 |
| vs nflfastR EP | pooled | 711 | 1,003,569 | +0.179 | 0.424 | 306 |
| vs cfbfastR EP | 2015–2019 | 757 | 518,835 | +0.051 | 0.156 | 64 |
| vs cfbfastR EP | 2021–2025 | 755 | 478,123 | +0.081 | 0.169 | 72 |
| vs cfbfastR EP | pooled | 776 | 996,958 | +0.065 | 0.144 | 127 |
| vs CFBD (EPA − `ppa`) | 2015–2019 | 731 | 456,669 | −0.101 | 0.265 | 273 |
| vs CFBD (EPA − `ppa`) | 2021–2025 | 731 | 416,872 | −0.175 | 0.269 | 259 |
| vs CFBD (EPA − `ppa`) | pooled | 748 | 873,541 | −0.136 | 0.255 | 360 |

FBS-FCS pooled mean |Δ|: nflfastR 0.826, cfbfastR 0.407, CFBD 0.301. These are larger and noisier, and they come with the EPA-centering caveat above.

### (a) NFL EP does not transfer
The largest gaps are all 1st-and-10 in opponent territory. CFB EP is higher by 0.6–1.0 points, and every CI excludes 0:

| Half | Yards to goal | n | CFB EP | NFL EP (reweighted) | Δ [95% CI] |
|---|---|---|---|---|---|
| 1 | 11–20 | 13,115 | 4.93 | 3.97 | +0.97 [0.91, 1.02] |
| 1 | 21–30 | 15,008 | 4.30 | 3.41 | +0.88 [0.82, 0.95] |
| 1 | 31–40 | 17,786 | 3.64 | 2.85 | +0.79 [0.72, 0.86] |
| 1 | 41–50 | 20,856 | 2.94 | 2.35 | +0.59 [0.52, 0.66] |
| 2 | 11–20 | 11,459 | 4.75 | 3.96 | +0.79 [0.72, 0.85] |

This is consistent with the starter hypothesis that CFB has a higher-scoring, more explosive environment (hypothesis 3). **Caveat:** 33% of pooled CFB play mass, and 41–43% within each era, falls in fine state cells with no NFL plays. The reweighted NFL mean represents only the covered part of each bucket. The direction and size of the gap are far beyond what that caveat could plausibly reverse.

### (b) CFBD PPA is biased and era-dependent
- **Mean `ppa` on the same plays is +0.112 (2015–2019) and +0.174 (2021–2025)**, against an empirical EPA of 0.002 and 0.008. PPA credits offenses about 0.14 points per play more than the next-score outcomes support, and that credit grows by 0.06 between eras. A constant offset would cancel in team-vs-team comparisons. An era-dependent one does not cancel across seasons.
- **The largest gaps by |Δ| × n are 1st and 2nd down in the offense's own territory** (61–90 yards to goal). There, PPA exceeds empirical EPA by 0.1–0.4 per play, for example 1st-and-10 at 71–80: Δ −0.12 [−0.13, −0.11], n = 38,764. One positive gap stands out: 1st-and-10 at 41–50, first half, Δ +0.19. The largest per-play gap among high-n buckets is 3rd and 4–6 at 61–70: Δ −0.80 [−0.82, −0.77], n = 4,128.
- **Caveat:** CFBD exposes no per-play EP, so EPA is compared rather than EP. Part of the era difference may also come from the PPA version difference described in §0.

### (c) cfbfastR is close to the empirical values
- **Mean |Δ| is 0.14–0.17**, against 0.42 for NFL. The largest gaps (+0.1 to +0.25) are in own territory (51–90 yards to goal), where cfbfastR is slightly lower than the empirical values.
- **One real outlier:** 1st-and-10 at 21–30 in the last 2:00 of the first half, Δ +0.84 [0.72, 0.97], n = 2,023. This is end-of-half handling, the kind of structure a refit should check.
- **The comparison is in-sample for cfbfastR**, because its model was trained on these same seasons. The close agreement is therefore an upper bound on how well its *design* would do point-in-time. It shows the feature set captures CFB state values well. It does not show the shipped model is leak-free.

### Drift (naive 7-class bucket model)
| Fit | Evaluated on | Log loss | Brier |
|---|---|---|---|
| 2015–2019 | 2015–2019 (in-sample) | 1.314 | 0.660 |
| 2015–2019 | 2021–2025 (out of era) | 1.325 | 0.664 |
| 2021–2025 | 2021–2025 (in-sample) | 1.316 | 0.662 |

At bucket granularity, out-of-era degradation is small: 0.009 log loss (0.7%), and 0.002 Brier against the target era's own fit. The bucket-level 1st-and-10 values agree across eras to within about 0.1 in most bands.

### Sensitivity
- **Garbage time:** including it moves CFB bucket EP by a mean of 0.02 (FBS-FBS). The max is 3.5, in a low-n bucket.
- **Figures:** 12 heatmaps (CFB − NFL and CFB − CFBD, by population and era) are in `derived/gap/v0/fig/`.

## §4 Downstream test design (outline only, not run)

- **Question:** does a better EP source improve team ratings that predict game margins?
- **Inputs:** for each EP source (CFBD PPA; cfbfastR EPA as shipped; a point-in-time refit of the cfbfastR design trained only on seasons before the scored season), compute per-play EPA, then team-season offensive and defensive EPA/play. Ratings are opponent-adjusted with an iterative or ridge adjustment, using regular-season FBS-FBS plays with garbage time excluded.
- **Setup:** for each week W of each season (2015–2019, 2021–2025), fit ratings using only games in weeks before W of the same season. For early weeks, optionally use a prior from the previous season. Predict week-W margins as (offense rating − opponent defense rating), plus home field. Only regular-season FBS-FBS games are scored.
- **Baselines:** the same pipeline using success rate and yards per play in place of EPA/play.
- **Metric:** out-of-sample margin MAE per source, with 95% CIs from a block bootstrap over (season, week) blocks. Report paired differences vs CFBD PPA and vs the success-rate baseline, by era.
- **Point-in-time rule:** every EP model and rating used for week W of season Y sees only data from before that week. The refit EP model sees only seasons before Y.

## §5 Recommendation

**(b) Refit an existing method point-in-time on CFB only.** Use the cfbfastR next-score design: a 7-class XGBoost or multinomial model on time left in the half, yards to goal, distance, down and score differential. Train a separate model for each season Y on 2015…Y−1, skipping 2020, using this project's reconciled play table. Then run the §4 downstream test before considering anything more.

Reasons:
1. **NFL EP is ruled out.** It undervalues CFB opponent-territory states by 0.6–1.0 points, with tight CIs, and the gap is the same in both eras.
2. **CFBD PPA is ruled out as a point-in-time series.**
   - It averages +0.14 points per play above empirical EPA, and the bias grows across eras.
   - CFBD revises historical values; 2% of 2023 plays changed after capture, concentrated on turnovers.
   - It discloses no training window.
3. **A new model design (option c) isn't justified yet.** cfbfastR's feature set already tracks CFB empirical state values to a mean |Δ| of 0.14. The one structured gap found is end-of-half, which a refit of the same design can test directly.
4. **Point-in-time safety is the gap that remains, and it is cheap to close.** Bucket-level drift between eras is small (0.7% log loss), so per-season refits should be stable. That also means the leakage in the shipped cfbfastR model may matter less than suspected. §4 measures it directly.

What would change the call:
- **To (a), use cfbfastR as shipped:** the §4 test shows its margin MAE is within the CI of the point-in-time refit. In that case leakage doesn't matter for ratings.
- **To (c), build a new model:** the refit's calibration on held-out seasons shows systematic residuals by state that the current feature set can't absorb. Candidates are end-of-half, the 2023 clock rule, and team-strength interactions. Another trigger is EP built on this project's data beating the refit cfbfastR design in §4.
- **To stop altogether:** no EP source beats the success-rate and yards-per-play baselines in §4.

### Open items before Phase 1
- FBS-FCS mean empirical EPA is 0.09 (cause unknown).
- 217 1st-and-10 rows at 1–3 yards to goal have suspected reversed `yards_to_goal`.
- The PPA version mix in comparison (b): re-fetch 2019+ `ppa` from the API to put all seasons on one version (about 100 more calls: 6 seasons × ~16 weeks) if (b) is used beyond this report.
- The unverified rule-change years listed in the lit review.
