# Phase 0 findings: CFB-native EPA

**Status: accepted (2026-12-04).** All numbers below come from runs recorded in `cfb-epa` under `derived/`: the play table (`derived/plays/v0/`), the gap test (`derived/gap/v0/`), the gap-test sensitivity checks (`derived/gap/v0/sensitivity/`), the downstream margin and totals tests (`derived/downstream/v0/`, totals under `totals/`) and the cross-check (`derived/qa/`).

Decision log: [`docs/decisions.md`](../decisions.md). Full literature review with every citation: [`phase0-lit-review.md`](phase0-lit-review.md).

**Bottom line. Stop: don't build a Phase 1 EP model.** The pre-registered downstream test (§4) fired its stop rule. cfbfastR EPA as shipped, the best case any point-in-time refit could reach, predicts game margins no better than success rate (ΔMAE −0.02 [−0.20, +0.15] points) or yards per play (−0.02 [−0.17, +0.15]). A second pre-registered check on game totals also stops: cfbfastR beats success rate (−0.23 [−0.32, −0.13]) but not yards per play (−0.05 [−0.12, +0.03]). The stop recommendation is in [`phase0-stop.md`](phase0-stop.md). The state-value findings still hold, and they survive the sensitivity checks:
- NFL EP does not transfer to CFB. CFB EP is 0.5–1.0 points higher on 1st-and-10 in opponent territory, and the gap holds in close games (|closing spread| ≤ 7). It is not a team-strength artifact.
- cfbfastR's CFB-trained values are close to the empirical CFB values: mean |Δ| of 0.14 points.
- CFBD PPA is biased upward by about +0.10 points per play, on one PPA version, in both eras (+0.100 in 2015–2019, +0.109 in 2021–2025). The earlier "the bias grows" finding was a version artifact: the older 2019+ capture undervalued turnovers, which raised its mean by 0.06. CFBD revises historical values after publication.
- Dropping games whose score doesn't reconcile moves no headline number by more than 0.01, although those games are not random (they score 4–9 more points).

## §0 Data quality and reconciliation

### Sources and fetch
| Seasons | Plays | Drives, games |
|---|---|---|
| 2015–2018 | CFBD API `/plays` (cached under `raw/cfbd/`) | CFBD API |
| 2019, 2021–2025 | R2 `cfb-model-data` `raw/plays/` (read-only) | CFBD API |

2020 is skipped everywhere. The CFBD fetch took 91 calls (88 for the main list, 3 for the cross-check) against a monthly limit of 30,000. The follow-up took 103 more: 99 to re-fetch 2019 and 2021–2025 plays for the PPA overlay (the 3 cross-check weeks were already cached) and 4 for `/lines` 2015–2018. The source bucket was unchanged before and after all of the work: 36,138 objects, identical listing.

### 2023 API vs R2 cross-check (weeks 3, 8, 12)
| Item | Result |
|---|---|
| Games | 341. The 197 games in both sources are 172 FBS-FBS and 25 FBS-FCS. The 144 API-only games are all FCS-FCS (or FCS vs non-FBS), and R2 doesn't capture them. |
| Plays matched on `id` | 34,401 |
| API-only plays inside shared games | 0 |
| R2-only plays inside shared games | 47, across 10 games (removed from the API since the R2 capture) |
| Mismatches: scores, period, clock | 0 |
| Mismatches: `ppa` | 681 (2.0%), all value-vs-value, mean \|Δ\| 2.3 points |

**CFBD has revised historical `ppa`.** Values changed on 47% of `Interception`, 56% of `Fumble Recovery (Opponent)` and 67% of `Pass Interception Return` plays, but on only 0.2–2.5% of rushes, receptions, incompletions and sacks. The API values are more negative. Published PPA is therefore not a fixed historical record. In this dataset, the 2015–2018 `ppa` (fetched 2026-12-04) and the 2019+ `ppa` (R2 capture) come from different PPA versions. That mostly affects turnover plays. The PPA overlay below removes it from comparison (b).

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
- **PPA overlay (one version for all seasons).** The play table now carries `ppa_api`, the current API value joined by play `id`. For 2015–2018 it equals `ppa`. It also carries `ppa_r2_capture`, the R2 value (2019+ only). The rebuild changed nothing else: rows, reconciled games and reconcile rates match the previous build exactly in every season.

  | Season | 2019 | 2021 | 2022 | 2023 | 2024 | 2025 |
  |---|---|---|---|---|---|---|
  | `ppa` rewritten since capture | 2,764 | 2,536 | 2,945 | 3,047 | 2,770 | 3,162 |
  | Null `ppa_api` | 32,045 | 38,004 | 38,687 | 37,831 | 38,166 | 39,595 |

  Almost all null `ppa_api` plays were already null in R2: only 57 (2019), 1,117 (2022) and 271 (2024) are newly null (other seasons not broken out). The 17,224 rewritten plays are mostly turnover play types: interception returns, interceptions and opponent fumble recoveries make up 9,410. The rest are incompletions, rushes and sacks, not broken down further. The current API values them 2.3 points lower on average (interception returns −4.46 vs −1.93 in the capture). A play missing from the API gets a null `ppa_api`, never 0.
- **R2 coverage gap (new, open).** The API returns whole games the R2 copy doesn't have. Most are FCS-FCS, which the table excludes anyway. But 7.5k–17.5k plays per season (2019, 2022, 2024 checked) come from FBS-FBS games that R2 lacks entirely. The play source was kept as R2 by design. This doesn't bias the state values, but those games are absent from every analysis here.
- **Reconciliation sensitivity.** Including non-reconciling games changes the headline by ≤ 0.01 everywhere. Pooled FBS-FBS mean Δ: vs NFL +0.179 → +0.178, vs cfbfastR +0.065 → +0.068, vs CFBD −0.101 → −0.103. The 1st-and-10 vs NFL n-weighted Δ goes 0.331 → 0.328. The excluded games are not a random sample, though.

  | Profile (regular season, FBS-FBS + FBS-FCS) | Excluded | Kept |
  |---|---|---|
  | Games | 624 (7.4%) | 7,751 |
  | Mean total points, FBS-FBS | 59.5 | 54.8 |
  | Mean total points, P5-P5 | 61.7 | 53.8 |
  | Mean \|closing spread\|, FBS-FBS | 10.8 | 11.6 |
  | Share by season | 2.3–8.1% (2015–2019), 6.7–16.5% (2021–2025) | |

  Missing-play feeds hit high-scoring games more often, because more scores means more chances to drop a TD, PAT or try row. The exclusion rate is similar across conferences (4.9% SEC to 10.8% MAC; FCS opponents 11.1%). Tables are in `derived/gap/v0/sensitivity/reconcile_profile_*.parquet`.
- **Unresolved:** 217 1st-and-10 rows at 1–3 yards to goal, mostly `Penalty` and 210 of them from 2021 onward, look like reversed `yards_to_goal`. They sit in low-n cells and don't affect the headline, but any future use of the table should check them.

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
  - (b) CFBD `ppa_api` (one PPA version, see §0) vs empirical EPA on the same plays, non-null `ppa_api` only, paired bootstrap. CFBD exposes no per-play EP, so this compares EPA, not EP.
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
| vs CFBD (EPA − `ppa_api`) | 2015–2019 | | 456,628 | −0.090 | 0.264 | |
| vs CFBD (EPA − `ppa_api`) | 2021–2025 | | 415,986 | −0.113 | 0.256 | |
| vs CFBD (EPA − `ppa_api`) | pooled | | 872,614 | −0.101 | 0.253 | |

The CFBD rows are restated on `ppa_api` from the sensitivity run (`derived/gap/v0/sensitivity/overview_nonreconciling.parquet`, non-reconciling excluded). On the old mixed-version `ppa` they were −0.101 / −0.175 / −0.136. Bucket-level CFBD values in `derived/gap/v0/gaps_ranked.parquet` are still from the mixed-version run.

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

### (b) CFBD PPA is biased upward by a roughly constant amount
- **On one PPA version (`ppa_api`), mean PPA is +0.102 (2015–2019) and +0.117 (2021–2025)**, against an empirical EPA of 0.002 and 0.008 on the same plays. The bias is +0.100 and +0.109, which is roughly constant across eras. A constant offset largely cancels in team-vs-team comparisons.
- **The old "+0.11 → +0.17, the bias grows" was a version effect.** On the identical 2021–2025 plays, the older R2 capture averages +0.175 against +0.115 for the current API (415,722 plays). The capture valued the rewritten plays, mostly turnovers, about 2.3 points higher (§0). The 2015–2019 figure also moved, from +0.112 to +0.102, because 2019 is now on the API version.

  | Era (FBS-FBS, headline filters) | Plays | Mean `ppa_api` | Mean `ppa_r2_capture` | Empirical EPA |
  |---|---|---|---|---|
  | 2015–2019 | 456,628 | 0.102 | 0.166 (2019 only, 84,557 plays) | 0.002 |
  | 2021–2025 | 415,986 | 0.117 | 0.174 | 0.008 |

- **Bucket pattern (from the recorded mixed-version run; 2015–2018 values are unaffected by the version change):** the largest gaps by |Δ| × n are 1st and 2nd down in the offense's own territory (61–90 yards to goal), where PPA exceeds empirical EPA by 0.1–0.4 per play.
- **Caveat:** CFBD exposes no per-play EP, so EPA is compared rather than EP. Values are revised after publication, so any PPA used downstream must be stored at capture time.

### Team strength: the NFL gap holds in close games
If the CFB-vs-NFL gap came from strong teams reaching good states, it would shrink when only evenly matched games are kept. It doesn't. Closing spreads cover 99.9% of kept FBS-FBS games. 1st-and-10 Δ (CFB empirical EP − reweighted NFL EP), n-weighted over half × yard band:

| Era | All games | CFB \|spread\| ≤ 7 vs all NFL | CFB and NFL \|spread\| ≤ 7 |
|---|---|---|---|
| 2015–2019 | +0.32 | +0.35 | +0.35 |
| 2021–2025 | +0.34 | +0.39 | +0.39 |
| pooled | +0.33 (n 367,008) | +0.37 (n 163,989) | +0.37 (n 163,989) |

Opponent territory, first half, pooled (Δ [95% CI]):

| Yards to goal | All games | Both \|spread\| ≤ 7 |
|---|---|---|
| 11–20 | +0.95 [0.89, 1.00] | +0.88 [0.80, 0.97] |
| 21–30 | +0.87 [0.81, 0.93] | +0.87 [0.79, 0.96] |
| 31–40 | +0.76 [0.70, 0.83] | +0.74 [0.65, 0.84] |
| 41–50 | +0.57 [0.50, 0.63] | +0.53 [0.44, 0.62] |

The opponent-territory gap shrinks by at most 0.07 points. The one band that moves is own 71–80: −0.10 [−0.14, −0.05] in all games becomes +0.15 [0.08, 0.22] in close games. The negative Δ at the touchback spot was a mismatch effect. Restricting NFL games as well changes nothing. All tables, including second-half and non-reconciling-included versions, are in `derived/gap/v0/sensitivity/first_and_ten_*.parquet`.

### (c) cfbfastR is close to the empirical values
- **Mean |Δ| is 0.14–0.17**, against 0.42 for NFL. The largest gaps (+0.1 to +0.25) are in own territory (51–90 yards to goal), where cfbfastR is slightly lower than the empirical values.
- **One real outlier:** 1st-and-10 at 21–30 in the last 2:00 of the first half, Δ +0.84 [0.72, 0.97], n = 2,023. This is end-of-half handling; any future use of cfbfastR state values near the end of a half should check it.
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
- **Team strength and reconciliation:** see "Team strength" above and "Reconciliation sensitivity" in §0.
- **Figures:** 12 heatmaps (CFB − NFL and CFB − CFBD, by population and era) are in `derived/gap/v0/fig/`.

## §4 Downstream margin and totals tests (run)

**Question:** does an EP source give team ratings that predict game margins better than plain success rate or yards per play? cfbfastR as shipped is in-sample on these seasons, so it is the upper bound for any point-in-time refit of its design.

**Method** (pre-registered in `decisions.md`):
- **Plays:** regular-season scrimmage rush/pass plays in FBS-FBS and FBS-FCS games, garbage time excluded, all games regardless of reconciliation. Only plays where both `ppa_api` and cfbfastR `EPA` exist are used, so all sources see identical plays.
- **Ratings:** for each season and week W (5 to the last regular week), z-score each metric on that season's plays before week W. Then fit ridge offense/defense/home-field effects on team-game means (λ = 2.0, shared).
- **Prediction:** predicted margin = a × (net rating difference) + b × home, with (a, b) fit on earlier weeks only.
- **Scoring:** regular-season FBS-FBS games 2016–2019 and 2021–2025; 2015 is burn-in.
- **CIs:** bootstrap over (season, week) blocks, B = 2000.

| Source | MAE pooled (4,855 games) | 2016–2019 (2,145) | 2021–2025 (2,710) |
|---|---|---|---|
| CFBD PPA (`ppa_api`) | 13.37 | 13.75 | 13.07 |
| cfbfastR EPA (as shipped) | 13.45 | 13.90 | 13.10 |
| Success rate | 13.47 | 13.80 | 13.21 |
| Yards per play | 13.47 | 13.68 | 13.30 |

Paired ΔMAE (source − baseline), 95% CI:

| Comparison | Pooled | 2016–2019 | 2021–2025 |
|---|---|---|---|
| cfbfastR − success rate | −0.02 [−0.20, +0.15] | +0.10 [−0.18, +0.40] | −0.11 [−0.32, +0.10] |
| cfbfastR − yards per play | −0.02 [−0.17, +0.15] | +0.22 [+0.01, +0.44] | −0.20 [−0.41, +0.04] |
| CFBD − success rate | −0.10 [−0.28, +0.07] | −0.04 [−0.33, +0.26] | −0.14 [−0.35, +0.07] |
| CFBD − yards per play | −0.09 [−0.23, +0.05] | +0.08 [−0.10, +0.26] | −0.23 [−0.43, −0.02] |
| cfbfastR − CFBD | +0.08 [−0.01, +0.16] | +0.14 [+0.03, +0.26] | +0.03 [−0.09, +0.14] |

**Verdict: STOP.** cfbfastR doesn't beat either baseline (both pooled CIs straddle 0). All four sources are within 0.1 points of each other, and the CI half-width is about 0.17 points. CFBD's one clean win (vs yards per play, 2021–2025) isn't a win over both baselines, and under the pre-registered rule no other axis overrides the verdict.

**Pairing cost:** requiring both EP values drops 0.2–0.3% of eligible plays in 2015–2019, 6.3–6.5% in 2021–2022 (mostly no cfbfastR join) and 1.4–2.5% in 2023–2025.

### Totals check

**Question:** do the same ratings predict game totals (home + away points) better from an EP source? A total adds both teams' scoring together rather than setting one side against the other, so EP could help there even though it doesn't help margins. Totals are also the known weak spot of ckspicks-cfb V5. Pre-registered in `decisions.md` ("Downstream totals check") before the run. Outputs are in `derived/downstream/v0/totals/`.

**Method:** the plays, ratings, games, scored set and bootstrap are the same as for margins. The total index is t = (off_home + def_away) + (off_away + def_home): both offense ratings minus both defense ratings, with defense measured as quality (`def` > 0 is a worse defense). Predicted total = c × t + d, with (c, d) per source fit by OLS with an intercept on earlier weeks only. The stop rule is the same as for margins. A walk-forward mean-total row (the mean of all earlier totals) is shown as context and is outside the rule.

| Source | Total MAE pooled (4,855 games) | 2016–2019 (2,145) | 2021–2025 (2,710) |
|---|---|---|---|
| CFBD PPA (`ppa_api`) | 13.58 | 13.94 | 13.29 |
| cfbfastR EPA (as shipped) | 13.50 | 13.92 | 13.17 |
| Success rate | 13.73 | 14.12 | 13.41 |
| Yards per play | 13.54 | 13.91 | 13.26 |
| Mean total (context only) | 14.20 | 14.78 | 13.75 |

Paired ΔMAE (source − baseline), 95% CI:

| Comparison | Pooled | 2016–2019 | 2021–2025 |
|---|---|---|---|
| cfbfastR − success rate | −0.23 [−0.32, −0.13] | −0.21 [−0.36, −0.05] | −0.25 [−0.37, −0.12] |
| cfbfastR − yards per play | −0.05 [−0.12, +0.03] | +0.01 [−0.11, +0.13] | −0.09 [−0.19, +0.02] |
| CFBD − success rate | −0.15 [−0.25, −0.05] | −0.18 [−0.36, −0.01] | −0.12 [−0.26, +0.00] |
| CFBD − yards per play | +0.03 [−0.04, +0.11] | +0.03 [−0.09, +0.15] | +0.03 [−0.06, +0.13] |
| cfbfastR − CFBD | −0.08 [−0.12, −0.03] | −0.02 [−0.08, +0.05] | −0.12 [−0.18, −0.07] |
| Yards per play − success rate | −0.18 [−0.29, −0.08] | −0.21 [−0.40, −0.02] | −0.16 [−0.29, −0.03] |

Calibration on scored games (SD of predicted vs actual totals; slope of actual on predicted, OLS with intercept):

| Source | SD predicted (pooled) | SD actual | Slope pooled | Slope 2016–2019 | Slope 2021–2025 |
|---|---|---|---|---|---|
| CFBD PPA | 6.25 | 17.92 | 0.87 | 0.95 | 0.76 |
| cfbfastR EPA | 6.37 | 17.92 | 0.88 | 0.94 | 0.80 |
| Success rate | 5.42 | 17.92 | 0.85 | 0.93 | 0.74 |
| Yards per play | 6.57 | 17.92 | 0.85 | 0.94 | 0.75 |

**Verdict: STOP.** cfbfastR beats success rate on totals with a clear margin, but not yards per play, and the rule requires both. Success rate is the weak baseline here: it is the worst source on totals in both eras, and yards per play beats it by about as much as cfbfastR does. Among sources that measure yardage, cfbfastR beats CFBD PPA (ΔMAE −0.08 [−0.12, −0.03]) but is no better than yards per play. Every source beats the mean-total baseline by only 0.5–0.7 points, and predicted totals spread far less than actual totals (SD about 6 points against 18). Slopes are near 1 in 2016–2019 and about 0.75–0.80 in 2021–2025, so recent predictions are slightly too spread out for every source alike.

**Pace limit:** the per-play metrics carry no pace (plays per game), which matters more for totals than for margins. Every source has the same handicap, so the paired comparison is unaffected, but absolute total MAE is worse than a model with pace would reach.

## §5 Recommendation

**Stop.** Don't build the Phase 1 point-in-time refit. The pre-registered stop rule fired (§4): the refit's ceiling, cfbfastR as shipped, is no better at predicting margins than success rate or yards per play. The pre-registered totals check stops too: cfbfastR beats success rate on totals but not yards per play. The reasoning and what would reopen the question are in [`phase0-stop.md`](phase0-stop.md).

What Phase 0 still establishes, for any future use of CFB state values:
1. **NFL EP is ruled out.** It undervalues CFB opponent-territory states by 0.5–1.0 points with tight CIs, in both eras and in close games.
2. **CFBD PPA is biased by about +0.10 per play and is not a fixed record.** The bias is roughly constant across eras on one version, but values are rewritten after publication (17,224 turnover plays since the R2 capture). Any PPA used must be captured and stored at the time of use.
3. **cfbfastR as shipped is the closest public match to empirical CFB state values** (mean |Δ| 0.14). It is in-sample, so not point-in-time. That is acceptable for descriptive work and doesn't matter for margin ratings.
4. **For team ratings, use success rate or yards per play; for totals, prefer yards per play.** They are as accurate here, need no model and can't be revised. On totals, yards per play matches cfbfastR and beats success rate by 0.18 [0.08, 0.29] points.

The earlier recommendation, (b) refit the cfbfastR design point-in-time, is withdrawn. It was conditional on §4, and §4 says the refit can't pay off for ratings.

### Open items
- FBS-FCS mean empirical EPA is 0.09 (cause unknown).
- 217 1st-and-10 rows at 1–3 yards to goal have suspected reversed `yards_to_goal`.
- R2 lacks some FBS-FBS games that the API has (7.5k–17.5k plays per season checked; §0).
- Resolved: the PPA version mix in comparison (b), via the `ppa_api` overlay (§0, §3(b)).
- The unverified rule-change years listed in the lit review.
