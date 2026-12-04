"""One tiny client for any OpenAI-compatible chat endpoint.

Swapping models = changing env vars, not code:
  Gemini (free):  LLM_BASE_URL=https://generativelanguage.googleapis.com/v1beta/openai  LLM_MODEL=gemini-flash-latest
  Groq (free):    LLM_BASE_URL=https://api.groq.com/openai/v1                           LLM_MODEL=llama-3.3-70b-versatile
  OpenAI:         LLM_BASE_URL=https://api.openai.com/v1                                 LLM_MODEL=gpt-4.1-mini
  Ollama (local): LLM_BASE_URL=http://localhost:11434/v1                                LLM_MODEL=qwen2.5:14b
"""
import json, os, re, threading, time
import requests

BASE_URL = os.environ.get("LLM_BASE_URL", "https://generativelanguage.googleapis.com/v1beta/openai").rstrip("/")
# LLM_MODEL may be a comma list: on a quota (429 RESOURCE_EXHAUSTED) error we fall through to the next model.
MODELS = [m.strip() for m in os.environ.get("LLM_MODEL", "gemini-3-flash-preview").split(",") if m.strip()]
MODEL = MODELS[0]
USED = {}  # model -> calls, recorded in run_meta
API_KEY = os.environ.get("LLM_API_KEY", "proxy-injected")  # in the cloud sandbox a proxy injects the real key
MIN_GAP = float(os.environ.get("LLM_MIN_GAP_S", "4.5"))     # free-tier RPM guard
_last = [0.0]
_lock = threading.Lock()
EFFORT = os.environ.get("LLM_REASONING_EFFORT", "")  # e.g. 'low' on Gemini 2.5+/OpenAI o-series


def chat(system: str, user: str, temperature=0.4, max_retries=8) -> str:
    for attempt in range(max_retries):
        with _lock:  # shared rate limiter across worker threads
            wait = MIN_GAP - (time.time() - _last[0])
            if wait > 0:
                time.sleep(wait)
            _last[0] = time.time()
        body = {"model": MODELS[0], "temperature": temperature, "response_format": {"type": "json_object"},
                "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]}
        if EFFORT:
            body["reasoning_effort"] = EFFORT
        try:
            r = requests.post(
                f"{BASE_URL}/chat/completions",
                headers={"Authorization": f"Bearer {API_KEY}", "Content-Type": "application/json"},
                json=body,
                timeout=180,
            )
            if r.status_code == 429 and "quota" in r.text.lower() and len(MODELS) > 1:
                with _lock:
                    if MODELS and MODELS[0] == body["model"]:
                        MODELS.pop(0)  # daily quota gone: switch model, don't wait
                continue
            if r.status_code in (429, 500, 502, 503, 504):
                time.sleep(min(60, 5 * 2 ** attempt))
                continue
            r.raise_for_status()
            USED[body["model"]] = USED.get(body["model"], 0) + 1
            return r.json()["choices"][0]["message"]["content"]
        except requests.RequestException as ex:
            if attempt == max_retries - 1:
                raise
            time.sleep(min(60, 5 * 2 ** attempt))
    raise RuntimeError("LLM call failed after retries")


def parse_json(text: str):
    text = text.strip()
    text = re.sub(r"^```(?:json)?|```$", "", text, flags=re.M).strip()
    for cand in (text, (re.search(r"\{.*\}", text, re.S) or [None])[0]):
        if not cand:
            continue
        try:
            d = json.loads(cand)
            return {"promos": d} if isinstance(d, list) else d  # some models return a bare list
        except json.JSONDecodeError:
            # salvage: keep every complete promo object we can parse
            objs = re.findall(r"\{[^{}]*\"segments\"\s*:\s*\[[^\]]*\][^{}]*(?:\{[^{}]*\}[^{}]*)*\}", cand, re.S)
            good = []
            for o in objs:
                try: good.append(json.loads(o))
                except json.JSONDecodeError: pass
            if good:
                return {"promos": good}
    return {}
