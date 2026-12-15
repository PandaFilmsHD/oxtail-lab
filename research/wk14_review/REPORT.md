# Week 14 review (Dec 15, 2026)
- rungs.py: Kalshi game-total unders by rung, weather vs no weather. Without bad weather: about -14% at the line at T-24 (226 outdoor games), negative both seasons. With domes: -12.7% (407; 2025 -14.6, 2026 -10.3). Led to: no non-weather unders in the buys or the bot.
- pair.py: on weather games, the bot's "biggest edge" rung (~43c) vs the +3 rung (~60c). T-48: +22.1% vs +20.4%; T-24: +33.2% vs +17.0%; 2025 alone at T-48: +10.0% vs +26.4%. Mixed, so the rung was NOT changed. +3 rung swings are about 35% smaller.
- Kalshi calibration on one bet per game instead of every rung: log loss no better on held-out weeks 12-14. Not changed.
- blend_test.py: dropping the position bias nudge looked better (5.59 -> 5.56 MAE), but all of the gain was week 13, whose archive was frozen on Tuesday. Not changed. Retest on weeks 15+, where the archive also saves the v2 number and the final blend.
