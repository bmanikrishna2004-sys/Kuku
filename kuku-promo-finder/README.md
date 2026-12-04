# Kuku Promo Finder (Problem 1: Find the Promos)

Reads a microdrama screenplay folder and returns a **ranked shortlist of 20-60s promos**: episode, start/end timestamp of
every segment, hook, cliffhanger, one-line why, scores and review flags for the editor.

## Run
```bash
pip install requests
export LLM_API_KEY=<your key>          # Gemini free tier key from aistudio.google.com
export LLM_MODEL=gemini-3-flash-preview
python run.py --show "data/<Show folder>" --out outputs/my_run
```
Outputs in `outputs/my_run/`: `report.md` (read this), `promos_ranked.csv` / `.json`, `raw_llm/` (every unedited
model response), `rejected_by_validator.json`, `near_duplicates_dropped.json`, `baseline_rules_only.json`, `run_meta.json`.

Useful flags: `--episodes 1-10`, `--per-episode 3`, `--cross 4` (cross-episode montages), `--judge-top 40`,
`--baseline-only` (no API, rule-based only).

## Swap the model (no code change)
Any OpenAI-compatible endpoint works:
| Provider | LLM_BASE_URL | LLM_MODEL |
|---|---|---|
| Gemini (default, free) | https://generativelanguage.googleapis.com/v1beta/openai | gemini-3-flash-preview |
| Groq (free) | https://api.groq.com/openai/v1 | llama-3.3-70b-versatile |
| OpenAI | https://api.openai.com/v1 | gpt-4.1-mini |
| Ollama (local) | http://localhost:11434/v1 | qwen2.5:14b |

## Pipeline
1. **Parse (code):** screenplay -> timestamped events with stable line IDs (`E07-L034`).
2. **Find (LLM, per episode):** propose up to 3 promos as *line-ID ranges* + hook/cliffhanger/why + self-scores.
   The model never writes timestamps.
3. **Validate & repair (code + 1 LLM retry):** unknown IDs, cross-episode segments and durations outside 20-60s are rejected;
   errors are fed back once; last resort is a deterministic extend/trim (flagged).
4. **Cross-episode (LLM, 1 call):** montage promos stitched from the strongest moments.
5. **Cold-viewer judge (LLM):** sees only the clip text, no show context: stop-scroll / clear / need-next, 1-10.
6. **Rank (code):** 0.40 judge + 0.25 self-score + 0.25 literal rule checks on the first/last 3s + 0.10 duration fit;
   near-duplicate removal; max 2 per episode at the top of the list.

Input pack is Kuku-confidential: `data/` and `outputs/` must not be published.
