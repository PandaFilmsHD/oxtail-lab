# Stats research (Dec 2, 2026)

Setup: baseline = copy of analyze.py's recipe (season avg, last 4, xFP with efficiency shrink, Vegas, matchup, trend multiplier). Data 2019-2025 nflverse, weeks 4+, 3+ prior games, all features pregame. Checks: train 2019-23 / test 2024 and 2025, plus leave-one-season-out (LOSO, 7 folds). Numbers are % lower MAE than baseline. Valid = +0.5% in both 2024 and 2025 and better in 6+ of 7 LOSO folds.

## Routes + target share

- Route participation for 2026 is NOT available free week to week. nflverse pbp_participation (the only free source) only posts after the season (2026 file is 404). ftn_charting_2026, NGS and ffopportunity have no routes. Sites that publish routes (PFF, FantasyPoints, Fantasy Footballers TPRR reports) are articles, not feeds.
- Best in-season stand-in: snap % from snap_counts (correlation with true route % in a game: WR 0.98, TE 0.95, RB 0.95).
- LOSO gain on PPR (WR / TE): true route % last game 1.62 / 2.14; snap % last game 1.39 / 1.53; target share season 0.99 / 1.24; WOPR 0.82 / 1.16; air yards share 0.50 / 0.60; TPRR 0.13 / 0.34; YPRR 0.21 / 0.27; Sutphen tier flag 0.60 / 0.13.
- In-season bundle (snap % + target share) gets 93% (WR) and 87% (TE) of what true routes would. TPRR, YPRR, first-read share, WOPR and the Sutphen flag add ~0 once snap % and target share are in (xFP already prices targets and air yards).
- Sutphen tier (snap 60+, target share 18+): WRs projected under 12 beat projection by +1.15 PPR next game (n=1,275, positive every season), mostly from the target share part. Kept as a display badge only.

## Everything else tested

Passed alone: snap % last 1 and last 3 (all positions), RB carry share last 3, vacated carry share, team red-zone plays (RB), QB rush first downs per carry, last season ppg (borderline). Failed (noise): aDOT, RACR, deep target rate, end-zone/inside-10/red-zone target share, goal-line carry share, all NGS and PFR efficiency stats, FTN catchable/contested, team pace, PROE, neutral pass rate, no-huddle, OL sack/QB-hit rate, every opponent stat, spread, total, home, divisional, rest, short week, off bye, dome, wind, cold, West Coast early, practice status, trend terms. Full table: table_all.md, raw: results_*.json.

## What went into the model (production)

scripts/analyze.py usage_adj(), coefficients in data/usage_adj.json, applied to each player's base value right after the trend multiplier:
proj = blend * clip(1 + sum mult*(f - mean), 0.75, 1.30) + sum add*(f - mean)
Features: snap % last game (WR/TE/RB/QB), season target share (WR/TE/RB), RB carry share last 3. Guards: if he left his last game hurt (snaps under half his median), his median stands in, because HURT_LAST already cuts that next game by 23%; target share capped at 30%, carry share at 75%. Refit with those guards on 2019-2025 (prod_check.py). LOSO gain with HURT_LAST in the baseline, all 7 folds positive: WR 1.35%, TE 2.0%, RB 1.3%, QB 0.9%. A +-15% cap was tried and dropped (cost about 40% of the gain). Vacated carry share left out for now (overlaps the backup bump; test the overlap before adding). Props (props_v2) not changed yet: its stage A already has snap % and shares, so refit inside that pipeline before adding.

## Files
build_dataset.py, test_features.py (routes / all / incr), final_package.py (simple), sutphen_check.py, prod_check.py, results_*.json, table_all.md. Raw data in /home/claude/sa_raw, dataset /home/claude/sa_work_ds.parquet (not in repo).
