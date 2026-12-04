"""Compute the numbers quoted in the solution doc from a run folder."""
import json, sys, statistics as st
from pathlib import Path
run = Path(sys.argv[1])
R = json.loads((run / "promos_ranked.json").read_text())
meta = json.loads((run / "run_meta.json").read_text())
rej = json.loads((run / "rejected_by_validator.json").read_text())
base = json.loads((run / "baseline_rules_only.json").read_text())
repaired = [p for p in R if any("repaired" in f or "auto-" in f for f in p.get("flags", []))]
selfs = [p["self_score"] for p in R]
judged = [p for p in R if p.get("judge_score") is not None]
js = [p["judge_score"] for p in judged]
print("promos", len(R), "cross", sum(len({s['episode'] for s in p['segments']}) > 1 for p in R))
print("meta", meta)
print("rejected", len(rej), "repaired/auto-fixed shipped", len(repaired))
print(f"self range {min(selfs):.2f}-{max(selfs):.2f} sd {st.pstdev(selfs):.3f}")
if js: print(f"judge range {min(js):.2f}-{max(js):.2f} sd {st.pstdev(js):.3f} n={len(js)}")
durs = [p['duration'] for p in R]; print("dur min/med/max", min(durs), st.median(durs), max(durs))
eps_top10 = [p['segments'][0]['episode'] for p in R[:10]]; print("top10 eps", eps_top10)
# baseline agreement: does a top-10 single-episode promo overlap the rule baseline clip for that episode?
bmap = {b['episode']: b for b in base}
agree = 0
for p in R[:10]:
    s = p['segments'][0]; b = bmap.get(s['episode'])
    if b and min(s['end'], b['end']) - max(s['start'], b['start']) > 5: agree += 1
print("top10 overlapping rule-baseline clip:", agree)
flag_counts = {}
for p in R:
    for f in p.get('flags', []): flag_counts[f] = flag_counts.get(f, 0) + 1
print("flags", flag_counts)
lowclear = [(p['rank'], p['id'], p['judge']['clear'], p['judge'].get('note')) for p in judged if float(p['judge'].get('clear', 10)) <= 5]
print("low-clarity judged:", lowclear[:8])
