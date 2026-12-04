#!/usr/bin/env python3
"""Find and rank promos in a microdrama screenplay folder.

  python run.py --show "data/<Show folder>" --out outputs/<name>            # full run (LLM)
  python run.py --show ... --episodes 1-5                                   # subset
  python run.py --show ... --baseline-only                                  # no API: rule-based baseline
Model is swapped with env vars LLM_BASE_URL / LLM_MODEL / LLM_API_KEY (any OpenAI-compatible endpoint).
"""
import argparse, csv, json, time
from pathlib import Path

from promo_finder import llm, rules
from promo_finder.parse import load_show, fmt
from promo_finder.pipeline import Pipeline


def baseline(show):
    """Rule-only baseline (no AI): end on the episode's own cliffhanger, pick the 25-55s start with the best opener."""
    out = []
    for ep in show:
        best = None
        for e in ep.events:
            if e.kind != "DIALOGUE":
                continue
            d = ep.duration - e.start
            if 25 <= d <= 55:
                h, _ = rules.hook_check(ep, e.start)
                if not best or h > best[0]:
                    best = (h, e)
        if best:
            out.append({"episode": ep.number, "start": best[1].start, "end": ep.duration, "hook_rule": best[0],
                        "opener": best[1].text})
    return sorted(out, key=lambda x: -x["hook_rule"])


def seg_str(p):
    return " + ".join(f"Ep{s['episode']} {fmt(s['start'])}-{fmt(s['end'])}" for s in p["segments"])


def write_outputs(out, ranked, dupes, rejected, meta):
    (out / "promos_ranked.json").write_text(json.dumps(ranked, indent=2))
    (out / "near_duplicates_dropped.json").write_text(json.dumps(dupes, indent=2))
    (out / "rejected_by_validator.json").write_text(json.dumps(rejected, indent=2))
    (out / "run_meta.json").write_text(json.dumps(meta, indent=2))
    with open(out / "promos_ranked.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["rank", "id", "title", "segments", "duration_s", "hook", "cliffhanger", "why", "final_score",
                    "judge_score", "self_score", "rule_hook", "rule_cliff", "flags", "judge_note"])
        for p in ranked:
            w.writerow([p["rank"], p["id"], p.get("title"), seg_str(p), p["duration"], p.get("hook"), p.get("cliffhanger"),
                        p.get("why"), p["final"], p.get("judge_score"), p["self_score"], p["rule_hook"], p["rule_cliff"],
                        "; ".join(p.get("flags", [])), (p.get("judge") or {}).get("note", "")])
    md = [f"# Promo shortlist: {meta['show']}", "",
          f"Model `{meta['model']}` | {meta['episodes']} episodes | {len(ranked)} promos | {meta['llm_calls_approx']} LLM calls | {meta['seconds']}s", "",
          "Scores 0-1. **final** = 0.40 cold-viewer judge + 0.25 finder self-score + 0.25 rule checks (literal first-3s / last-3s) + 0.10 duration fit.", ""]
    for p in ranked:
        j = p.get("judge") or {}
        md += [f"## #{p['rank']}  {p.get('title')}  ({p['id']}, final {p['final']})",
               f"- **Segments:** {seg_str(p)}  ({p['duration']}s)",
               f"- **Hook (0-3s):** {p.get('hook')}",
               f"- **Cliffhanger:** {p.get('cliffhanger')}",
               f"- **Why:** {p.get('why')}",
               f"- **Scores:** judge {p.get('judge_score')} (stop {j.get('stop')}/clear {j.get('clear')}/next {j.get('next')}) | self {p['self_score']} | rule hook {p['rule_hook']} {p['rule_hook_reasons']} | rule cliff {p['rule_cliff']} {p['rule_cliff_reasons']}",
               f"- **Cold-viewer note:** {j.get('note', '-')}" + (f"\n- **Flags:** {'; '.join(p['flags'])}" if p.get('flags') else ""), ""]
    (out / "report.md").write_text("\n".join(md))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--show", required=True)
    ap.add_argument("--out", default=None)
    ap.add_argument("--episodes", default=None, help="e.g. 1-10 or 3,7,9")
    ap.add_argument("--per-episode", type=int, default=3)
    ap.add_argument("--judge-top", type=int, default=40)
    ap.add_argument("--cross", type=int, default=4)
    ap.add_argument("--workers", type=int, default=5)
    ap.add_argument("--baseline-only", action="store_true")
    a = ap.parse_args()
    show = load_show(a.show)
    if a.episodes:
        sel = set()
        for part in a.episodes.split(","):
            lo, _, hi = part.partition("-")
            sel |= set(range(int(lo), int(hi or lo) + 1))
        show = [e for e in show if e.number in sel]
    name = Path(a.show).name
    out = Path(a.out or f"outputs/{time.strftime('%Y%m%d-%H%M%S')}")
    out.mkdir(parents=True, exist_ok=True)
    (out / "baseline_rules_only.json").write_text(json.dumps(baseline(show), indent=2))
    if a.baseline_only:
        print("baseline written to", out); return
    t0 = time.time()
    pipe = Pipeline(show, out, workers=a.workers)
    ranked, dupes = pipe.run([e.number for e in show], k=a.per_episode, judge_top=a.judge_top, cross=a.cross)
    calls = len(list((out / "raw_llm").glob("*.json")))
    meta = {"show": name, "model": ",".join(llm.USED) or llm.MODEL, "calls_per_model": llm.USED, "base_url": llm.BASE_URL, "episodes": len(show),
            "llm_calls_approx": calls, "seconds": round(time.time() - t0), "rejected": len(pipe.rejected)}
    write_outputs(out, ranked, dupes, pipe.rejected, meta)
    print(json.dumps(meta, indent=2))
    for p in ranked[:10]:
        print(f"#{p['rank']:2d} {p['final']:.3f} {seg_str(p):40s} {p.get('title')}")


if __name__ == "__main__":
    main()
