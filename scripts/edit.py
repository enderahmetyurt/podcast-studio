"""Join raw recordings into one file and edit out retakes, false starts and long pauses.

Usage:
  python edit.py prep <work-dir> <recording> [<recording> ...] [--tracks] [--no-level] [--language tr]
  python edit.py render <work-dir> <out.wav> [--max-pause 1.2] [--keep-pause 0.6] [--dry-run]

prep joins the recordings in the given order into <work-dir>/raw.wav (each one brought to -16 LUFS with a
fixed gain unless --no-level). With --tracks the recordings are parallel tracks of one session (one per speaker, as
remote recording tools export them): they are mixed on top of each other instead, and each transcript
line is labeled with the speaker whose track is loudest. Then it transcribes with word timings and writes:
  raw.wav          the joined (or mixed) recording
  words.json       word timings [{"w", "s", "e"}] in raw.wav seconds
  transcript.txt   one line per phrase: [start-end] text, with pause, untranscribed-audio and
                   file-boundary markers between lines
  hints.txt        lines that start like a line shortly before them (likely retakes)
  cuts.txt         empty cut list to fill in

cuts.txt lines: START|END|note   (times as seconds or [HH:]MM:SS.s). Lines starting with # are skipped.

render removes every cut in cuts.txt, snapping each edge to the quietest point within 0.3 s, and
shortens every pause longer than --max-pause to --keep-pause. Each join gets a short fade, so no
clicks. --dry-run prints what would be removed (with the words on both sides of each cut) and
writes nothing.
"""
import argparse
import json
import os
import re
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import duration, ff, load_pcm, load_show, transcribe, word_list  # noqa: E402

RATE = 16000          # analysis sample rate
FRAME = 0.02          # analysis frame (s)
LINE_GAP = 0.7        # a word gap this long starts a new transcript line
MARK_GAP = 1.0        # quiet gaps this long get a pause marker in the transcript
LOUD_GAP = 2.0        # loud gaps this long get an untranscribed-audio marker (shorter ones are fillers)
SNAP = 0.3            # how far a cut edge may move to find silence
FADE = 0.012          # fade at every join (s)
TARGET_LUFS = -16.0   # each file is brought to this loudness before joining
LEAD_IN = 0.3         # silence put back before the first word when a cut removes the very start
RETAKE_WINDOW = 45.0  # how far back a restarted line may look
ENDS = (".", "?", "!", "…")


# ------------------------------------------------------------------ helpers

def secs(t):
    v = 0.0
    for part in str(t).strip().split(":"):
        v = v * 60 + float(part)
    return v


def stamp(t):
    h, rem = divmod(t, 3600)
    m, s = divmod(rem, 60)
    return f"{int(h)}:{int(m):02d}:{s:04.1f}" if h >= 1 else f"{int(m):02d}:{s:04.1f}"


def frame_db(pcm, rate):
    """dB level of each FRAME of the signal."""
    import numpy as np
    n = int(FRAME * rate)
    k = len(pcm) // n
    if k == 0:
        return np.array([-120.0])
    f = pcm[:k * n].reshape(k, n)
    return 20 * np.log10(np.sqrt(np.mean(f ** 2, axis=1)) + 1e-9)


def silence_floor(db):
    """Level below which a frame counts as a pause: 35 dB under loud speech, kept in -50..-30 dB."""
    import numpy as np
    speech = float(np.percentile(db, 90))
    return min(-30.0, max(-50.0, speech - 35.0))


def quiet_runs(db, floor, min_len):
    """[(start, end)] in seconds of runs of frames below `floor` lasting at least `min_len`."""
    runs, start = [], None
    for i, v in enumerate(list(db) + [0.0]):
        if v < floor and start is None:
            start = i
        elif v >= floor and start is not None:
            if (i - start) * FRAME >= min_len:
                runs.append((start * FRAME, i * FRAME))
            start = None
    return runs


def loud_share(db, floor, a, b):
    """Share of frames between a and b seconds that are above the pause floor."""
    seg = db[int(a / FRAME):max(int(b / FRAME), int(a / FRAME) + 1)]
    return float((seg >= floor).mean()) if len(seg) else 0.0


def loudness(path):
    """Integrated loudness (LUFS) of a file, from ffmpeg's loudnorm measurement pass."""
    err = subprocess.run(["ffmpeg", "-nostdin", "-hide_banner", "-i", path, "-af",
                          "loudnorm=I=-16:print_format=json", "-f", "null", "-"],
                         capture_output=True, text=True).stderr
    m = re.search(r'"input_i"\s*:\s*"(-?[\d.]+|-inf)"', err)
    return float(m.group(1)) if m and m.group(1) != "-inf" else None


def norm_words(text):
    return [w for w in re.sub(r"[^\w\s]", " ", text.lower()).split() if w]


# ------------------------------------------------------------------ prep

def prep(a):
    os.makedirs(a.work, exist_ok=True)
    for f in a.recordings:
        if not os.path.isfile(f):
            sys.exit(f"File not found: {f}")
    lang = a.language or load_show().get("language", "auto")

    # Every file becomes 44.1 kHz stereo; leveling evens out takes or mics recorded at different gains.
    # One fixed gain per file, from its measured loudness: loudnorm's dynamic mode would ride the gain
    # and pull room noise in quiet stretches (and at the very start) up to speech level.
    inputs, chains, labels, starts, t = [], [], [], [], 0.0
    for i, f in enumerate(a.recordings):
        d = duration(f)
        starts.append((t, os.path.basename(f)))
        if not a.tracks:
            t += d
        inputs += ["-i", f]
        fade = "" if a.tracks else f",afade=t=in:d={FADE},afade=t=out:st={max(0.0, d - FADE):.3f}:d={FADE}"
        level = ""
        if not a.no_level:
            lufs = loudness(f)
            if lufs is not None:
                gain = max(-20.0, min(30.0, TARGET_LUFS - lufs))
                level = f"volume={gain:.2f}dB,alimiter=limit=0.89:level=false,"
                print(f"   {os.path.basename(f)}: {lufs:.1f} LUFS, gain {gain:+.1f} dB")
        chains.append(f"[{i}:a]aresample=44100,{level}aformat=sample_fmts=s16:channel_layouts=stereo{fade}[a{i}]")
        labels.append(f"[a{i}]")
    raw = os.path.join(a.work, "raw.wav")
    if a.tracks:
        join = f"amix=inputs={len(labels)}:duration=longest:normalize=0,alimiter=limit=0.89"
        print(f"Mixing {len(a.recordings)} parallel track(s)...")
    else:
        join = f"concat=n={len(labels)}:v=0:a=1"
        print(f"Joining {len(a.recordings)} file(s)...")
    graph = ";".join(chains) + ";" + "".join(labels) + f"{join}[out]"
    ff(*inputs, "-filter_complex", graph, "-map", "[out]", raw)
    total = duration(raw)
    if a.tracks:
        starts = starts[:1]
    else:
        # loudnorm can change length by a few ms; rescale file boundaries to the joined length
        scale = total / t if t else 1.0
        starts = [(s * scale, name) for s, name in starts]
    speakers = []
    if a.tracks:
        import numpy as np
        for f in a.recordings:
            p, r = load_pcm(f, RATE)
            speakers.append((os.path.splitext(os.path.basename(f))[0], frame_db(p, r)))
            del p

    def speaker(s, e):
        if not speakers:
            return ""
        lo, hi = int(s / FRAME), max(int(e / FRAME), int(s / FRAME) + 1)
        best = max(speakers, key=lambda sp: float(np.mean(sp[1][lo:hi])) if len(sp[1][lo:hi]) else -120)
        return best[0] + ": "

    print(f"Transcribing {stamp(total)} of audio...")
    _, segs = transcribe(raw, lang, words=True)
    words = word_list(segs)
    json.dump(words, open(os.path.join(a.work, "words.json"), "w"), ensure_ascii=False)

    pcm, rate = load_pcm(raw, RATE)
    db = frame_db(pcm, rate)
    floor = silence_floor(db)

    # Lines: break on sentence punctuation or a word gap.
    lines, cur = [], []
    for k, w in enumerate(words):
        cur.append(w)
        nxt = words[k + 1] if k + 1 < len(words) else None
        if nxt is None or w["w"].endswith(ENDS) or nxt["s"] - w["e"] >= LINE_GAP:
            lines.append(cur)
            cur = []

    out, boundary = [], 1
    if a.tracks:
        out.append("=== tracks: " + ", ".join(n for n, _ in speakers) + " ===")
    else:
        out.append(f"=== file 1: {starts[0][1]} (00:00.0) ===")
    prev_end = 0.0
    for ln in lines:
        s, e = ln[0]["s"], ln[-1]["e"]
        while boundary < len(starts) and starts[boundary][0] <= s + 0.3:  # word times drift a little
            out.append(f"=== file {boundary + 1}: {starts[boundary][1]} ({stamp(starts[boundary][0])}) ===")
            boundary += 1
        gap = s - prev_end
        if gap >= MARK_GAP:
            if loud_share(db, floor, prev_end, s) <= 0.4:
                out.append(f"   .. pause {gap:.1f}s")
            elif gap >= LOUD_GAP:
                out.append(f"   !! untranscribed audio {gap:.1f}s ({stamp(prev_end)}-{stamp(s)})")
        out.append(f"[{stamp(s)}-{stamp(e)}] {speaker(s, e)}" + " ".join(w["w"] for w in ln))
        prev_end = e
    if total - prev_end >= MARK_GAP:
        kind = "untranscribed audio" if loud_share(db, floor, prev_end, total) > 0.4 else "pause"
        out.append(f"   .. {kind} {total - prev_end:.1f}s (to the end)")
    open(os.path.join(a.work, "transcript.txt"), "w").write("\n".join(out) + "\n")

    # Retake hints: a line whose first three words match a line that began shortly before.
    hints = []
    for i, ln in enumerate(lines):
        head = norm_words(" ".join(w["w"] for w in ln))[:3]
        if len(head) < 3:
            continue
        for j in range(i - 1, -1, -1):
            if ln[0]["s"] - lines[j][0]["s"] > RETAKE_WINDOW:
                break
            if norm_words(" ".join(w["w"] for w in lines[j]))[:3] == head:
                hints.append(f"{stamp(lines[j][0]['s'])} restarted at {stamp(ln[0]['s'])}: "
                             f"\"{' '.join(w['w'] for w in lines[j])[:70]}\"")
                break
    open(os.path.join(a.work, "hints.txt"), "w").write("\n".join(hints) + ("\n" if hints else ""))

    cuts = os.path.join(a.work, "cuts.txt")
    if not os.path.exists(cuts):
        open(cuts, "w").write("# START|END|note   e.g. 03:12.4|03:19.8|retake of the intro\n")

    pauses = quiet_runs(db, floor, 1.2)
    print(f"Done: {raw} ({stamp(total)}), {len(lines)} lines, {len(words)} words")
    print(f"   pauses over 1.2 s: {len(pauses)} ({sum(b - a for a, b in pauses):.0f} s in all)")
    print(f"   retake hints: {len(hints)}, untranscribed stretches: "
          f"{sum(1 for l in out if 'untranscribed' in l)}")
    print(f"   read {a.work}/transcript.txt and hints.txt, then fill {cuts}")


# ------------------------------------------------------------------ render

def render(a):
    raw = os.path.join(a.work, "raw.wav")
    if not os.path.isfile(raw):
        sys.exit(f"{raw} not found: run prep first")
    if a.keep_pause >= a.max_pause:
        sys.exit("--keep-pause must be shorter than --max-pause")
    total = duration(raw)
    words = json.load(open(os.path.join(a.work, "words.json")))
    pcm, rate = load_pcm(raw, RATE)
    db = frame_db(pcm, rate)
    floor = silence_floor(db)

    def quietest(t, edge):
        """Move a cut edge to the quietest point of the word gap it falls in, never into a word.

        For a cut start the gap is the one before the first removed word, for a cut end the one after
        the last removed word. Within the gap, the quietest frame near t wins.
        """
        if edge == "start":
            k = next((i for i, w in enumerate(words) if w["s"] >= t - 0.15), len(words))
            lo_t = words[k - 1]["e"] if k > 0 else 0.0
            hi_t = words[k]["s"] if k < len(words) else total
        else:
            k = max((i for i, w in enumerate(words) if w["e"] <= t + 0.15), default=-1)
            lo_t = words[k]["e"] if k >= 0 else 0.0
            hi_t = words[k + 1]["s"] if k + 1 < len(words) else total
        lo_t, hi_t = max(lo_t, t - SNAP), min(hi_t, t + SNAP)
        if hi_t - lo_t < FRAME:
            return t
        lo, hi = int(lo_t / FRAME), min(len(db), int(hi_t / FRAME) + 1)
        # 3 dB buckets so that, among equally quiet frames, the one closest to t wins
        i = min(range(lo, hi), key=lambda k: (round(db[k] / 3), abs(k * FRAME - t)))
        return round(min(max(i * FRAME + FRAME / 2, lo_t), hi_t), 3)

    removed = []  # (start, end, kind, note)
    cuts_file = os.path.join(a.work, "cuts.txt")
    for n, line in enumerate(open(cuts_file) if os.path.exists(cuts_file) else [], 1):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        parts = [p.strip() for p in line.split("|")]
        if len(parts) < 2:
            sys.exit(f"cuts.txt line {n}: expected START|END|note")
        s, e = secs(parts[0]), secs(parts[1])
        if not 0 <= s < e <= total + 0.5:
            sys.exit(f"cuts.txt line {n}: bad range {parts[0]}-{parts[1]}")
        # a cut from the very start (noise before the first word) stays at 0
        s = 0.0 if s <= 0.05 else quietest(s, "start")
        e = min(total, quietest(e, "end"))
        if e > s:
            removed.append((s, e, "cut", parts[2] if len(parts) > 2 else ""))

    # Long pauses: keep half of --keep-pause on each side, drop the middle.
    half = a.keep_pause / 2
    for ps, pe in quiet_runs(db, floor, a.max_pause):
        if ps == 0.0 or pe >= total - FRAME:
            continue  # leading / trailing silence is left for the mix
        removed.append((ps + half, pe - half, "pause", ""))

    # Merge overlaps (a pause inside a cut disappears into the cut).
    removed.sort()
    merged = []
    for r in removed:
        if merged and r[0] <= merged[-1][1] + 0.05:
            last = merged[-1]
            kind = "cut" if "cut" in (last[2], r[2]) else "pause"
            note = "; ".join(x for x in (last[3], r[3]) if x)
            merged[-1] = (last[0], max(last[1], r[1]), kind, note)
        else:
            merged.append(r)

    # Whisper's word times run a little early or late, so go by each word's midpoint.
    def mid(w):
        return (w["s"] + w["e"]) / 2

    def text(s, e):
        return " ".join(w["w"] for w in words if s <= mid(w) <= e)

    def before(t, n=6):
        return " ".join([w["w"] for w in words if mid(w) < t][-n:])

    def after(t, n=6):
        return " ".join([w["w"] for w in words if mid(w) > t][:n])

    # Report. "at" is where the join lands in the edited file, to listen to it.
    shift, n_pause, t_pause = 0.0, 0, 0.0
    for s, e, kind, note in merged:
        at = s - shift
        if kind == "cut":
            gone = text(s, e)
            print(f"CUT   {stamp(s)}-{stamp(e)} ({e - s:.1f}s)  -> joins at {stamp(at)} in the edit"
                  + (f"  [{note}]" if note else ""))
            print(f"      removed: {gone[:160] or '(no words)'}")
            print(f"      joins:   ...{before(s)} | {after(e)}...")
        else:
            n_pause += 1
            t_pause += e - s
        shift += e - s
    print(f"Pauses over {a.max_pause}s shortened to {a.keep_pause}s: {n_pause} ({t_pause:.1f}s removed)")
    print(f"Length: {stamp(total)} -> {stamp(total - shift)} ({shift:.1f}s removed)")
    if a.dry_run:
        return

    # Keep the pieces between removals; fade each edge, then concatenate.
    keep, t = [], 0.0
    for s, e, _, _ in merged:
        if s - t > 0.02:
            keep.append((t, s))
        t = e
    if total - t > 0.02:
        keep.append((t, total))
    # When the start was cut, put LEAD_IN s of silence back so the mix's fade-in can't eat the first word.
    lead = f",adelay={int(LEAD_IN * 1000)}:all=1" if merged and merged[0][0] == 0.0 else ""
    chains = [f"[0:a]atrim={s:.3f}:{e:.3f},asetpts=PTS-STARTPTS,"
              f"afade=t=in:d={FADE},afade=t=out:st={max(0.0, e - s - FADE):.3f}:d={FADE}"
              f"{lead if i == 0 else ''}[k{i}]"
              for i, (s, e) in enumerate(keep)]
    graph = ";".join(chains) + ";" + "".join(f"[k{i}]" for i in range(len(keep))) \
        + f"concat=n={len(keep)}:v=0:a=1[out]"
    script = os.path.join(a.work, "render.filter")
    open(script, "w").write(graph)   # long edits overflow the command line
    try:
        ff("-i", raw, "-/filter_complex", script, "-map", "[out]", a.out)          # ffmpeg 7.1+
    except subprocess.CalledProcessError:
        ff("-i", raw, "-filter_complex_script", script, "-map", "[out]", a.out)   # older ffmpeg
    print(f"Done: {a.out} ({stamp(duration(a.out))})")


p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
sub = p.add_subparsers(dest="cmd", required=True)
pp = sub.add_parser("prep")
pp.add_argument("work")
pp.add_argument("recordings", nargs="+")
pp.add_argument("--no-level", action="store_true")
pp.add_argument("--tracks", action="store_true")
pp.add_argument("--language")
pr = sub.add_parser("render")
pr.add_argument("work")
pr.add_argument("out")
pr.add_argument("--max-pause", type=float, default=1.2)
pr.add_argument("--keep-pause", type=float, default=0.6)
pr.add_argument("--dry-run", action="store_true")
args = p.parse_args()
prep(args) if args.cmd == "prep" else render(args)
