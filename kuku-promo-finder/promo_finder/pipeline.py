"""Promo finder pipeline.

Stage 1  (LLM, per episode)   propose promos as LINE-ID ranges + hook/cliffhanger/why + self-scores
Stage 1b (code)               validate IDs, compute real timestamps, enforce 20-60s, one LLM repair round
Stage 2  (LLM, whole series)  propose cross-episode montage promos from the best single-episode moments
Stage 3  (LLM, cold reader)   judge each clip with NO show context: stop-scroll? understandable? need-to-know?
Stage 4  (code)               blend judge + self-score + rule checks, dedupe overlaps, diversify, rank
"""
import json, re
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import llm, rules
from .parse import fmt, script_view

MIN_D, MAX_D = 20.0, 60.0

SYS_FIND = """You are a senior promo editor for a US vertical-microdrama app (think ReelShort / DramaBox ads on TikTok/Reels).
You pick 20-60 second clips from the show itself that make a cold, scrolling viewer stop and then download the app.
A great promo: (1) OPENS on a hook inside its first 3 seconds (slap, reveal, humiliation, shocking line, threat, kiss);
(2) ENDS on an unresolved cliffhanger (cut before the answer/consequence); (3) makes sense to someone who has never
seen the show (clear who is wronged, who is the villain, what is at stake). Start mid-action, never on establishing shots.
You may only reference lines by their [ID]. Never invent IDs or timestamps. Reply with JSON only."""

FIND_TMPL = """SHOW CONTEXT (story so far, for your understanding only; the viewer of the promo knows none of this):
{context}

EPISODE {num} LOGLINE: {logline}

EPISODE {num} SCRIPT (each line: [ID] start-end WHO: text; times are mm:ss.cc within the episode, camera lines omitted):
{script}

Find the {k} best promos in THIS episode (fewer if the episode is weak; 0 is allowed). A promo is usually one continuous
stretch; you may use 2-3 segments of this episode in order if cutting out a slow middle makes it stronger.
TOTAL duration (sum of segments, computed from the start time of start_id to the end time of end_id) MUST be 20-60 seconds.
Return JSON:
{{"promos": [{{"title": "<5-8 word working title>",
  "segments": [{{"start_id": "E..-L...", "end_id": "E..-L..."}}],
  "hook": "<what happens in the first 3 seconds>",
  "cliffhanger": "<the unresolved moment it cuts on>",
  "why": "<one line on why it works for a cold viewer>",
  "scores": {{"hook": 1-10, "cliffhanger": 1-10, "standalone": 1-10}}}}]}}"""

SYS_JUDGE = """You are a typical US TikTok/Reels user scrolling fast. You have NEVER heard of this show.
You will read transcripts of short video ads. Be harsh and honest; most ads are skippable. Reply with JSON only."""

JUDGE_TMPL = """For each clip below, judge as a cold viewer:
- stop: would the FIRST 3 SECONDS make you stop scrolling? (1-10)
- clear: do you understand who is who and what is at stake, without any context? (1-10)
- next: at the cut, how badly do you need to know what happens next? (1-10)
- note: one short sentence on the biggest weakness.

{clips}

Return JSON: {{"verdicts": [{{"id": "<clip id>", "stop": n, "clear": n, "next": n, "note": "..."}}]}}"""

SYS_SERIES = SYS_FIND
SERIES_TMPL = """SERIES OVERVIEW (episode loglines):
{context}

STRONGEST MOMENTS ALREADY FOUND (single-episode promos; IDs are line IDs you may reuse):
{moments}

Now design {k} CROSS-EPISODE montage promos (2-3 segments taken from DIFFERENT episodes, in story order) that tell a
mini-story a cold viewer can follow: hook segment first, escalation, and end on an unresolved cliffhanger.
Every segment must be a contiguous range inside ONE episode (start_id and end_id from the same episode). Prefer reusing
start/end IDs shown above. TOTAL duration 20-60 seconds. Return the same JSON schema:
{{"promos": [{{"title": "...", "segments": [{{"start_id": "...", "end_id": "..."}}], "hook": "...", "cliffhanger": "...",
"why": "...", "scores": {{"hook": n, "cliffhanger": n, "standalone": n}}}}]}}"""


class Pipeline:
    def __init__(self, show, out_dir: Path, workers=5, log=print):
        self.show = show
        self.eps = {e.number: e for e in show}
        self.idx = {ev.id: ev for e in show for ev in e.events}
        self.out = out_dir
        self.raw = out_dir / "raw_llm"
        self.raw.mkdir(parents=True, exist_ok=True)
        self.workers = workers
        self.log = log

    # ---------- helpers ----------
    def context_upto(self, n, last=8):
        """Running memory: all loglines would be ~2k tokens; we keep ep1 + the most recent ones."""
        keep = [1] + list(range(max(2, n - last), n))
        return "\n".join(f"Ep{i}: {self.eps[i].logline}" for i in keep if i in self.eps) or "(first episode)"

    def resolve(self, promo):
        """LLM IDs -> real timestamps. Returns (segments, errors)."""
        segs, errs = [], []
        for s in promo.get("segments", []):
            a, b = self.idx.get(s.get("start_id")), self.idx.get(s.get("end_id"))
            if not a or not b:
                errs.append(f"unknown id {s}"); continue
            if a.episode != b.episode:
                errs.append(f"segment spans episodes {s}"); continue
            if b.end <= a.start:
                errs.append(f"end before start {s}"); continue
            segs.append({"episode": a.episode, "start": round(a.start, 2), "end": round(b.end, 2),
                         "start_id": a.id, "end_id": b.id})
        dur = sum(x["end"] - x["start"] for x in segs)
        if segs and not (MIN_D <= dur <= MAX_D):
            errs.append(f"total duration {dur:.1f}s outside {MIN_D:.0f}-{MAX_D:.0f}s")
        if not segs:
            errs.append("no valid segments")
        return segs, errs

    def auto_fix(self, segs):
        """Last resort, deterministic: stretch the last segment forward (or trim it) to land in range."""
        dur = sum(x["end"] - x["start"] for x in segs)
        last = segs[-1]
        ep = self.eps[last["episode"]]
        evs = [e for e in ep.events if e.kind != "CAMERA"]
        if dur < MIN_D:
            for e in evs:
                if e.end > last["end"]:
                    last["end"], last["end_id"] = round(e.end, 2), e.id
                    if sum(x["end"] - x["start"] for x in segs) >= MIN_D:
                        return segs, "auto-extended end to reach 20s"
        elif dur > MAX_D:
            for e in reversed(evs):
                if last["start"] < e.end < last["end"]:
                    last["end"], last["end_id"] = round(e.end, 2), e.id
                    if sum(x["end"] - x["start"] for x in segs) <= MAX_D:
                        return segs, "auto-trimmed end to fit 60s (cliffhanger may be lost)"
        return segs, None

    def clip_text(self, segs, max_chars=2200):
        lines = []
        for i, s in enumerate(segs):
            ep = self.eps[s["episode"]]
            if len(segs) > 1:
                lines.append(f"--- cut {i+1} ---")
            for e in rules.events_in(ep, s["start"], s["end"]):
                if e.kind == "CAMERA":
                    continue
                t = e.start - s["start"]
                who = e.speaker if e.kind == "DIALOGUE" else e.kind
                lines.append(f"({max(t,0):04.1f}s) {who}: {e.text}")
        txt = "\n".join(lines)
        return txt[:max_chars]

    # ---------- stage 1 ----------
    def find_in_episode(self, n, k=3):
        ep = self.eps[n]
        user = FIND_TMPL.format(context=self.context_upto(n), num=n, logline=ep.logline,
                                script=script_view(ep), k=k)
        cache = self.raw / f"ep{n:02d}_find.json"
        if cache.exists() and cache.stat().st_size > 20:  # resume: never pay twice for an episode
            raw = cache.read_text()
        else:
            raw = llm.chat(SYS_FIND, user)
            cache.write_text(raw)
        data = llm.parse_json(raw)
        return self._validate(data.get("promos", []), source=f"ep{n:02d}", user=user, raw=raw)

    def _validate(self, promos, source, user, raw):
        good, repair = [], []
        for p in promos:
            segs, errs = self.resolve(p)
            (repair if errs else good).append((p, segs, errs))
        if repair:  # one repair round, with the validator's complaints fed back
            msg = "Your previous answer had problems:\n" + "\n".join(
                f"- '{p.get('title')}': {'; '.join(e)}" for p, _, e in repair) + \
                "\nReturn corrected versions of ONLY those promos (same JSON schema). Check durations from the timestamps."
            raw2 = llm.chat(SYS_FIND, user + "\n\nPREVIOUS ANSWER:\n" + raw + "\n\n" + msg, temperature=0.2)
            (self.raw / f"{source}_repair.json").write_text(raw2)
            for p in llm.parse_json(raw2).get("promos", []):
                segs, errs = self.resolve(p)
                if errs and segs:
                    segs, note = self.auto_fix(segs)
                    _, errs = self.resolve({"segments": [{"start_id": s["start_id"], "end_id": s["end_id"]} for s in segs]})
                    if not errs:
                        p.setdefault("flags", []).append(note)
                if not errs:
                    p.setdefault("flags", []).append("repaired by LLM after validator feedback")
                    good.append((p, segs, []))
                else:
                    self.rejected.append({"source": source, "promo": p, "errors": errs})
        out = []
        for p, segs, _ in good:
            p["segments"] = segs
            p["source"] = source
            out.append(p)
        return out

    # ---------- stage 2 ----------
    def cross_episode(self, singles, k=4):
        top = sorted(singles, key=lambda p: -sum(p.get("scores", {}).values()))[:24]
        moments = "\n".join(
            f"- Ep{p['segments'][0]['episode']} [{p['segments'][0]['start_id']} .. {p['segments'][-1]['end_id']}] "
            f"({sum(s['end']-s['start'] for s in p['segments']):.0f}s) {p['title']}: hook={p['hook']} | cliff={p['cliffhanger']}"
            for p in top)
        ctx = "\n".join(f"Ep{e.number}: {e.logline}" for e in self.show)
        user = SERIES_TMPL.format(context=ctx, moments=moments, k=k)
        raw = llm.chat(SYS_SERIES, user, temperature=0.5)
        (self.raw / "series_cross_episode.json").write_text(raw)
        promos = self._validate(llm.parse_json(raw).get("promos", []), "series", user, raw)
        return [p for p in promos if len({s["episode"] for s in p["segments"]}) > 1]

    # ---------- stage 3 ----------
    def judge(self, promos, batch=8):
        def run(chunk):
            clips = "\n\n".join(f"### CLIP {p['id']}\n{self.clip_text(p['segments'])}" for p in chunk)
            raw = llm.chat(SYS_JUDGE, JUDGE_TMPL.format(clips=clips), temperature=0.0)
            (self.raw / f"judge_{chunk[0]['id']}.json").write_text(raw)
            return llm.parse_json(raw).get("verdicts", [])
        chunks = [promos[i:i + batch] for i in range(0, len(promos), batch)]
        verdicts = {}
        with ThreadPoolExecutor(self.workers) as ex:
            for vs in ex.map(run, chunks):
                for v in vs:
                    verdicts[str(v.get("id"))] = v
        for p in promos:
            p["judge"] = verdicts.get(p["id"])

    # ---------- stage 3b: tighten (audit fix, deterministic, no API) ----------
    def tighten(self, p, look=10.0):
        """Audit finding: the model often describes a hook that lands a few seconds INTO the clip.
        If the literal first 3s are weak, slide the start forward to the strongest line within `look`s,
        as long as the promo stays >= 20s."""
        s0 = p["segments"][0]
        ep = self.eps[s0["episode"]]
        h0, _ = rules.hook_check(ep, s0["start"])
        if h0 >= 0.5:
            return
        total = sum(x["end"] - x["start"] for x in p["segments"])
        best = None
        for e in ep.events:
            if e.kind not in ("DIALOGUE", "ACTION") or e.start <= s0["start"] or e.start > s0["start"] + look:
                continue
            if total - (e.start - s0["start"]) < MIN_D:
                break
            h, _ = rules.hook_check(ep, e.start)
            if h > h0 + 0.15 and (not best or h > best[0]):
                best = (h, e)
        if best:
            cut = best[1].start - s0["start"]
            s0["start"], s0["start_id"] = round(best[1].start, 2), best[1].id
            p.setdefault("flags", []).append(f"start trimmed +{cut:.1f}s onto stronger hook line")

    # ---------- stage 4 ----------
    def score(self, p):
        segs = p["segments"]
        first, last = segs[0], segs[-1]
        h, hr = rules.hook_check(self.eps[first["episode"]], first["start"])
        c, cr = rules.cliff_check(self.eps[last["episode"]], last["end"])
        dur = sum(s["end"] - s["start"] for s in segs)
        sc = p.get("scores", {})
        self_avg = sum(float(sc.get(k, 5)) for k in ("hook", "cliffhanger", "standalone")) / 30
        j = p.get("judge") or {}
        judge_avg = (float(j.get("stop", 5)) + float(j.get("clear", 5)) + float(j.get("next", 5))) / 30 if j else None
        dur_fit = 1.0 if 25 <= dur <= 50 else 0.7
        rule = (h + c) / 2
        # unjudged clips get a neutral 0.5: a clip can never win on its own (inflated) self-grade
        final = (0.40 * judge_avg if judge_avg is not None else 0.40 * 0.5) + 0.25 * self_avg + 0.25 * rule + 0.10 * dur_fit
        p.update(duration=round(dur, 1), rule_hook=round(h, 2), rule_hook_reasons=hr, rule_cliff=round(c, 2),
                 rule_cliff_reasons=cr, self_score=round(self_avg, 2),
                 judge_score=round(judge_avg, 2) if judge_avg is not None else None,
                 characters=sorted(rules.speakers(self.eps[first["episode"]], [(s["start"], s["end"]) for s in segs if s["episode"] == first["episode"]])),
                 final=round(final, 3))
        flags = p.setdefault("flags", [])
        if h < 0.3: flags.append("weak literal opener: check first 3s")
        if c < 0.2: flags.append("ending may resolve the tension")
        if j and float(j.get("clear", 10)) <= 4: flags.append("cold viewer confused")
        return p

    @staticmethod
    def overlap(a, b):
        tot = 0.0
        for x in a["segments"]:
            for y in b["segments"]:
                if x["episode"] == y["episode"]:
                    tot += max(0.0, min(x["end"], y["end"]) - max(x["start"], y["start"]))
        return tot / max(1.0, min(a["duration"], b["duration"]))

    def rank(self, promos, per_episode_cap=2):
        promos = sorted(promos, key=lambda p: -p["final"])
        kept, dupes = [], []
        for p in promos:  # drop near-duplicates: same moment, or same final line (audit finding)
            if any(self.overlap(p, k) > 0.5 or p["segments"][-1]["end_id"] == k["segments"][-1]["end_id"] for k in kept):
                dupes.append(p); continue
            kept.append(p)
        # diversity: in the post-first list, at most N promos from the same episode
        ranked, overflow, count = [], [], {}
        for p in kept:
            e = p["segments"][0]["episode"]
            if count.get(e, 0) >= per_episode_cap:
                overflow.append(p); continue
            count[e] = count.get(e, 0) + 1
            ranked.append(p)
        ranked += overflow
        for i, p in enumerate(ranked, 1):
            p["rank"] = i
        return ranked, dupes

    # ---------- run ----------
    def run(self, episodes, k=3, judge_top=40, cross=4):
        self.rejected = []
        singles = []
        with ThreadPoolExecutor(self.workers) as ex:
            for n, res in zip(episodes, ex.map(lambda n: self._safe(self.find_in_episode, n, k), episodes)):
                self.log(f"ep{n:02d}: {len(res)} promos")
                singles += res
        crosses = self._safe(self.cross_episode, singles, cross) if cross and len(singles) > 3 else []
        self.log(f"cross-episode: {len(crosses)} promos")
        allp = singles + crosses
        for i, p in enumerate(allp, 1):
            p["id"] = f"P{i:03d}"
        for p in allp:
            self.tighten(p)
            self.score(p)  # pre-score so we only pay the judge for plausible candidates
        pool = sorted(allp, key=lambda p: -p["final"])[:judge_top]
        self._safe(self.judge, pool)
        for p in allp:
            p["flags"] = [f for f in p.get("flags", []) if f and not f.startswith(("weak literal", "ending may", "cold viewer"))]
            self.score(p)
        ranked, dupes = self.rank(allp)
        return ranked, dupes

    def _safe(self, fn, *a):
        try:
            return fn(*a)
        except Exception as ex:  # one bad episode must not kill a 50-episode run
            self.log(f"ERROR in {fn.__name__}{a[:1]}: {ex}")
            self.rejected.append({"source": f"{fn.__name__}{a[:1]}", "errors": [str(ex)]})
            return []
