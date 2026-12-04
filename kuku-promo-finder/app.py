"""Streamlit front end for the Kuku Promo Finder.

Upload a zip of screenplay .txt files -> ranked 20-60s promos with timestamps, hook, cliffhanger and why.
Run locally:  streamlit run app.py
"""
import io
import json
import os
import tempfile
import threading
import time
import zipfile
from pathlib import Path

import pandas as pd
import streamlit as st

from promo_finder import llm, rules
from promo_finder.parse import fmt, load_show
from promo_finder.pipeline import Pipeline
from run import seg_str, write_outputs

st.set_page_config(page_title="Kuku Promo Finder", layout="wide")


def secret(name, default=""):
    try:
        return st.secrets.get(name, os.environ.get(name, default))
    except Exception:
        return os.environ.get(name, default)


# ---------------- sidebar: model settings ----------------
with st.sidebar:
    st.header("Model")
    api_key = st.text_input("API key", value=secret("LLM_API_KEY"), type="password",
                            help="Gemini free key from aistudio.google.com. Never stored.")
    base_url = st.text_input("Base URL (any OpenAI-compatible API)",
                             value=secret("LLM_BASE_URL", "https://generativelanguage.googleapis.com/v1beta/openai"))
    models = st.text_input("Model(s), comma = fallback on quota",
                           value=secret("LLM_MODEL", "gemini-2.5-flash,gemini-3.5-flash,gemini-3.1-flash-lite,gemini-3-flash-preview"))
    st.header("Run")
    per_ep = st.slider("Promos per episode (max)", 1, 3, 3)
    judge_top = st.slider("Clips sent to fresh-viewer judge", 0, 40, 16)
    cross = st.checkbox("Try cross-episode promos", value=False)
    st.caption("Free tier ≈ 20 requests/day per model: start with a few episodes.")

st.title("🎬 Kuku Promo Finder")
st.write("Upload a microdrama's screenplays and get a **ranked shortlist of 20–60s promos**: episode, exact "
         "timestamps, the hook (first 3s), the cliffhanger and why it works. "
         "*The AI judges the drama; code owns the timestamps.*")

up = st.file_uploader("Screenplays: a .zip of episode .txt files, or the .txt files themselves",
                      type=["zip", "txt"], accept_multiple_files=True)

if "result" not in st.session_state:
    st.session_state.result = None

show = None
if up:
    work = Path(tempfile.mkdtemp(prefix="show_"))
    for f in up:
        if f.name.lower().endswith(".zip"):
            with zipfile.ZipFile(io.BytesIO(f.getvalue())) as z:
                for m in z.namelist():
                    if m.lower().endswith(".txt") and not m.startswith("__MACOSX"):
                        (work / Path(m).name).write_bytes(z.read(m))
        else:
            (work / f.name).write_bytes(f.getvalue())
    show = load_show(work)
    show = [e for e in show if e.events]
    if not show:
        st.error("No episodes with timestamped lines found in the upload.")
    else:
        nums = [e.number for e in show]
        c1, c2, c3 = st.columns(3)
        c1.metric("Episodes", len(show))
        c2.metric("Timestamped lines", sum(len(e.events) for e in show))
        c3.metric("Runtime", f"{sum(e.duration for e in show) / 60:.0f} min")
        lo, hi = st.select_slider("Episodes to analyse", options=nums,
                                  value=(nums[0], nums[min(2, len(nums) - 1)]))
        sel = [e for e in show if lo <= e.number <= hi]
        st.caption(f"≈ {len(sel) + (len(sel) * per_ep + 7) // 8 + (1 if cross else 0)} API calls")

        if st.button(f"Find promos in episodes {lo}–{hi}", type="primary", disabled=not api_key):
            llm.API_KEY = api_key
            llm.BASE_URL = base_url.rstrip("/")
            llm.MODELS[:] = [m.strip() for m in models.split(",") if m.strip()]
            llm.MODEL = llm.MODELS[0]
            llm.USED.clear()
            out = Path(tempfile.mkdtemp(prefix="run_"))
            logs = []
            pipe = Pipeline(sel, out, workers=4, log=logs.append)
            t0 = time.time()
            with st.status(f"Reading {len(sel)} episodes…", expanded=True) as status:
                box = {}
                th = threading.Thread(target=lambda: box.update(
                    res=pipe.run([e.number for e in sel], k=per_ep, judge_top=judge_top, cross=4 if cross else 0)))
                th.start()
                shown = 0
                while th.is_alive():  # stream progress from the worker thread
                    time.sleep(0.5)
                    for line in logs[shown:]:
                        st.write(("⚠️ " if "ERROR" in line else "✅ ") + line)
                    shown = len(logs)
                th.join()
                for line in logs[shown:]:
                    st.write(("⚠️ " if "ERROR" in line else "✅ ") + line)
                ranked, dupes = box.get("res", ([], []))
                meta = {"show": "uploaded show", "model": ",".join(llm.USED) or llm.MODEL, "calls_per_model": dict(llm.USED),
                        "base_url": llm.BASE_URL, "episodes": len(sel), "seconds": round(time.time() - t0),
                        "llm_calls_approx": len(list((out / "raw_llm").glob("*.json"))), "rejected": len(pipe.rejected)}
                write_outputs(out, ranked, dupes, pipe.rejected, meta)
                status.update(label=f"Done: {len(ranked)} promos in {meta['seconds']}s", state="complete",
                              expanded=False)
            buf = io.BytesIO()
            with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
                for p in out.rglob("*"):
                    if p.is_file():
                        z.write(p, p.relative_to(out))
            st.session_state.result = {"ranked": ranked, "meta": meta, "zip": buf.getvalue(),
                                       "eps": {e.number: e for e in sel}}

# ---------------- results ----------------
res = st.session_state.result
if res:
    ranked, meta, eps = res["ranked"], res["meta"], res["eps"]
    st.subheader(f"Ranked promos ({len(ranked)})")
    st.caption(f"Model: {meta['model']} · {meta['llm_calls_approx']} calls · {meta['seconds']}s · "
               f"{meta['rejected']} rejected by the validator")
    if not ranked:
        st.warning("No promos returned. Check the key, the model names or the quota (HTTP 429 = free-tier limit).")
    else:
        df = pd.DataFrame([{
            "rank": p["rank"], "promo": p.get("title"), "segments": seg_str(p), "sec": p["duration"],
            "hook (first 3s)": p.get("hook"), "cliffhanger": p.get("cliffhanger"), "why": p.get("why"),
            "score": p["final"], "fresh-viewer": p.get("judge_score"), "flags": "; ".join(p.get("flags", [])),
        } for p in ranked])
        st.dataframe(df, use_container_width=True, hide_index=True)

        st.subheader("Top picks, with the actual script lines")
        for p in ranked[:5]:
            j = p.get("judge") or {}
            with st.expander(f"#{p['rank']}  {p.get('title')}  ·  {seg_str(p)}  ·  {p['duration']}s",
                             expanded=p["rank"] == 1):
                a, b = st.columns(2)
                a.markdown(f"**Hook:** {p.get('hook')}\n\n**Cliffhanger:** {p.get('cliffhanger')}\n\n**Why:** {p.get('why')}")
                b.markdown(f"**Score:** {p['final']} · fresh-viewer {p.get('judge_score')} "
                           f"(stop {j.get('stop')}, clear {j.get('clear')}, next {j.get('next')})\n\n"
                           f"**Fresh-viewer note:** {j.get('note', '–')}\n\n"
                           f"**Flags:** {'; '.join(p.get('flags', [])) or 'none'}")
                lines = []
                for s in p["segments"]:
                    ep = eps.get(s["episode"])
                    if not ep:
                        continue
                    lines.append(f"── Episode {s['episode']}  {fmt(s['start'])} → {fmt(s['end'])} ──")
                    for e in rules.events_in(ep, s["start"], s["end"]):
                        if e.kind == "CAMERA":
                            continue
                        who = e.speaker if e.kind == "DIALOGUE" else e.kind
                        lines.append(f"{fmt(e.start)}  {who}: {e.text}")
                st.code("\n".join(lines), language=None)

        c1, c2, c3 = st.columns(3)
        c1.download_button("⬇️ CSV", df.to_csv(index=False).encode(), "promos_ranked.csv", "text/csv")
        c2.download_button("⬇️ JSON", json.dumps(ranked, indent=2).encode(), "promos_ranked.json", "application/json")
        c3.download_button("⬇️ All raw outputs (zip)", res["zip"], "promo_run_outputs.zip", "application/zip")
