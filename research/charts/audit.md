# Betting research audit (2026-12-05)

Recomputed from saved CSV/parquet (kal_rows.csv.gz, rain_props/bets.csv.gz, wx_rb/rb_bets.csv.gz, rain_props/wx_games.csv, nflverse weekly stats in /home/claude/rpdata, wx_score/tg_lab.parquet, refs/walkforward_bets.csv.gz). ROI = profit / stake incl. Kalshi taker fee. CIs = bootstrap over games.

DROP if n < 30 (bets or games) or not reproducible.

| # | Claim | Claimed | Verified | n | Seasons | Verdict | Caveat |
|---|---|---|---|---|---|---|---|
| 1a | Weather unders ROI, 1 day out | +17.7% | +16.6% | 106 | 2025-2026 | ADJUST: +16.6% (n=106) | +17.7% (n=105) came from the older wx_lead run whose rows live only in /tmp; the saved kal_rows dataset that every other number uses gives +16.6%. |
| 1b | ROI 2 days out | +19.3% | +19.3% | 128 | 2025-2026 | OK | Best lead time. 2025 +21.7% (n=65), 2026 +16.8% (n=63). 15 of the 128 are preseason games; without them +19.7% (n=113). |
| 1c | ROI 3 days out | +15% | +15.0% | 120 | 2025-2026 | OK | Holds in both seasons (+16.5 / +13.3). |
| 1d | ROI 4 days out | +14.2% | +14.2% | 90 | 2025-2026 | OK | Range includes zero; label as weaker. |
| 1e | ROI 5 days out | +9.8% | +9.8% | 76 | 2025-2026 | OK | Range includes zero; forecasts 5 days out are noisy. |
| 1f | ROI 6 days out | +11.8% | +11.8% | 43 | 2025-2026 | OK | Smallest lead-time sample (n=43); range includes zero; 2026 only +5%. |
| 1g | Average price | ~60.5c | 60.5-60.7c (62.2c with fee) | 128 | 2025-2026 | OK | Fee adds ~1.7c, so you need to win about 62% just to break even. |
| 1h | Overall hit rate / n | (not given) | Headline (2 days out): 128 bets, 74.2% won, +19.3%. All leads pooled: 563 bets on 198 games, 71.8% won, +15.2% | 128 | 2025-2026 | OK | Pooled numbers count the same game up to 6 times, so use one lead time (2 days) as the headline n. |
| 2a | Rain + wind | +34% | +33.8% | 24 | 2025-2026 | DROP | n=24 is under 30. If you want a rain bar, use 'rain in the forecast (with or without wind): +27.2%, n=49, 79.6% won'. |
| 2b | Rain only | +21% | +20.9% | 25 | 2025-2026 | DROP | n=25 is under 30 and the range includes zero. Merge it with rain+wind (see 2a). |
| 2c | Wind only | +14% | +14.3% | 79 | 2025-2026 | OK | Real sample but range includes zero; 2026 only +8%. |
| 2d | Totals that already fell 2+ points | +42% | +42.0% | 32 | 2025-2026 | DROP | Number checks out at 2 days out, but the same filter 1 day out gives +19.3% (n=34), no better than the base rule. That makes it look like a lucky slice; don't put it on a public graphic. |
| 2e | Over after forecast clears | -16.5% | -16.5% | 59 | 2025-2026 | OK | Buying the over at the 50c line 1 day out after a 3-4 day storm forecast went away. Range includes zero, so say 'don't chase the over', not 'fade it'. |
| 3a | QB pass yds in rain | -12% | -12.1% | 155 | 2009-2025 | OK | Rain = 2mm+ actually measured during the game (hindsight), compared with dry calm games. Vegas already prices some of it (-9.8% after adjusting for the total); a separate team-level build gives -10.4%. |
| 3b | QB pass TDs in rain | -20% | -20.1% | 155 | 2009-2025 | OK | Mostly happens when it's rainy AND windy (-29%); rain with no wind is only about -11% and could be zero. |
| 3c | RB carries in rain | +5-7% | +7.0% per RB (player level), +5.0% team RB carries | 154 | 2009-2025 | OK | Use one number: +7% per RB (or +5% team-wide). Like the QB numbers, this is mostly from rain+wind (+10%); rain without wind is about +3%. |
| 3d | D/ST fantasy pts in rain | +8% | +8.4% | 195 games (390 team-games) | 2012-2026 regular season | OK | DraftKings scoring, measured after accounting for the Vegas total/spread (raw gap is +14%). Odd detail: in rain+wind it's only +4% and not significant. |
| 3e | Kicker fantasy pts in rain | -6.5% | -6.5% | 195 games (390 team-games) | 2012-2026 regular season | OK | After accounting for the Vegas lines; raw gap is about -10%. Mostly fewer/missed extra points. |
| 3f | Kicker fantasy pts, rain + wind 10+ | -10% | -9.9% | 80 games (160 team-games) | 2012-2026 regular season | OK | Label it 'rain AND wind 10+'. Wind alone (15+ mph, dry) is -6.4%. |
| 3g | Kicker fantasy pts in snow | -16% | -15.8% | 30 games (60 team-games) | 2012-2026 regular season | OK | Exactly at the 30-game limit. FG makes in snow show no drop in 2021-25, so call it a small sample. |
| 3h | Game points vs closing total, rain/wind games | (new) | Rain 0.5mm+ or wind 10+ (no snow): 1.5 pts under the total on average, 57.0% went under (n=1146). Rain 2mm+: 3.0 pts under, 60.9% under (n=229). Rain + wind 10+: 3.8 pts under, 64.3% under (n=184). Dry calm games: 1.1 pts OVER, 48.2% under (n=2093) | 1146 | 2009-2026 (2026 thru wk 12) | OK | Uses weather measured during the game, so it includes surprise rain the line never saw. That inflates the under rate; don't present it as a betting record. Breakeven at -110 is 52.4%. |
| 4a | QB pass TDs under (50-70c rung), rain 60%+ | +29% | +28.6% | 28 (18 games) | 2025-2026 (24 of 28 bets in 2026) | DROP | n=28 bets from only 18 games, almost all 2026. The same bet in normal weather: -1%. |
| 4b | QB pass yds under, 50c rung, rain 70%+ | +47% | +47.2% | 18 (10 games) | 2025-2026 | DROP | n=18 bets in 10 games. At rain 60%+ the same bet is only +9% (n=31), and 1-2 days out it's +15%, so the 70% cutoff looks hand-picked. |
| 4c | QB pass yds under, wind 15+ | +46% | +46.4% | 14 (7 games) | 2025 only | DROP | 14 bets, 7 games, all 2025, range includes losing money. |
| 4d | Bell-cow RB rush yds under, rain 60%+ | ~+30%, n=42 | +29.6%, n=42 | 42 (28 games) | 2025-2026 (30 of 42 in 2026) | OK | Holds only for the 50c rung bought 1-2 days out (3-24h out: +32%, n=31; 60c rung: +19%, range includes zero). Bell cow = 60%+ of RB carries or 15+ carries/game. Only 28 games, so it's borderline. |
| 4e | WR unders and overs in rain = no edge | no edge | no edge | 194 (21 games) | 2025-2026 | OK | WR catches+yds under, rain 60%+, 3-24h out: +1.2% (n=194, range -16% to +19%); 1-2 days out: -15%. Overs lose (-10%). Only 21 games underneath it. |
| 5 | Refs: no edge (walk-forward <= +0.6%) | <= +0.6% | best of 26 strategies +0.61% (n=1186, 52.7% win, p=0.84); 24 of 26 lose money | 1186 | 2012-2025 (crew stats from prior seasons only) | OK | Bets at -110 against closing totals/spreads. Refs do have stable habits (holding calls, flags), but that doesn't turn into points vs the line. |

## Chart data (in audit.json -> chart_data)

### Points vs closing total, measured weather, 2009-2026

| Bucket | Games | Avg pts vs total | % under |
|---|---|---|---|
| dry_calm | 2093 | +1.07 | 48.2 |
| wind_10_14_dry | 520 | -1.88 | 58.6 |
| wind_15plus_dry | 119 | +0.27 | 48.3 |
| light_rain_0.5_2mm_calm | 190 | +0.50 | 52.7 |
| rain_2mm_plus_calm | 133 | -1.25 | 54.6 |
| rain_0.5mm_plus_and_wind_10plus | 184 | -3.77 | 64.3 |
| snow | 40 | +3.28 | 41.0 |
| ALL_rain_or_wind10_nosnow | 1146 | -1.49 | 57.0 |
| rain_2mm_plus_any_wind | 229 | -2.99 | 60.9 |
| recent_2021_2026_rain_or_wind10 | 401 | -1.99 | 60.6 |
| recent_2021_2026_dry_calm | 608 | +0.91 | 48.4 |

Hindsight weather: includes surprise rain the line never saw.

### QB pass yds vs own season avg, 2009-2025

| Bucket | Games | Ratio | vs dry calm |
|---|---|---|---|
| dry_calm | 1399 | 0.987 | +0.0% |
| light_rain_0.5_2mm | 212 | 0.942 | -4.6% |
| rain_2_4mm | 86 | 0.894 | -9.4% |
| heavy_rain_4mm_plus | 69 | 0.837 | -15.2% |
| rain_2mm_plus | 155 | 0.868 | -12.1% |
| rain_2mm_plus_wind10 | 78 | 0.836 | -15.3% |
| rain_2mm_plus_calm | 77 | 0.899 | -8.9% |
| wind_15plus_dry | 112 | 0.914 | -7.4% |
| snow | 40 | 0.875 | -11.3% |

## Other flags

- scripts/wx_cards.py footer says 'NFL games since 2016' but the player-effect numbers come from 2009-2025 (kicker/DST 2012-2026); fix the footer.
- scripts/wx_cards.py default roi dict {rain_wind:34, rain:21, wind:14} feeds the public card; 2 of those 3 are n<30.
- Kalshi samples include ~15 preseason games (2 days out); excluding them changes the headline from +19.3% to +19.7%.
- Wind 15+ dry games did NOT go under historically (avg +0.3 pts vs total, 48% under, n=119), even though 10-14 mph wind did (-1.9 pts, 59% under, n=520). Don't make 'stronger wind = bigger under' graphics.
