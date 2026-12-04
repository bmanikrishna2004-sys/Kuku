"""Cheap, transparent checks the LLM cannot fudge: duration, what is literally on screen in the
first 3 seconds, and how the clip ends. Used to validate, to repair, and as a second opinion in ranking."""
import re

HOOK_WORDS = re.compile(r"\b(slap\w*|kiss\w*|pregnan\w*|divorce\w*|kill\w*|dead|die[sd]?|murder\w*|blood\w*|knife|"
                        r"sword|gun|pistol|poison\w*|betray\w*|liar|lie[sd]?|how dare|marry|married|wedding|duke|"
                        r"scream\w*|slams?|shov\w*|grab\w*|chok\w*|faint\w*|collaps\w*|tear\w*|rip\w*|throw\w*|"
                        r"strik\w*|punch\w*|bastard|whore|traitor|arrest\w*|guilty|secret|truth|never|disown\w*|"
                        r"humiliat\w*|kneel\w*|beg\w*|fire|burn\w*|shot|fall\w*)\b", re.I)
SHOCK_EMO = re.compile(r"(shock|furious|outrag|scream|horrif|enraged|desperate|venom|cruel|gloat|menac|"
                       r"threat|accus|defiant|cold|mock|sneer|panic|terrif|explod|sob|devastat)", re.I)
OMINOUS = re.compile(r"(cliffhanger|ominous|cut to black|freeze|sting|gasp|drone|swell|silence|thud)", re.I)


def events_in(ep, start, end):
    return [e for e in ep.events if e.end > start + 0.01 and e.start < end - 0.01]


def hook_check(ep, start):
    win = events_in(ep, start, start + 3.0)
    spoken = [e for e in win if e.kind == "DIALOGUE"]
    acts = [e for e in win if e.kind in ("ACTION", "SOUND", "CAMERA")]
    score = 0.0
    reasons = []
    if spoken:
        score += 0.3; reasons.append("line in first 3s")
    txt = " ".join(e.text for e in win)
    if HOOK_WORDS.search(txt):
        score += 0.35; reasons.append("hook keyword")
    if any(SHOCK_EMO.search(e.emotion) for e in spoken):
        score += 0.2; reasons.append("charged delivery")
    if "!" in txt or "?" in txt:
        score += 0.15; reasons.append("!/? in opener")
    if not spoken and not acts:
        reasons.append("dead air")
    return min(score, 1.0), reasons


def cliff_check(ep, end):
    win = events_in(ep, end - 3.0, end)
    txt = " ".join(e.text for e in win)
    score, reasons = 0.0, []
    if ep.duration - end <= 4.0:
        score += 0.4; reasons.append("ends at episode cliffhanger")
    if "?" in txt or re.search(r"(\.\.\.|—|–)\"?\s*$", txt.strip()):
        score += 0.25; reasons.append("open question / cut-off line")
    if OMINOUS.search(txt):
        score += 0.2; reasons.append("ominous beat")
    if HOOK_WORDS.search(txt):
        score += 0.15; reasons.append("charged final beat")
    return min(score, 1.0), reasons


def speakers(ep, segs):
    names = set()
    for s, e in segs:
        names |= {x.speaker for x in events_in(ep, s, e) if x.kind == "DIALOGUE"}
    return names
