"""Shared helpers: show config, fonts, colors, language-aware uppercase, transcription backends."""
import json
import os
import platform
import re
import subprocess
import sys

DEFAULT_COLORS = {
    "accent": "#FF40A0",     # keywords, cover outline, guest name
    "secondary": "#3CDCFF",  # labels, episode title
    "highlight": "#FFD60A",  # the word being spoken, website
    "dark": "#080414",       # card background
}

# Bold display fonts we look for when the show config does not name one.
FONT_CANDIDATES = {
    "black": [
        "/Library/Fonts/SF-Pro-Display-Black.otf",
        "/System/Library/Fonts/Supplemental/Arial Black.ttf",
        "/System/Library/Fonts/Supplemental/Impact.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/TTF/DejaVuSans-Bold.ttf",
        "C:/Windows/Fonts/ariblk.ttf",
        "C:/Windows/Fonts/arialbd.ttf",
    ],
    "heavy": [
        "/Library/Fonts/SF-Pro-Display-Heavy.otf",
        "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/TTF/DejaVuSans-Bold.ttf",
        "C:/Windows/Fonts/arialbd.ttf",
    ],
}

WHISPER_MLX = "mlx-community/whisper-large-v3-turbo"
WHISPER_FASTER = "large-v3-turbo"


# ------------------------------------------------------------------ show config

def find_show_config(start="."):
    """Walk up from `start` looking for podcast.json."""
    d = os.path.abspath(start)
    while True:
        p = os.path.join(d, "podcast.json")
        if os.path.isfile(p):
            return p
        parent = os.path.dirname(d)
        if parent == d:
            return None
        d = parent


def load_show(path=None):
    """Load podcast.json; relative asset paths resolve against its folder. Missing file -> defaults."""
    path = path or find_show_config()
    show = json.load(open(path)) if path else {}
    base = os.path.dirname(os.path.abspath(path)) if path else os.getcwd()
    show["_dir"] = base

    def resolve(p):
        return p if not p or os.path.isabs(p) else os.path.join(base, os.path.expanduser(p))

    brand = show.setdefault("brand", {})
    brand["colors"] = {**DEFAULT_COLORS, **brand.get("colors", {})}
    for k in ("logo", "font_black", "font_heavy"):
        brand[k] = resolve(brand.get(k))
    audio = show.setdefault("audio", {})
    for k in ("theme_music", "outro", "launch_music", "clip_music", "sweep"):
        audio[k] = resolve(audio.get(k))
    show.setdefault("language", "auto")
    return show


def rgb(hex_color):
    h = hex_color.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def colors(show):
    return {k: rgb(v) for k, v in show["brand"]["colors"].items()}


def font_path(show, kind="black"):
    explicit = show.get("brand", {}).get(f"font_{kind}")
    if explicit:
        if not os.path.isfile(explicit):
            sys.exit(f"Font not found: {explicit} (brand.font_{kind} in podcast.json)")
        return explicit
    for p in FONT_CANDIDATES[kind]:
        if os.path.isfile(p):
            return p
    sys.exit(f"No bold font found. Set brand.font_{kind} in podcast.json to a .ttf/.otf file.")


def upper(text, lang):
    """Uppercase that respects Turkish/Azerbaijani dotted and dotless i."""
    if lang in ("tr", "az"):
        text = text.replace("i", "İ").replace("ı", "I")
    return text.upper()


# ------------------------------------------------------------------ transcription

def backend():
    forced = os.environ.get("PODCAST_WHISPER_BACKEND")
    if forced:
        return forced
    if sys.platform == "darwin" and platform.machine() == "arm64":
        try:
            import mlx_whisper  # noqa: F401
            return "mlx"
        except ImportError:
            pass
    return "faster"


def transcribe(path, language=None, words=False, model=None):
    """Return (language, segments). Each segment: {"start", "end", "text", "words": [{"w","s","e"}]}."""
    lang = None if language in (None, "", "auto") else language
    # Not conditioning on the previous window keeps Whisper from locking into a repetition
    # loop ("eee, eee, ...") on long recordings and losing whole minutes of speech.
    if backend() == "mlx":
        import mlx_whisper
        r = mlx_whisper.transcribe(path, path_or_hf_repo=model or WHISPER_MLX, language=lang,
                                   word_timestamps=words, condition_on_previous_text=False)
        segs = [{"start": s["start"], "end": s["end"], "text": s["text"].strip(),
                 "words": [{"w": w["word"].strip(), "s": round(w["start"], 2), "e": round(w["end"], 2)}
                           for w in s.get("words", []) if w["word"].strip()]}
                for s in r["segments"]]
        return r.get("language", lang), clean_segments(segs)

    from faster_whisper import WhisperModel
    m = WhisperModel(model or WHISPER_FASTER, device="auto", compute_type="auto")
    it, info = m.transcribe(path, language=lang, word_timestamps=words, vad_filter=False,
                            condition_on_previous_text=False)
    segs = [{"start": s.start, "end": s.end, "text": s.text.strip(),
             "words": [{"w": w.word.strip(), "s": round(w.start, 2), "e": round(w.end, 2)}
                       for w in (s.words or []) if w.word.strip()]}
            for s in it]
    return info.language, clean_segments(segs)


# Lines Whisper invents over silence or music (it learned them from subtitle credits).
HALLUCINATIONS = re.compile(
    r"altyazı\s*m\.?\s*k\.?|abone olmayı unutmayın|subtitles? by|thanks? for watching|"
    r"please subscribe|thank you for watching|untertitel|sous-titres|amara\.org|"
    r"izlediğiniz için teşekkür|bizi izlediğiniz için",
    re.IGNORECASE)


def clean_segments(segs):
    """Drop empty segments, subtitle-credit hallucinations and runs of the same filler."""
    out = []
    for s in segs:
        t = s["text"].strip()
        bare = re.sub(r"[\W_]+", "", t.lower())
        if not bare or HALLUCINATIONS.search(t):
            continue
        prev = [re.sub(r"[\W_]+", "", p["text"].lower()) for p in out[-2:]]
        if len(t) < 12 and prev.count(bare) == 2:  # third identical short line in a row
            continue
        out.append(s)
    return out


def word_list(segments):
    return [w for s in segments for w in s["words"]]


def load_pcm(path, rate=16000):
    """Mono float samples of an audio file (for level checks)."""
    import numpy as np
    raw = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-i", path, "-ac", "1", "-ar", str(rate),
                          "-f", "s16le", "-"], capture_output=True, check=True).stdout
    return np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768, rate


def drop_quiet_words(words, pcm, rate, below=25.0):
    """Remove words spoken over near-silence: Whisper invents them at clip edges and over pauses.

    A word is dropped when its level is `below` dB under the median word level of the clip.
    """
    import numpy as np
    if len(words) < 4:
        return words

    def db(w):
        a = pcm[int(w["s"] * rate):max(int(w["e"] * rate), int(w["s"] * rate) + 1)]
        return 20 * np.log10(np.sqrt(np.mean(a ** 2)) + 1e-9) if len(a) else -120.0

    levels = [db(w) for w in words]
    floor = float(np.median(levels)) - below
    return [w for w, lv in zip(words, levels) if lv >= floor]


PUNCT = ".,?!…"


def apply_fixes(words, fixes):
    """Apply a {"wrong": "right"} map to [{"w","s","e"}] words.

    Keys may span several words ("gülümse onun da": "günün sonunda"); the replacement takes over their
    time span. An empty value deletes. Matching ignores case and trailing punctuation.
    """
    def norm(t):
        return t.lower().strip(PUNCT + "\"'")

    rules = sorted(((k.split(), v.split()) for k, v in fixes.items()), key=lambda r: -len(r[0]))
    out, i = [], 0
    while i < len(words):
        for old, new in rules:
            n = len(old)
            if n and [norm(w["w"]) for w in words[i:i + n]] == [norm(o) for o in old]:
                s, e = words[i]["s"], words[i + n - 1]["e"]
                last = words[i + n - 1]["w"]
                tail = last[len(last.rstrip(PUNCT)):]
                if new and tail and not old[-1].endswith(tuple(PUNCT)) and not new[-1].endswith(tuple(PUNCT)):
                    new = new[:-1] + [new[-1] + tail]   # keep the transcript's sentence punctuation
                step = (e - s) / max(len(new), 1)
                out += [{"w": t, "s": round(s + k * step, 2), "e": round(s + (k + 1) * step, 2)}
                        for k, t in enumerate(new)]
                i += n
                break
        else:
            out.append(words[i])
            i += 1
    return out


# ------------------------------------------------------------------ ffmpeg

def ff(*args):
    subprocess.run(["ffmpeg", "-nostdin", "-hide_banner", "-v", "error", "-y", *args], check=True)


def duration(path):
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", path],
                         capture_output=True, text=True, check=True).stdout
    return float(out)


def ensure_sweep(work_dir, show):
    """Return the show's whoosh effect, or synthesize a short one with ffmpeg."""
    custom = show.get("audio", {}).get("sweep")
    if custom:
        return custom
    out = os.path.join(work_dir, "sweep.wav")
    if not os.path.isfile(out):
        ff("-f", "lavfi", "-i", "anoisesrc=d=0.5:c=pink:a=0.6:r=44100", "-af",
           "highpass=f=600,lowpass=f=9000,afade=t=in:d=0.35:curve=exp,afade=t=out:st=0.35:d=0.15,"
           "aformat=channel_layouts=stereo", out)
    return out
