"""Deterministic screenplay parser: turns Kuku screenplay .txt files into timestamped events.

No AI here on purpose: timestamps are facts, so code owns them.
"""
import re
from dataclasses import dataclass, field, asdict
from pathlib import Path

TS = r"(\d+):(\d+(?:\.\d+)?)"
BLOCK_RE = re.compile(r"^\*\*(?P<label>[^*]+?):\*\*\s*$")
TIME_RE = re.compile(rf"Start:\s*\({TS}\)\s*\|\s*End:\s*\({TS}\)")
SCENE_RE = re.compile(r"^SCENE\s+(\d+)")


def to_sec(m, s):
    return int(m) * 60 + float(s)


def fmt(t: float) -> str:
    m, s = divmod(max(t, 0.0), 60)
    return f"{int(m):02d}:{s:05.2f}"


@dataclass
class Event:
    id: str          # e.g. "E07-L034" -- the ONLY handle the LLM may use
    episode: int
    scene: int
    kind: str        # DIALOGUE | ACTION | CAMERA | SOUND
    speaker: str
    emotion: str
    start: float
    end: float
    text: str


@dataclass
class Episode:
    number: int
    file: str
    logline: str
    continuity: str
    duration: float
    events: list = field(default_factory=list)

    def by_id(self):
        return {e.id: e for e in self.events}


def parse_episode(path: Path) -> Episode:
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    num, logline, cont = None, "", ""
    for ln in lines[:12]:
        if ln.startswith("EPISODE NUMBER:"):
            num = int(re.search(r"(\d+)", ln).group(1))
        elif ln.startswith("EPISODE LOGLINE:"):
            logline = ln.split(":", 1)[1].strip()
        elif ln.startswith("CONTINUITY NOTES:"):
            cont = ln.split(":", 1)[1].strip()
    if num is None:
        num = int(re.search(r"episode-(\d+)", path.name).group(1))
    events, scene, i, n = [], 0, 0, 0
    while i < len(lines):
        ln = lines[i].strip()
        sm = SCENE_RE.match(ln)
        if sm:
            scene = int(sm.group(1))
        bm = BLOCK_RE.match(ln)
        if bm and i + 1 < len(lines):
            tm = TIME_RE.search(lines[i + 1])
            if tm:
                label = bm.group("label").strip()
                text_lines, j = [], i + 2
                while j < len(lines) and lines[j].strip() and not BLOCK_RE.match(lines[j].strip()) \
                        and not lines[j].startswith("---") and not SCENE_RE.match(lines[j].strip()):
                    text_lines.append(lines[j].strip())
                    j += 1
                up = label.upper()
                if up == "CAMERA":
                    kind, spk, emo = "CAMERA", "", ""
                elif up == "ACTION":
                    kind, spk, emo = "ACTION", "", ""
                elif up.startswith("SOUND"):
                    kind, spk, emo = "SOUND", "", ""
                else:
                    kind = "DIALOGUE"
                    em = re.match(r"(.+?)\s*\((.*)\)\s*$", label)
                    spk, emo = (em.group(1).strip(), em.group(2).strip()) if em else (label, "")
                n += 1
                events.append(Event(
                    id=f"E{num:02d}-L{n:03d}", episode=num, scene=scene, kind=kind, speaker=spk,
                    emotion=emo, start=to_sec(tm.group(1), tm.group(2)), end=to_sec(tm.group(3), tm.group(4)),
                    text=" ".join(text_lines).strip(),
                ))
                i = j
                continue
        i += 1
    duration = max((e.end for e in events), default=0.0)
    return Episode(num, path.name, logline, cont, duration, events)


def load_show(folder) -> list:
    eps = [parse_episode(p) for p in sorted(Path(folder).glob("*.txt"))]
    return sorted(eps, key=lambda e: e.number)


def script_view(ep: Episode, include_camera=False) -> str:
    """Compact, ID-tagged transcript the LLM reads. Camera lines are dropped by default to save tokens
    (ACTION lines already carry the visual beats)."""
    out = []
    for e in ep.events:
        if e.kind == "CAMERA" and not include_camera:
            continue
        who = f"{e.speaker} ({e.emotion})" if e.kind == "DIALOGUE" else e.kind
        out.append(f"[{e.id}] {fmt(e.start)}-{fmt(e.end)} {who}: {e.text}")
    return "\n".join(out)


if __name__ == "__main__":
    import sys
    show = load_show(sys.argv[1])
    for ep in show:
        kinds = {}
        for e in ep.events:
            kinds[e.kind] = kinds.get(e.kind, 0) + 1
        print(ep.number, f"{ep.duration:.1f}s", len(ep.events), kinds)
    print("total events", sum(len(e.events) for e in show))
    print(script_view(show[0])[:1500])
