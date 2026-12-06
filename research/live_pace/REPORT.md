# Live pace / game-flow model: does watching the game help?

**Short answer: barely. Pace and flow make the forecast slightly better, but Kalshi's live prices are better than both our current sim and the pace version. Neither made money against real Kalshi prices. Don't fire live game-line bets off model-vs-market gaps.**

## What was tested
- nflverse play-by-play 2016-2026 (2,941 games) with closing total/spread, roof, wind, rain.
- Snapshots every 5 game-minutes (55 to 5 minutes left): score vs pregame pace, plays/min, yards/play, EPA/play, success rate, turnovers, sacks, red-zone trips, short-field points, return TDs, margin, time left, line, roof, wind, rain.
- Baseline ("prod") = what `live_kalshi.team_rem` produces today (coefficients fit on 2016-25, so partly in-sample: a head start).
- Model: ridge Poisson multiplier on prod per checkpoint, walk-forward (each season 2019-2025 predicted from earlier seasons only). 21,560 test snapshots, 1,960 games.
- "live" variant = only ESPN box-score inputs (plays, yards, turnovers, sacks). "full" adds EPA, success rate, red zone, short fields, return TDs.

## Totals, out of sample (2019-2025)
| | prod | pace (live) | pace (full) |
|---|---|---|---|
| MAE, rest-of-game points | 7.64 | **7.57** (-0.9%) | 7.57 |
| O/U log-loss | 0.6043 | **0.6005** | 0.6010 |

Small, real gain, biggest from end of Q1 to mid Q3, near zero in Q4.
Early scoring pace alone predicts almost nothing: each point above pregame pace adds 0.04-0.08 rest-of-game points (correlation 0.01-0.05). With yards/play in the model, points without matching yards push the forecast down (lucky scoring regresses). A CIN@CLE-type start (21 pts in 7 min on ~225 yds) moves the forecast up ~9% (~3.5 pts); the same score on 100 yds moves it down 3%. In games 14+ over pace at half (n=140), prod under-forecast the rest by 0.7 pts; pace got it to -0.2.

## Against real Kalshi prices (2025-26 hourly candles, 455 games)
Log-loss at the same moments: **market 0.484**, pace 0.494, prod 0.496. The market wins every quarter. Only exception: games 14+ over pace (39 games) where Kalshi overpriced overs (69c vs 64% hit), too few to bet.

| rule (edge >= 5c after taker fee) | n | ROI | 95% range |
|---|---|---|---|
| totals, prod (current) | 318 | **-9.2%** | -21.5% to +4.0% |
| totals, pace | 314 | +1.4% | -11.2% to +14.4% |
| totals, pace, <=55c | 296 | +1.3% | -13.8% to +16.4% |
| totals, pace, every game-hour | 456 | -4.7% | -16.1% to +7.2% |
| moneyline, prod | 200 | -0.4% | -14.4% to +14.0% |
| moneyline, pace | 190 | -7.1% | -21.5% to +7.0% |

10c edge requirement didn't help (pace -8.6%).

## Moneyline / spread
Flow adds almost nothing beyond score + clock + spread (win log-loss 0.4703 -> 0.4694; margin MAE 7.28 -> 7.25). EPA/play difference is the only flow stat that clearly helps (~+1 pt margin per SD at half, +2 at end Q3) and ESPN doesn't give it live.

## Player yardage (end Q1 / half / end Q3)
| stat | n | MAE prod -> flow | log-loss prod -> flow |
|---|---|---|---|
| pass yds | 12,168 | 45.0 -> **43.3** | 0.631 -> 0.615 |
| rush yds | 39,627 | 11.83 -> 11.78 | 0.438 -> 0.437 |
| rec yds | 83,430 | 13.14 -> 13.14 | 0.453 -> 0.453 |

QB pass attempts so far vs his normal is the one strong signal (+13% second-half yards per SD at half). Kalshi (2026, 178 games): market beats both (0.420 vs 0.439/0.438). **Live pass-yard bets lose: prod -12.3% (n=1,470, range -21% to -3%), flow -16%.** Rush yds ~-2%. Rec yds at 12c+ edge and <=55c: +6%/+9% but ranges include zero.

## Live features ranked (rest-of-game points per +1 SD; end Q1 / half / end Q3)
1. Yards per play (both teams): +1.6 / +0.6 / +0.7
2. Rain: -1.0 / -0.6 / -0.4 (line under-adjusts for rain)
3. Pregame total: -0.7 / -0.5 / -0.6
4. Wind: -0.8 / -0.4 / -0.2
5. Points vs pace, yards held equal: -0.9 / -0.1 / -0.3
6. Plays per minute: +0.8 / +0.3 / +0.2
7. Sacks: -0.3 / -0.3 / -0.4
8. Margin, roof, spread, turnovers: <= 0.5 each (turnovers ~0)

## Recommendation: don't ship as a betting rule; ship only as a guard
1. Live game-line bets tracked-only (done 2026-12-06: `POST_GAMES = False` in scripts/live_kalshi.py).
2. If tracking continues, multiply `team_rem` by `PaceModel().total_mult(box)` (model.py, coefs.json; multiplier ~0.87-1.07).
3. Never take a live total whose edge comes mostly from the score moving unless the pace-adjusted sim agrees.
4. Live pass-yard picks off (already not posted; POST_PLAYERS = False).

Caveats: prod coefficients partly in-sample; Kalshi candles hourly (few price points per game); player backtest uses a 6-game average as pregame projection.

Rerun: `python -I research/live_pace/build.py RAW WORK`, then `fit_eval.py WORK`, `fit_players.py WORK`, `kalshi_bt.py WORK RAW/games.csv`, `kalshi_players.py WORK RAW`.
