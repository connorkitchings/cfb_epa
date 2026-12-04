# Project Charter

## Purpose
Decide, with evidence, whether CFB needs its own point-in-time-safe expected-points model, and build one only if the evidence says so.

## Scope
- **In:** CFB play-by-play for 2015–2019 and 2021–2025 (CFBD API and the read-only R2 raw captures), next-score labeling, an empirical comparison against nflfastR, CFBD PPA and cfbfastR EP, and a downstream test design.
- **Out:** 2020; FCS-vs-FCS games; any model code before the Phase 0 review; writes to source buckets; R.

## Phases
0. Research and gap test → `docs/research/phase0-findings.md` (review gate)
1. Next-score dataset with reconciliation and data-quality report
2. EP model: multinomial logistic with splines first, then gradient boosting; per-season point-in-time refits
3. Calibration by state bucket on held-out seasons
4. Downstream margin-prediction test against the success-rate and yards-per-play baselines
5. Per-play EP/EPA export keyed by provider play ID, versioned by training window

## Hard Constraints
Point-in-time safety; 2020 skipped; FBS-FBS headline with FBS-FCS reported separately; read-only sources; secrets only in `.env`; no local data directory; plain scripts plus a small package (`src/cfb_epa`).

## Decision Log
`docs/decisions.md`

## Owner
Connor Kitchings
