# Phase 0 stop recommendation: no Phase 1 refit

**Status: accepted (2026-12-04).** This replaces `phase1-plan.md`. The pre-registered stop rule in [`docs/decisions.md`](../decisions.md) ("Downstream margin test: pre-registered stop rule") fired, and so did the totals rule ("Downstream totals check: pre-registered stop rule"), so no refit plan is written. Full results are in [`phase0-findings.md`](phase0-findings.md) §4. Outputs are in `cfb-epa` under `derived/downstream/v0/`.

## The rule and the result
The rule was fixed before the run. cfbfastR EPA as shipped had to beat **both** success rate and yards per play: the pooled paired margin-MAE difference needed a 95% (season, week) block-bootstrap CI entirely below 0. cfbfastR as shipped was trained on these same seasons, so it is the best case any point-in-time refit of its design could reach.

| cfbfastR vs | ΔMAE (points) | 95% CI | Games |
|---|---|---|---|
| success rate | −0.020 | [−0.198, +0.150] | 4,855 |
| yards per play | −0.017 | [−0.174, +0.151] | 4,855 |

**Verdict: STOP.** cfbfastR doesn't beat either baseline. All four sources land within 0.1 points of each other: pooled MAE is 13.37 (CFBD `ppa_api`), 13.45 (cfbfastR), 13.47 (success rate) and 13.47 (yards per play).

### Totals
A second check used the same rule, ratings and games, with total points (home + away) as the outcome. It was pre-registered before the run ("Downstream totals check" in `decisions.md`). The total index is both offense ratings minus both defense ratings, and predicted total = c × index + d, fit on earlier weeks only.

| cfbfastR vs | Total ΔMAE (points) | 95% CI | Games |
|---|---|---|---|
| success rate | −0.228 | [−0.322, −0.134] | 4,855 |
| yards per play | −0.047 | [−0.124, +0.032] | 4,855 |

**Verdict: STOP.** cfbfastR beats success rate on totals but not yards per play, and the rule requires both. Pooled total MAE is 13.50 (cfbfastR), 13.54 (yards per play), 13.58 (CFBD `ppa_api`), 13.73 (success rate) and 14.20 for a walk-forward mean total (context only).

## What this means
- **A better EP model wouldn't improve ratings.** A refit's ceiling is cfbfastR as shipped, and that ceiling is no better at predicting margins than a success-rate or yards-per-play rating built the same way. Even a perfect point-in-time refit would add leakage-free EP, not margin accuracy.
- **No EP source clears the bar.** CFBD PPA (`ppa_api`) is nominally best pooled (−0.10 vs success rate [−0.28, +0.07], −0.09 vs yards per play [−0.23, +0.05]). Its one clean win is against yards per play in 2021–2025 (−0.23 [−0.43, −0.02]), not against both baselines. As pre-registered, no other axis overrides the rule.
- **Detectable difference.** The pooled CIs rule out a cfbfastR advantage over either baseline larger than about 0.2 points of MAE (lower bounds −0.20 and −0.17); a smaller advantage can't be ruled out. On totals, they rule out an advantage over yards per play larger than about 0.12 points (lower bound −0.124).
- **Totals don't change the answer.** EP does help totals relative to success rate (−0.23 points), but yards per play gets nearly all of that gain without a model (yards per play − success rate: −0.18 [−0.29, −0.08]). Every source beats a plain mean total by only 0.5–0.7 points, and predicted totals have an SD of about 6 points against 18 for actual totals. The ratings carry no pace (plays per game), which limits all sources equally. A totals model would gain more from pace than from a better per-play value.

## Recommendation
1. **Don't build Phase 1** (the point-in-time cfbfastR refit). Close the EPA project at Phase 0.
2. **For team ratings**, use success rate or yards per play (for totals, yards per play, which beats success rate there). They are free, point-in-time by construction (no model, no revisions) and as accurate here as any EP source. If an EP input is wanted anyway, CFBD PPA (`ppa_api`) did no worse. But it's revised after publication, so any value used must be captured and stored at the time it's used.
3. **Option (a), an existing model as-is, only for non-rating uses.** If a use needs per-state values (for example, fourth-down or play-level analysis), cfbfastR as shipped tracks empirical CFB state values most closely (§3(c), mean |Δ| 0.14). It is in-sample on 2015–2025, so it isn't point-in-time. No such use is in scope now.

## What would reopen this
- A downstream use other than margin or totals prediction that needs per-state values and has its own pre-registered test.
- A rating method where EP enters differently (e.g. opponent-adjusted per-possession EPA, or a prior carried across seasons) that is pre-registered and shows success rate failing first. The current test held the rating method fixed across sources. It didn't search for a method that favours EP, and shouldn't be re-run until one wins.

## Limits of the test
- Ratings use only the current season (weeks before W), scored from week 5, with no preseason prior. Early-week ratings are noisy for every source alike.
- Plays are scrimmage rush/pass plays with both `ppa_api` and cfbfastR `EPA` present, garbage time excluded. The pairing drops 0.2–0.3% of eligible plays in 2015–2019, 6.3–6.5% in 2021–2022 (mostly no cfbfastR join) and 1.4–2.5% in 2023–2025.
- λ = 2.0 was fixed in advance and shared by all sources. It wasn't tuned, by design, so a different λ could shift absolute MAE. The paired comparison is the quantity of interest.
