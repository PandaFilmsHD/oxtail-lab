# Bad-weather history, Week 13 2026 weather games

Built 2026-12-05 from nflverse weekly stats + play-by-play (2016 through 2026 week 12). Forecast snapshot: data/wx_now.json at 2026-12-05T08:42:23.555482+00:00.

## Forecast right now

| Game | Rain % | Wind mph | Snow |
|---|---|---|---|
| JAX@CHI | 98 | 6 | False |
| CIN@CLE | 96 | 11 | False |
| HOU@PIT | 97 | 13 | False |
| WAS@TEN | 92 | 16 | False |
| MIA@DEN | 0 | 7 | True |

Note: MIA@DEN now shows snow, 0% rain, 7 mph wind. Snow games are left out of the bad-weather sample, so the numbers below for MIA/DEN players are about rain/wind history, which may not fit Sunday. Only WAS@TEN is forecast at 15+ mph; the others are a rain story.

## Definitions

- **bad**: outdoor (roof not dome/closed), not snow, and (rain in nflverse pbp weather text OR wind >= 15 mph)
- **rain**: pbp weather condition text (before "Temp:") matches rain/shower/drizzle/storm/thunder/mist, excluding forecast words (chance, threat, forecast, possible, likely, later); ERA5 precip >= 2 mm only if text missing
- **snow**: text matches snow/flurries/sleet/wintry/freezing (ERA5 snow >= 0.5 cm if text missing); excluded from both bad and normal
- **wind**: nflverse schedule wind; else parsed from weather text; else ERA5 mean wind
- **normal**: all other games (outdoor normal + indoor), restricted to the seasons the player had a bad-weather game
- **sample**: REG+POST 2016 through 2026 week 12; QB games need >= 10 attempts; RB/WR/TE any game with a stat line
- **league_pos_change**: regulars only (season avg QB att>=20, RB car>=8, WR tgt>=4, TE tgt>=3): bad-weather actual vs same player-season normal average
- **% change**: bad-weather average / normal average - 1. Completion % also shown as a difference in points (cmp_pct_diff_pts in the JSON). Blank % = normal-game average too small to compare (e.g. a RB with ~0 rec yds).
- **QB/RB condition charts** (qb_conditions.json, rb_conditions.json): 2024-2026 only; same game labels, but split into indoor / outdoor normal / rain / wind 15+ (rain wins if both). Small sample = under 40 dropbacks (QB) or 40 touches (RB).
- Weather labels: nflverse schedule roof + wind, and the pbp `weather` text (the "rain" word is read only from the condition part, before "Temp:"). This text is filled in by the stadium and is spotty: only ~150 rain games in 2016-2026. ERA5 reanalysis (research/rain_props/wx_games.csv) is used only when the text or wind is missing. The older repo studies (hist_effects.py) used ERA5 precip >= 2 mm instead, so counts will differ a bit.
- Caveat: these are raw averages, not adjusted for opponent, game script or role changes. With n under ~8 a single game swings everything.

## League-wide change in bad weather (regulars, vs same player-season normal)

| Pos | Stat changes | player-games |
|---|---|---|
| QB | passing_yards -9.3%, passing_tds -13.1%, cmp_pct -3.5% | 679 |
| RB | carries +1.7%, rushing_yards -0.3%, receiving_yards -9.9% | 844 |
| WR | targets -3.5%, receiving_yards -10.6% | 1556 |
| TE | targets -2.7%, receiving_yards -11.4% | 656 |

## Team points scored, bad weather vs normal

| Team | 2016-26 bad (n) | normal | change | 2024-26 bad (n) | normal | change |
|---|---|---|---|---|---|---|
| CHI | 16.4 (18) | 21.1 | -22.1% | 17.0 (3) small sample | 24.0 | -29.2% |
| CIN | 20.6 (15) | 23.1 | -10.9% | 15.5 (2) small sample | 27.1 | -42.8% |
| CLE | 19.0 (41) | 20.0 | -5.3% | 14.8 (12) | 16.8 | -12.1% |
| DEN | 13.9 (19) | 21.2 | -34.1% | 15.3 (3) small sample | 23.4 | -34.5% |
| HOU | 14.0 (10) | 22.1 | -36.7% | 24.0 (3) small sample | 23.7 | +1.4% |
| JAX | 21.1 (27) | 21.4 | -1.2% | 27.8 (9) | 24.1 | +15.2% |
| MIA | 21.4 (33) | 21.3 | +0.5% | 21.2 (5) | 18.9 | +12.3% |
| PIT | 20.6 (28) | 22.5 | -8.3% | 20.8 (6) | 22.4 | -6.8% |
| TEN | 15.0 (12) | 21.7 | -31.0% | 11.0 (3) small sample | 18.5 | -40.7% |
| WAS | 20.2 (22) | 21.3 | -5.1% | 28.0 (3) small sample | 24.3 | +15.3% |

## Most notable (n >= 4, main yardage stat)

| Player | Team | n | Bad | Normal | Change | Proj W13 |
|---|---|---|---|---|---|---|
| Josh Cameron (WR) | JAX | 4 | 12.5 | 34.57 | -63.8% | - |
| Kalif Raymond (WR) | CHI | 10 | 12.8 | 24.69 | -48.2% | rec_yds 30.7, rec 3.0 |
| Ja'Marr Chase (WR) | CIN | 7 | 48.0 | 89.2 | -46.2% | rec_yds 91.1, rec 7.2 |
| Shedeur Sanders (QB) | CLE | 4 | 134.75 | 215.25 | -37.4% | pass_yds 205.4, pass_tds 1.1 |
| Greg Dulcich (TE) | MIA | 5 | 21.6 | 32.67 | -33.9% | rec_yds 25.1, rec 3.1 |
| Joe Burrow (QB) | CIN | 6 | 201.0 | 283.18 | -29.0% | pass_yds 259.0, pass_tds 2.0 |
| Mason Rudolph (QB) | PIT | 5 | 149.0 | 203.42 | -26.8% | pass_yds 167.3, pass_tds 0.9 |
| Evan Engram (TE) | DEN | 14 | 33.5 | 45.61 | -26.6% | rec_yds 22.0, rec 2.3 |
| DK Metcalf (WR) | PIT | 19 | 72.47 | 62.21 | +16.5% | rec_yds 39.1, rec 3.0 |
| Van Jefferson (WR) | WAS | 5 | 25.8 | 20.95 | +23.2% | - |
| Darnell Washington (TE) | PIT | 5 | 29.8 | 20.63 | +44.4% | - |
| Xavier Hutchinson (WR) | HOU | 5 | 26.4 | 14.97 | +76.4% | rec_yds 31.7, rec 2.7 |

## Players

Players = those listed in this week's props_lab `proj` (so injured/out players are already dropped), ranked within team by usage over their last 4 games of 2026 (QB attempts, RB carries+targets, WR/TE targets). Format: bad / normal (% change). Proj = this week from docs/data/props_lab.json `proj` (only fields it has; many JAX/CLE/WAS/CIN players only have a TD number).

### JAX@CHI

| Team | Pos | Player | n bad (rain/wind) | Stats | Proj W13 | Note |
|---|---|---|---|---|---|---|
| JAX | QB | Trevor Lawrence | 17 (12/5) | pass yds 242.0 / 233.51 (+3.6%); pass TD 1.47 / 1.4 (+5.0%); cmp% 63.3 / 63.0 (+0.5%) | pass_yds 249.6, pass_tds 1.5 |  |
| JAX | RB | Chris Rodriguez Jr. | 4 (3/1) | car 7.75 / 6.29 (+23.2%); rush yds 35.75 / 22.29 (+60.4%); rec yds 10.75 / 0.86 (n/a) |  |  |
| JAX | RB | Ameer Abdullah | 13 (5/8) | car 2.23 / 3.34 (-33.2%); rush yds 5.85 / 13.3 (-56.0%); rec yds 9.38 / 10.77 (-12.9%) |  |  |
| JAX | WR | Jakobi Meyers | 14 (10/4) | tgt 7.71 / 6.57 (+17.4%); rec yds 52.79 / 53.36 (-1.1%) |  |  |
| JAX | WR | Josh Cameron | 4 (3/1) | tgt 2.25 / 3.0 (-25.0%); rec yds 12.5 / 34.57 (-63.8%) |  |  |
| JAX | WR | Brian Thomas Jr | 8 (6/2) | tgt 5.62 / 6.21 (-9.5%); rec yds 46.5 / 53.21 (-12.6%) |  |  |
| JAX | TE | Nate Boerkircher | 3 (2/1) | tgt 2.0 / 1.5 (+33.3%); rec yds 33.33 / 9.83 (n/a) |  | small sample |
| CHI | QB | Caleb Williams | 3 (1/2) | pass yds 149.67 / 237.1 (-36.9%); pass TD 0.67 / 1.49 (-55.0%); cmp% 57.6 / 61.8 (-6.8%) | pass_yds 233.1, pass_tds 1.5 | small sample |
| CHI | RB | D'Andre Swift | 11 (6/5) | car 11.55 / 13.18 (-12.4%); rush yds 62.09 / 55.47 (+11.9%); rec yds 16.64 / 24.36 (-31.7%) | rush_att 12.6, rush_yds 50.0, rec_yds 20.9 |  |
| CHI | RB | Kyle Monangai | 2 (1/1) | car 16.0 / 10.19 (+57.0%); rush yds 88.5 / 45.81 (+93.2%); rec yds 5.5 / 10.86 (-49.4%) | rush_att 9.1, rush_yds 36.6 | small sample |
| CHI | WR | Luther Burden III | 2 (1/1) | tgt 6.5 / 5.29 (+22.9%); rec yds 32.5 / 53.17 (-38.9%) | rec_yds 67.8, rec 5.3 | small sample |
| CHI | WR | Rome Odunze | 3 (1/2) | tgt 4.33 / 6.43 (-32.7%); rec yds 20.33 / 52.76 (-61.5%) | rec_yds 60.8, rec 4.2 | small sample |
| CHI | WR | Kalif Raymond | 10 (4/6) | tgt 1.9 / 2.67 (-28.8%); rec yds 12.8 / 24.69 (-48.2%) | rec_yds 30.7, rec 3.0 |  |
| CHI | TE | Sam Roush | 1 (1/0) | tgt 3.0 / 1.43 (n/a); rec yds 9.0 / 13.86 (-35.1%) | rec_yds 28.3, rec 3.3 | small sample |

### CIN@CLE

| Team | Pos | Player | n bad (rain/wind) | Stats | Proj W13 | Note |
|---|---|---|---|---|---|---|
| CIN | QB | Joe Burrow | 6 (1/5) | pass yds 201.0 / 283.18 (-29.0%); pass TD 1.5 / 1.96 (-23.5%); cmp% 65.0 / 69.5 (-6.5%) | pass_yds 259.0, pass_tds 2.0 |  |
| CIN | RB | Chase Brown | 4 (2/2) | car 7.75 / 10.4 (-25.5%); rush yds 32.5 / 43.4 (-25.1%); rec yds 9.75 / 23.46 (-58.4%) | rush_att 12.1, rush_yds 48.1, rec_yds 25.1 |  |
| CIN | RB | Samaje Perine | 10 (2/8) | car 4.5 / 4.94 (-8.9%); rush yds 21.9 / 19.35 (+13.2%); rec yds 6.8 / 16.92 (-59.8%) | rush_att 9.0, rush_yds 40.6, rec_yds 12.3 |  |
| CIN | WR | Ja'Marr Chase | 7 (3/4) | tgt 7.0 / 9.59 (-27.0%); rec yds 48.0 / 89.2 (-46.2%) | rec_yds 91.1, rec 7.2 |  |
| CIN | WR | Tee Higgins | 6 (0/6) | tgt 6.33 / 7.04 (-10.1%); rec yds 59.5 / 63.42 (-6.2%) |  |  |
| CIN | WR | Mitchell Tinsley | 0 | no bad-weather games. League WR: tgt -3.5%, rec yds -10.6% |  | no bad-weather games |
| CIN | TE | Mike Gesicki | 13 (3/10) | tgt 4.54 / 4.39 (+3.4%); rec yds 30.08 / 31.43 (-4.3%) |  |  |
| CLE | QB | Shedeur Sanders | 4 (1/3) | pass yds 134.75 / 215.25 (-37.4%); pass TD 0.75 / 1.0 (-25.0%); cmp% 61.3 / 52.9 (+15.9%) | pass_yds 205.4, pass_tds 1.1 |  |
| CLE | RB | Quinshon Judkins | 7 (3/4) | car 15.57 / 15.24 (+2.2%); rush yds 54.29 / 53.65 (+1.2%); rec yds 15.71 / 14.94 (+5.2%) | rush_att 14.5, rush_yds 51.2, rec_yds 12.1 |  |
| CLE | RB | Dylan Sampson | 6 (3/3) | car 4.33 / 4.07 (+6.4%); rush yds 15.67 / 11.4 (+37.5%); rec yds 10.0 / 25.53 (-60.8%) | rush_att 5.6, rush_yds 19.6, rec_yds 23.6 |  |
| CLE | WR | KC Concepcion | 3 (2/1) | tgt 5.67 / 6.75 (-16.0%); rec yds 29.33 / 54.0 (-45.7%) |  | small sample |
| CLE | WR | Jerry Jeudy | 19 (4/15) | tgt 7.63 / 6.15 (+24.1%); rec yds 47.84 / 52.81 (-9.4%) |  |  |
| CLE | WR | Tylan Wallace | 10 (5/5) | tgt 1.4 / 0.83 (n/a); rec yds 6.2 / 8.64 (n/a) |  |  |
| CLE | TE | Harold Fannin Jr. | 8 (4/4) | tgt 5.38 / 7.0 (-23.1%); rec yds 39.5 / 53.21 (-25.8%) |  |  |

### HOU@PIT

| Team | Pos | Player | n bad (rain/wind) | Stats | Proj W13 | Note |
|---|---|---|---|---|---|---|
| HOU | QB | C.J. Stroud | 5 (2/3) | pass yds 206.8 / 261.68 (-21.0%); pass TD 1.2 / 1.56 (-23.1%); cmp% 59.0 / 64.2 (-8.1%) | pass_yds 227.4, pass_tds 1.4 |  |
| HOU | RB | Woody Marks | 2 (1/1) | car 13.5 / 10.88 (+24.1%); rush yds 53.0 / 37.25 (+42.3%); rec yds 20.0 / 13.5 (+48.1%) | rush_att 10.0, rush_yds 32.7, rec_yds 13.6 | small sample |
| HOU | RB | David Montgomery | 10 (3/7) | car 13.8 / 13.63 (+1.2%); rush yds 50.4 / 56.22 (-10.4%); rec yds 20.7 / 18.35 (+12.8%) | rush_att 14.1, rush_yds 45.7, rec_yds 13.0 |  |
| HOU | WR | Nico Collins | 7 (2/5) | tgt 7.57 / 6.7 (+13.0%); rec yds 57.71 / 67.21 (-14.1%) | rec_yds 70.2, rec 5.2 |  |
| HOU | WR | Tank Dell | 1 (0/1) | tgt 4.0 / 5.0 (-20.0%); rec yds 21.0 / 59.75 (-64.9%) | rec_yds 38.7, rec 2.9 | small sample |
| HOU | WR | Xavier Hutchinson | 5 (2/3) | tgt 4.6 / 2.58 (+78.3%); rec yds 26.4 / 14.97 (+76.4%) | rec_yds 31.7, rec 2.7 |  |
| HOU | TE | Dalton Schultz | 10 (3/7) | tgt 5.8 / 5.29 (+9.6%); rec yds 34.3 / 38.5 (-10.9%) | rec_yds 25.9, rec 2.9 |  |
| PIT | QB | Mason Rudolph | 5 (3/2) | pass yds 149.0 / 203.42 (-26.8%); pass TD 1.0 / 1.32 (-24.2%); cmp% 69.6 / 63.6 (+9.4%) | pass_yds 167.3, pass_tds 0.9 |  |
| PIT | RB | Jaylen Warren | 13 (6/7) | car 10.0 / 9.27 (+7.9%); rush yds 43.92 / 45.25 (-2.9%); rec yds 21.77 / 20.08 (+8.4%) | rush_att 16.8, rush_yds 68.0, rec_yds 21.0 |  |
| PIT | RB | Rico Dowdle | 11 (5/6) | car 10.73 / 10.75 (-0.2%); rush yds 47.82 / 47.83 (-0.0%); rec yds 11.27 / 14.54 (-22.5%) | rush_att 10.1, rush_yds 39.1, rec_yds 11.3 |  |
| PIT | WR | DK Metcalf | 19 (14/5) | tgt 7.74 / 7.35 (+5.3%); rec yds 72.47 / 62.21 (+16.5%) | rec_yds 39.1, rec 3.0 |  |
| PIT | WR | Germie Bernard | 2 (2/0) | tgt 5.5 / 5.75 (-4.3%); rec yds 69.0 / 30.5 (+126.2%) | rec_yds 30.1, rec 3.1 | small sample |
| PIT | WR | Michael Pittman Jr. | 8 (5/3) | tgt 7.62 / 7.42 (+2.7%); rec yds 60.75 / 55.42 (+9.6%) | rec_yds 22.0, rec 2.0 |  |
| PIT | TE | Darnell Washington | 5 (3/2) | tgt 3.0 / 2.7 (+11.1%); rec yds 29.8 / 20.63 (+44.4%) |  |  |

### WAS@TEN

| Team | Pos | Player | n bad (rain/wind) | Stats | Proj W13 | Note |
|---|---|---|---|---|---|---|
| WAS | QB | Jayden Daniels | 2 (2/0) | pass yds 224.0 / 214.29 (+4.5%); pass TD 1.5 / 1.0 (+50.0%); cmp% 69.0 / 64.5 (+7.0%) | pass_yds 212.5, pass_tds 1.5 | small sample |
| WAS | RB | Jacory Croskey-Merritt | 2 (2/0) | car 15.0 / 12.4 (+21.0%); rush yds 59.0 / 37.8 (+56.1%); rec yds 3.5 / 11.8 (-70.3%) | rush_att 14.8, rush_yds 57.4, rec_yds 13.1 | small sample |
| WAS | RB | Austin Ekeler | 10 (4/6) | car 9.1 / 9.27 (-1.8%); rush yds 41.1 / 39.76 (+3.4%); rec yds 29.4 / 36.02 (-18.4%) |  |  |
| WAS | WR | Stefon Diggs | 28 (13/15) | tgt 8.68 / 8.36 (+3.8%); rec yds 70.36 / 71.69 (-1.9%) |  |  |
| WAS | WR | Treylon Burks | 4 (4/0) | tgt 4.5 / 4.12 (+9.2%); rec yds 33.0 / 38.75 (-14.8%) |  |  |
| WAS | WR | Van Jefferson | 5 (2/3) | tgt 3.2 / 3.11 (+2.9%); rec yds 25.8 / 20.95 (+23.2%) |  |  |
| WAS | TE | Ben Sinnott | 3 (3/0) | tgt 1.67 / 1.0 (n/a); rec yds 14.0 / 6.0 (n/a) |  | small sample |
| TEN | QB | Cam Ward | 2 (1/1) | pass yds 218.0 / 195.84 (+11.3%); pass TD 1.0 / 0.96 (+4.2%); cmp% 68.6 / 61.3 (+11.9%) | pass_yds 193.3, pass_tds 1.2 | small sample |
| TEN | RB | Tony Pollard | 9 (4/5) | car 9.33 / 11.32 (-17.6%); rush yds 42.56 / 52.5 (-18.9%); rec yds 16.78 / 15.75 (+6.5%) | rush_att 21.0, rush_yds 80.7, rec_yds 22.6 |  |
| TEN | RB | Nicholas Singleton | 0 | no bad-weather games. League RB: car +1.7%, rush yds -0.3%, rec yds -9.9% |  | no bad-weather games |
| TEN | WR | Carnell Tate | 1 (1/0) | tgt 9.0 / 7.0 (+28.6%); rec yds 58.0 / 69.25 (-16.2%) | rec_yds 64.4, rec 5.3 | small sample |
| TEN | WR | Elic Ayomanor | 2 (1/1) | tgt 4.0 / 4.96 (-19.4%); rec yds 20.0 / 32.8 (-39.0%) |  | small sample |
| TEN | WR | Calvin Ridley | 4 (3/1) | tgt 6.25 / 6.61 (-5.4%); rec yds 49.75 / 52.68 (-5.6%) |  |  |
| TEN | TE | Gunnar Helm | 2 (1/1) | tgt 4.5 / 3.46 (+30.1%); rec yds 25.0 / 22.04 (+13.4%) | rec_yds 23.9, rec 3.0 | small sample |

### MIA@DEN

| Team | Pos | Player | n bad (rain/wind) | Stats | Proj W13 | Note |
|---|---|---|---|---|---|---|
| MIA | QB | Kyle McCord | 0 | no bad-weather games. League QB: pass yds -9.3%, pass TD -13.1%, cmp% -3.5% | pass_yds 143.8, pass_tds 0.5 | no bad-weather games |
| MIA | RB | Ollie Gordon II | 3 (1/2) | car 10.0 / 8.08 (+23.8%); rush yds 30.0 / 32.58 (-7.9%); rec yds 0.67 / 5.75 (n/a) | rush_yds 55.4, rec_yds 17.6 | small sample |
| MIA | RB | Jaylen Wright | 2 (0/2) | car 3.5 / 4.65 (-24.7%); rush yds 4.5 / 14.45 (-68.9%); rec yds 1.0 / 1.2 (n/a) |  | small sample |
| MIA | WR | Caleb Douglas | 1 (0/1) | tgt 6.0 / 6.86 (-12.5%); rec yds 43.0 / 57.57 (-25.3%) | rec_yds 46.1, rec 3.4 | small sample |
| MIA | WR | Chris Bell | 1 (0/1) | tgt 5.0 / 3.22 (+55.3%); rec yds 31.0 / 16.56 (+87.2%) | rec_yds 21.7, rec 2.2 | small sample |
| MIA | WR | Kevin Coleman Jr. | 1 (0/1) | tgt 3.0 / 3.22 (-6.8%); rec yds 46.0 / 4.67 (n/a) | rec_yds 18.2, rec 1.7 | small sample |
| MIA | TE | Greg Dulcich | 5 (1/4) | tgt 4.2 / 4.71 (-10.8%); rec yds 21.6 / 32.67 (-33.9%) | rec_yds 25.1, rec 3.1 |  |
| DEN | QB | Bo Nix | 3 (2/1) | pass yds 119.67 / 214.52 (-44.2%); pass TD 1.33 / 1.36 (-2.2%); cmp% 55.1 / 63.6 (-13.4%) | pass_yds 205.1, pass_tds 1.5 | small sample |
| DEN | RB | Jonah Coleman | 1 (1/0) | car 15.0 / 11.83 (+26.8%); rush yds 26.0 / 50.33 (-48.3%); rec yds 46.0 / 24.33 (+89.1%) | rush_att 20.4, rush_yds 82.3, rec_yds 22.1 | small sample |
| DEN | RB | Tyler Badie | 2 (2/0) | car 1.0 / 2.25 (-55.6%); rush yds 5.5 / 14.5 (-62.1%); rec yds -2.0 / 8.62 (n/a) |  | small sample |
| DEN | WR | Courtland Sutton | 16 (5/11) | tgt 6.81 / 6.47 (+5.3%); rec yds 44.62 / 52.8 (-15.5%) | rec_yds 30.8, rec 2.5 |  |
| DEN | WR | Jaylen Waddle | 14 (3/11) | tgt 6.36 / 6.92 (-8.1%); rec yds 61.71 / 61.05 (+1.1%) | rec_yds 47.7, rec 3.5 |  |
| DEN | WR | Pat Bryant | 1 (1/0) | tgt 7.0 / 3.5 (+100.0%); rec yds 42.0 / 36.83 (+14.0%) | rec_yds 34.6, rec 2.8 | small sample |
| DEN | TE | Evan Engram | 14 (10/4) | tgt 5.57 / 6.63 (-16.0%); rec yds 33.5 / 45.61 (-26.6%) | rec_yds 22.0, rec 2.3 |  |

## QB play by conditions, 2024-2026 (FP per dropback, n dropbacks, % vs own)

Full numbers incl. CPOE and YPA in qb_conditions.json. * = under 40 dropbacks.

| Team | QB | 2026 FP/DB | All | Indoor | Outdoor normal | Rain | Wind 15+ |
|---|---|---|---|---|---|---|---|
| - | League avg | - | 0.51 | 0.50 (18379) -2% | 0.52 (30768) +2% | 0.43 (2629) -16% | 0.52 (2784) +2% |
| SF | Brock Purdy | 0.68 | 0.57 | 0.67 (216) +18% | 0.56 (871) -0% | 0.12 (34*) -79% | 0.61 (93) +7% |
| BUF | Josh Allen | 0.65 | 0.68 | 0.67 (365) -0% | 0.64 (974) -5% | 0.42 (68) -37% | 0.88 (140) +30% |
| CIN | Joe Burrow | 0.63 | 0.55 | 0.59 (169) +7% | 0.54 (1210) -2% | 0.74 (26*) +34% | - |
| JAX | Trevor Lawrence | 0.56 | 0.52 | 0.49 (184) -6% | 0.54 (881) +3% | 0.45 (275) -15% | 1.13 (19*) +115% |
| HOU | C.J. Stroud | 0.54 | 0.42 | 0.44 (1032) +3% | 0.42 (490) -1% | 0.66 (35*) +55% | 0.42 (83) -2% |
| KC | Patrick Mahomes | 0.53 | 0.48 | 0.56 (318) +16% | 0.47 (1288) -3% | 0.23 (31*) -52% | 0.49 (110) +2% |
| DAL | Dak Prescott | 0.53 | 0.47 | 0.51 (872) +8% | 0.42 (485) -11% | 0.22 (35*) -53% | 0.49 (69) +4% |
| DET | Jared Goff | 0.52 | 0.51 | 0.52 (1184) +1% | 0.52 (402) +1% | 0.43 (23*) -17% | 0.31 (39*) -39% |
| PIT | Mason Rudolph | 0.50* | 0.38 | 0.41 (78) +9% | 0.35 (179) -6% | 0.60 (16*) +61% | 0.34 (57) -11% |
| CHI | Caleb Williams | 0.49 | 0.44 | 0.35 (441) -21% | 0.49 (1091) +10% | 0.24 (32*) -45% | 0.32 (66) -27% |
| CLE | Shedeur Sanders | 0.49 | 0.37 | 0.52 (64) +41% | 0.36 (122) -2% | 0.33 (29*) -10% | 0.27 (85) -26% |
| GB | Jordan Love | 0.48 | 0.49 | 0.49 (321) +1% | 0.48 (864) -2% | 0.46 (106) -6% | 0.55 (154) +14% |
| WAS | Jayden Daniels | 0.48 | 0.53 | 0.53 (243) +0% | 0.52 (992) -2% | 0.68 (76) +27% | - |
| MIN | Kirk Cousins | 0.47 | 0.41 | 0.37 (829) -9% | 0.54 (301) +32% | 0.38 (35*) -7% | 0.19 (39*) -54% |
| PHI | Joe Milton III | 0.47 | 0.51 | 0.78 (41) +54% | 0.42 (126) -18% | - | - |
| NYJ | Geno Smith | 0.45 | 0.39 | 0.41 (616) +3% | 0.38 (768) -2% | 0.40 (169) +0% | - |
| CAR | Bryce Young | 0.45 | 0.44 | 0.51 (289) +16% | 0.43 (912) -1% | 0.40 (108) -9% | 0.36 (162) -17% |
| LV | Fernando Mendoza | 0.44 | 0.44 | 0.36 (39*) -20% | 0.47 (53) +7% | 0.52 (24*) +17% | - |
| TEN | Cam Ward | 0.41 | 0.36 | 0.31 (195) -13% | 0.38 (748) +5% | 0.26 (36*) -27% | 0.31 (39*) -13% |
| NYG | J.J. McCarthy | 0.41 | 0.43 | 0.44 (276) +1% | 0.43 (98) +0% | 0.39 (82) -9% | 0.54 (19*) +26% |
| LA | Matthew Stafford | 0.40 | 0.47 | 0.47 (1034) +1% | 0.52 (396) +11% | 0.46 (167) -3% | 0.39 (104) -16% |
| ATL | Michael Penix Jr. | 0.39 | 0.40 | 0.44 (420) +9% | 0.39 (260) -3% | -0.08 (25*) -119% | - |
| SEA | Sam Darnold | 0.38 | 0.47 | 0.48 (529) +3% | 0.44 (837) -5% | 0.50 (164) +7% | 0.69 (33*) +48% |
| DEN | Bo Nix | 0.37 | 0.45 | 0.48 (328) +6% | 0.45 (1306) -1% | 0.15 (70) -66% | 0.37 (37*) -17% |
| NE | Tommy DeVito | 0.37 | 0.32 | 0.39 (56) +24% | 0.25 (60) -21% | - | 0.28 (3*) -12% |
| LAC | Justin Herbert | 0.35 | 0.44 | 0.46 (1059) +4% | 0.40 (560) -9% | - | - |
| TB | Baker Mayfield | 0.33 | 0.48 | 0.49 (407) +3% | 0.47 (1090) -2% | 0.45 (33*) -7% | 0.57 (33*) +19% |
| BAL | Jacoby Brissett | 0.33 | 0.36 | 0.39 (678) +8% | 0.32 (471) -11% | 0.35 (39*) -2% | - |
| IND | Daniel Jones | 0.25 | 0.39 | 0.51 (390) +30% | 0.35 (730) -11% | 0.22 (53) -42% | 0.20 (33*) -49% |
| MIA | Kyle McCord | 0.23 | 0.23 | 0.41 (36*) +77% | 0.15 (83) -34% | - | - |
| ARI | Josh Johnson | 0.23 | 0.33 | 0.32 (2*) -2% | 0.34 (82) +3% | - | 0.31 (35*) -7% |
| NO | Spencer Rattler | 0.00* | 0.32 | 0.32 (358) +2% | 0.30 (197) -4% | 0.00 (1*) -100% | - |

## RB by conditions, 2024-2026 (YPC, n touches, % vs own)

Carries/game and PPR per touch in rb_conditions.json. * = under 40 touches.

| Team | RB | 2026 car | All YPC | Indoor | Outdoor normal | Rain | Wind 15+ |
|---|---|---|---|---|---|---|---|
| - | League avg | - | 4.39 | 4.45 (9994) +1% | 4.38 (15594) -0% | 3.96 (1412) -10% | 4.38 (1453) -0% |
| DET | Jahmyr Gibbs | 243 | 5.39 | 5.76 (678) +7% | 4.44 (228) -18% | 5.91 (12*) +10% | 3.25 (17*) -40% |
| BUF | James Cook | 241 | 5.0 | 4.67 (200) -7% | 5.34 (518) +7% | 3.67 (54) -27% | 4.42 (108) -12% |
| BAL | Derrick Henry | 218 | 5.23 | 5.29 (148) +1% | 5.1 (673) -2% | 5.03 (34*) -4% | 6.1 (93) +17% |
| DAL | Javonte Williams | 217 | 4.23 | 4.1 (379) -3% | 4.54 (287) +7% | 4.23 (35*) +0% | 2.32 (26*) -45% |
| CAR | Chuba Hubbard | 213 | 4.56 | 4.1 (107) -10% | 4.83 (506) +6% | 3.9 (53) -14% | 3.6 (54) -21% |
| ATL | Bijan Robinson | 212 | 5.03 | 5.07 (650) +1% | 4.89 (283) -3% | 5.19 (47) +3% | - |
| IND | Jonathan Taylor | 209 | 4.68 | 5.23 (549) +12% | 3.93 (311) -16% | 3.31 (39*) -29% | 4.33 (35*) -8% |
| TB | Bucky Irving | 200 | 4.73 | 5.14 (155) +9% | 4.59 (494) -3% | 4.81 (54) +2% | - |
| TEN | Tony Pollard | 183 | 4.34 | 4.66 (152) +7% | 4.28 (601) -1% | 4.35 (21*) +0% | 3.0 (12*) -31% |
| CHI | D'Andre Swift | 177 | 4.19 | 3.5 (178) -16% | 4.24 (518) +1% | 2.81 (21*) -33% | 6.41 (42) +53% |
| LAC | Omarion Hampton | 160 | 4.24 | 3.9 (238) -8% | 5.09 (94) +20% | - | - |
| KC | Kenneth Walker III | 159 | 4.66 | 5.41 (105) +16% | 4.43 (575) -5% | 6.89 (30*) +48% | - |
| JAX | Bhayshul Tuten | 158 | 4.08 | 2.55 (22*) -38% | 4.28 (185) +5% | 3.16 (51) -22% | 6.5 (18*) +59% |
| NYJ | Braelon Allen | 157 | 4.41 | 4.3 (32*) -2% | 4.41 (228) +0% | 4.24 (40) -4% | 5.2 (10*) +18% |
| PIT | Jaylen Warren | 155 | 4.62 | 6.07 (66) +31% | 4.44 (441) -4% | 4.49 (54) -3% | 4.53 (41) -2% |
| MIA | Ollie Gordon II | 154 | 3.89 | 5.51 (49) +42% | 3.63 (171) -7% | 2.2 (6*) -43% | 3.16 (25*) -19% |
| LA | Kyren Williams | 151 | 4.44 | 4.52 (537) +2% | 4.41 (197) -1% | 3.9 (97) -12% | 4.47 (53) +1% |
| LV | Ashton Jeanty | 149 | 3.56 | 3.58 (381) +1% | 4.0 (91) +12% | 2.35 (39*) -34% | 3.89 (13*) +9% |
| MIN | Aaron Jones | 143 | 4.28 | 4.36 (393) +2% | 4.19 (151) -2% | 4.2 (44) -2% | 4.08 (58) -5% |
| NYG | Cam Skattebo | 143 | 4.07 | 4.66 (82) +14% | 4.01 (128) -2% | 3.55 (76) -13% | - |
| SF | Christian McCaffrey | 140 | 4.0 | 4.65 (137) +16% | 3.85 (479) -4% | 4.23 (18*) +6% | 3.19 (59) -20% |
| CLE | Quinshon Judkins | 138 | 3.51 | 3.31 (57) -6% | 3.57 (239) +2% | 3.33 (56) -5% | 3.62 (69) +3% |
| LA | Blake Corum | 135 | 4.95 | 5.05 (240) +2% | 5.7 (96) +15% | 3.06 (39*) -38% | 4.25 (18*) -14% |
| CIN | Chase Brown | 131 | 4.19 | 3.79 (96) -10% | 4.32 (620) +3% | 2.25 (13*) -46% | 5.5 (24*) +31% |
| NE | Rhamondre Stevenson | 126 | 4.09 | 4.0 (56) -2% | 4.0 (484) -2% | 2.14 (9*) -48% | 4.7 (51) +15% |
| ARI | Tyler Allgeier | 122 | 4.1 | 4.12 (319) +0% | 4.21 (117) +3% | 2.5 (10*) -39% | 3.29 (7*) -20% |
| HOU | Woody Marks | 114 | 3.6 | 3.81 (225) +6% | 3.46 (118) -4% | 3.73 (17*) +4% | 4.17 (13*) +16% |
| SEA | Emanuel Wilson | 111 | 4.11 | 3.87 (76) -6% | 4.21 (251) +2% | 4.8 (22*) +17% | 3.32 (27*) -19% |
| NYJ | Breece Hall | 108 | 4.13 | 3.8 (71) -8% | 4.31 (518) +4% | 2.24 (54) -46% | 5.25 (30*) +27% |
| DEN | J.K. Dobbins | 99 | 4.45 | 4.55 (206) +2% | 4.38 (302) -2% | - | - |

QB starters = the QB in this week's props_lab projection (injury-aware, so e.g. PIT Mason Rudolph, NO Spencer Rattler, NE Tommy DeVito), else the QB with the most dropbacks in the team's last 3 games (teams on bye). Rows are sorted by 2026 FP/DB, which is noisy for backups with tiny 2026 samples (marked *).
