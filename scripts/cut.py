"""Cut clips from an episode on clean sentence boundaries, with word timings, and print start/end text.

Usage: python cut.py [--exact] <episode> <clips.txt> <out-dir> [only-this-name ...]

clips.txt lines: START|END|name   (e.g. 00:39:20.6|00:39:46.6|08-burnout). Lines starting with # are skipped.
Writes <out-dir>/<name>.mp3 and <out-dir>/<name>.json (word timings).

START and END only need to be close (within ~4 s): each clip is transcribed with a few seconds of
margin, then its edges move to the nearest sentence start / end (punctuation or a pause), so it never
opens with the tail of the previous sentence or stops mid-sentence. Words Whisper invents over
silence are dropped. --exact cuts at the given times instead.
"""
import json
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import drop_quiet_words, duration, ff, load_pcm, load_show, transcribe, word_list  # noqa: E402

MARGIN = 7.0     # seconds transcribed on each side of the requested cut (more than REACH)
REACH = 4.0      # how far an edge may move forward (start later / end later)
BACK_MAX = 2.5   # how far an edge may move back, to a full stop only
PAUSE_REACH = 1.0  # how far an edge may move forward to a pause without a full stop
PAUSE = 0.5      # a gap this long between words counts as a sentence break
LEAD, TAIL = 0.15, 0.35   # silence kept before the first / after the last word
ENDS = (".", "?", "!", "…")

args = [a for a in sys.argv[1:] if a != "--exact"]
exact = "--exact" in sys.argv
if len(args) < 3:
    sys.exit(__doc__)
src, clips_file, out = args[0], args[1], args[2]
only = set(args[3:])
os.makedirs(out, exist_ok=True)
lang = load_show().get("language", "auto")
src_len = duration(src)


def secs(t):
    v = 0.0
    for part in t.split(":"):
        v = v * 60 + float(part)
    return v


def hms(t):
    return f"{int(t // 3600):02d}:{int(t % 3600 // 60):02d}:{t % 60:04.1f}"


def boundary_after(ws, k):
    """How good a break lies after word k: 0 sentence punctuation, 1 a pause only, None no break."""
    if ws[k]["w"].endswith(ENDS):
        return 0
    return 1 if ws[k + 1]["s"] - ws[k]["e"] >= PAUSE else None


def pick(cands, target, back):
    """Choose a break for an edge. cands: (time, index, quality). Returns an index or None.

    Full stops first: the closest one from `back` s before to 0.3 s after the target, else the first one
    up to REACH ahead, else the last one up to BACK_MAX behind. A pause stands in for a missing full stop
    only near the target or up to PAUSE_REACH ahead, since speakers also pause mid-sentence.
    """
    for q in (0, 1):
        cs = [c for c in cands if c[2] == q]
        near = [c for c in cs if target - back <= c[0] <= target + 0.3]
        if near:
            return min(near, key=lambda c: abs(c[0] - target))[1]
        ahead = [c for c in cs if target + 0.3 < c[0] <= target + (REACH if q == 0 else PAUSE_REACH)]
        if ahead:
            return min(ahead)[1]
        behind = [c for c in cs if target - BACK_MAX <= c[0] < target - back]
        if behind and q == 0:
            return max(behind)[1]
    return None


def snap(start, end, tmp):
    """Return (start, end, words) with edges on sentence boundaries; times in episode seconds."""
    a = max(0.0, start - MARGIN)
    b = min(src_len, end + MARGIN)
    ff("-ss", f"{a:.3f}", "-to", f"{b:.3f}", "-i", src, "-ac", "1", "-ar", "16000", tmp)
    _, segs = transcribe(tmp, lang, words=True)
    pcm, rate = load_pcm(tmp)
    ws = drop_quiet_words(word_list(segs), pcm, rate)
    for w in ws:
        w["s"] += a
        w["e"] += a
    if not ws:
        return start, end, [], ["start", "end"]
    # break between words k-1 and k; the window's own edges count only at the episode's start / end
    breaks = [(k, boundary_after(ws, k - 1)) for k in range(1, len(ws))]
    if a == 0:
        breaks.insert(0, (0, 0))
    # start: a sentence that began just before the cut (missed lead-in) is kept; a longer tail of the
    # previous sentence is skipped by moving forward to the next sentence
    warn = []
    i = pick([(ws[k]["s"], k, q) for k, q in breaks if q is not None], start, 0.5)
    if i is None:   # no break close by: first whole word after the requested start
        i = next((k for k, w in enumerate(ws) if w["s"] >= start - 0.1), 0)
        warn.append("start")
    ends = [(k - 1, q) for k, q in breaks if q is not None and k - 1 >= i]
    if b == src_len:
        ends.append((len(ws) - 1, 0))
    # end: let the sentence in progress finish rather than cutting it short
    j = pick([(ws[k]["e"], k, q) for k, q in ends], end, 0.3)
    if j is None:   # last whole word before the requested end
        j = max([k for k, w in enumerate(ws) if w["e"] <= end + 0.1 and k >= i] or [len(ws) - 1])
        warn.append("end")
    s = ws[i]["s"] - LEAD
    if i > 0:
        s = max(s, (ws[i - 1]["e"] + ws[i]["s"]) / 2)
    e = ws[j]["e"] + TAIL
    if j < len(ws) - 1:
        e = min(e, (ws[j]["e"] + ws[j + 1]["s"]) / 2)
    return max(0.0, s), min(src_len, e), ws[i:j + 1], warn


with tempfile.TemporaryDirectory() as work:
    for line in open(clips_file):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        start, end, name = (x.strip() for x in line.split("|"))
        if only and name not in only:
            continue
        s, e = secs(start), secs(end)
        note = ""
        if exact:
            words = None
        else:
            s2, e2, words, warn = snap(s, e, os.path.join(work, "margin.wav"))
            if warn:
                note += f"   CHECK: no sentence break near the {' and '.join(warn)}, cut at the nearest word\n"
            if words:
                if abs(s2 - s) > 0.05 or abs(e2 - e) > 0.05:
                    note += f"   snapped: {hms(s2)}|{hms(e2)}  (start {s2 - s:+.1f}s, end {e2 - e:+.1f}s)\n"
                s, e = s2, e2
                words = [dict(w, s=round(w["s"] - s, 2), e=round(w["e"] - s, 2)) for w in words]
        mp3 = f"{out}/{name}.mp3"
        ff("-ss", f"{s:.3f}", "-to", f"{e:.3f}", "-i", src,
           "-af", "afade=t=in:d=0.15,areverse,afade=t=in:d=0.3,areverse,loudnorm=I=-14:TP=-1.5:LRA=11",
           "-ar", "44100", "-b:a", "192k", mp3)
        if not words:
            _, segs = transcribe(mp3, lang, words=True)
            pcm, rate = load_pcm(mp3)
            words = drop_quiet_words(word_list(segs), pcm, rate)
        json.dump(words, open(f"{out}/{name}.json", "w"), ensure_ascii=False)
        text = " ".join(w["w"] for w in words)
        print(f"== {name} ({duration(mp3):.1f}s)\n{note}   START: {text[:80]}\n   END:   {text[-80:]}")
