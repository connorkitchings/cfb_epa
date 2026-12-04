# Project Brief

## Project Name
CFB-native Expected Points (EPA): research first, build only if justified

## Overview
Public EPA models for college football are either NFL-built or one model fit across all history. That second kind can see the future relative to the plays it scores. This project tests whether those models misprice CFB game states enough to matter. If they do, it builds a CFB-specific, point-in-time-safe EP model, where any model scoring season Y is trained only on seasons before Y.

## Key Objectives
- Phase 0: literature review plus an empirical gap test (CFB empirical next-score EP vs nflfastR, CFBD PPA and cfbfastR), ending in a recommendation in `docs/research/phase0-findings.md`.
- Phases 1–5, only if Phase 0 says build: next-score dataset, EP model with per-season refits, calibration, a downstream margin-prediction test, and a versioned per-play export.

## Target Audience
The owner's CFB spread/total betting model (CKsPicks-CFB), which would consume the EP/EPA output read-only.

## Constraints
- Seasons 2015–2019 and 2021–2025. 2020 is skipped everywhere.
- Headline results use regular-season FBS-vs-FBS games. FBS-vs-FCS games are reported separately.
- Source data is read-only. Outputs go only to the project's `cfb-epa` R2 bucket.
- Secrets come from `.env` and are never printed or committed. A missing variable fails loudly.

## Success Metrics
- Phase 0: a reviewed recommendation backed by cited sources and gap estimates with sample sizes and CIs.
- If built: better out-of-sample margin MAE than CFBD PPA and the success-rate baseline (season-week block bootstrap CIs).

## Stakeholders
- Connor Kitchings, project owner
