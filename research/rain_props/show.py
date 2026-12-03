"""Print selected rows of market_summary.json:  python research/rain_props/show.py side market group [group...]"""
import json, sys, pathlib
S = json.load(open(pathlib.Path(__file__).parent / "market_summary.json"))
side, mk, groups = sys.argv[1], sys.argv[2], sys.argv[3:]
for g in groups:
    for when in ["d1_2", "h3_24", "kick"]:
        for tgt in [0.5, 0.6]:
            r = S.get(f"{when}|{tgt}|{side}|{mk}|{g}")
            if r:
                print(f"{side} {mk:10s} {g:10s} {when:5s} {tgt}: n={r['n']:4d} g={r['games']:3d} win={r['win']:5.1f} px={r['px']:.2f} ROI={r['roi']:+6.1f} ci={r['ci']} halves={r['halves']} nh={r['nh']}")
