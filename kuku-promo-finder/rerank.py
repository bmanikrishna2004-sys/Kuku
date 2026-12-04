#!/usr/bin/env python3
"""Re-apply the deterministic post-processing (tighten, dedupe, rank) to an existing run. No API calls.
  python rerank.py --show "data/<Show>" --run outputs/<run>"""
import argparse, json
from pathlib import Path
from promo_finder.parse import load_show
from promo_finder.pipeline import Pipeline
from run import write_outputs

ap = argparse.ArgumentParser(); ap.add_argument("--show", required=True); ap.add_argument("--run", required=True)
a = ap.parse_args()
run = Path(a.run)
allp = json.loads((run / "promos_ranked.json").read_text()) + json.loads((run / "near_duplicates_dropped.json").read_text())
pipe = Pipeline(load_show(a.show), run)
for p in allp:
    p["flags"] = [f for f in p.get("flags", []) if not f.startswith(("weak literal", "ending may", "cold viewer"))]
    pipe.tighten(p); pipe.score(p)
ranked, dupes = pipe.rank(allp)
meta = json.loads((run / "run_meta.json").read_text()); meta["post_processing"] = "tighten+dedupe-by-end (rerank.py)"
write_outputs(run, ranked, dupes, json.loads((run / "rejected_by_validator.json").read_text()), meta)
print(len(ranked), "ranked;", len(dupes), "dupes;", sum(any("trimmed" in f for f in p.get("flags", [])) for p in ranked), "trimmed")
