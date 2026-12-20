# Changelog

All notable changes to podcast-studio are listed here. Versions follow [Semantic Versioning](https://semver.org/).

## [0.5.0] - 2026-12-20

### `/podcast-edit` for scripted reads

- Countdowns ("3, 2, 1") and notes to self before a fresh take ("from the second paragraph") are now listed as retake cues, cut together with the failed take before them.
- When the recording was read from a script (an intro, an ad read), the skill uses the script to pick the right take, and after the render compares the edit with it sentence by sentence: missing, doubled or misread sentences are reported with their time, and lines missing from every take are flagged for re-recording.

## [0.4.0] - 2026-12-10

### Background music for clips

- `render_clip.py` can put music under a clip's speech: `audio.clip_music` in `podcast.json`, or `--music <file>` for one clip (`--music none` turns it off).
- The music is normalized, then played at `--music-level` (default 0.12, about 18 dB under the voice), fades in and out, and loops if the clip is longer than the track. The waveform still follows the voice only.
- Each clip starts at a different point of the track, stepped by its number, so a run of reels doesn't open on the same bars. `--music-offset <seconds>` fixes the start.

## [0.3.0] - 2026-12-09

### New: `/podcast-edit`

- Joins several raw recordings into one, in the order you give. Each file gets one fixed gain to -16 LUFS first, so takes recorded at different gains match without pumping up room noise (`--no-level` to skip).
- `--tracks` mixes per-speaker tracks from remote recording tools (Riverside, Zencastr...) on top of each other instead, and labels each transcript line with the speaker.
- Writes a word-timed transcript with markers for pauses, file boundaries and stretches of audio Whisper did not transcribe, which are often botched takes. `hints.txt` lists lines that restart a line shortly before them.
- Claude reads the transcript and proposes cuts for retakes, false starts and spoken cues like "let me say that again". `--dry-run` shows each cut with the removed words and the words on both sides of the join, and nothing is cut until you approve.
- Render snaps every cut edge to the quietest point of the word gap, never into a word, and fades each join so there are no clicks. Pauses over `--max-pause` (1.2 s) are shortened to `--keep-pause` (0.6 s). A cut from the very start (noise before the first word) leaves 0.3 s of silence so the mix's fade-in doesn't eat the first word. The joined `raw.wav` is never changed, so you can edit `cuts.txt` and render again.

## [0.2.0] - 2026-12-01

### Cleaner clip cuts

- `cut.py` now snaps clip edges to sentences. It transcribes a few seconds around each requested cut, then skips the tail of the previous sentence and lets the last sentence finish. When an edge has no nearby sentence break, it cuts at the nearest word and flags the clip with `CHECK`. Use `--exact` to keep the old behavior.
- Clips and launch montages no longer include words Whisper invents over silence.

### Better transcripts

- Long recordings no longer get stuck in Whisper repetition loops.
- Subtitle-credit phrases and repeated filler lines that Whisper hallucinates are removed, and more of these phrases are now caught.
- `fixes.json` keys can now span several words.

### Launch montage

- The montage now transcribes the speech-only track, so opening quotes are no longer lost under the full-volume intro music.
- The cover is larger on the 4:5 version and on the story intro and end cards.
- In `words.json`, a `|word` prefix starts a new text page.

### Clips and skills

- Clip titles are punchier one-liners, and the label shows the guest's full name.
- The label is capitalized in the render script, and the show name keeps its brand spelling, so Turkish text no longer gets a dotted İ.
- Chapters are computed from the transcript.

### Project

- Added a demo GIF, a logo, a plugin icon and a [project website](https://enderahmetyurt.github.io/podcast-studio/).
- Added a marketplace description for plugin directory submission.
- The README now has a section listing what stays on your machine and what gets downloaded.

## [0.1.0] - 2026-11-25

First release of **podcast-studio**, a set of podcast production skills for [Claude Code](https://claude.com/claude-code). Give it a recording and it handles the rest of the production work.

### Skills

- **`/podcast-setup`** sets up the environment for transcription, then asks about your show (name, language, host, links, brand colors, logo, fonts, theme music, outro, description format) and writes `podcast.json` plus an empty `guests.json`.
- **`/podcast-episode`** produces the transcript, an episode description that follows your own show-notes format, title ideas and chapters. It also builds the final mix: spoken intro over theme music, then the episode and outro, loudness-normalized.
- **`/podcast-clips`** finds the strongest 25–33 second moments. You pick which ones to keep, and it renders 9:16 clips with cover, title, waveform and word-by-word captions. It writes post copy for Instagram Reels, X, YouTube Shorts and TikTok that tags the guest. The `copy` mode writes copy only, for clips you already have.
- **`/podcast-launch`** makes a launch-day montage: 6–8 punchy quotes over music, a cover intro card, big animated text and a branded end card. It renders 4:5 and 9:16 versions and writes copy for every platform, including LinkedIn.

### Scripts

`transcribe.py`, `cut.py`, `levels.py`, `render_clip.py` and `launch.py` handle the media work, and each one can also run without Claude Code.

### Requirements

- Python 3.10+ and ffmpeg.
- Transcription runs locally: mlx-whisper on Apple Silicon, faster-whisper on other machines. It works in any language Whisper supports.

### Install

```
/plugin marketplace add enderahmetyurt/podcast-studio
/plugin install podcast-studio@podcast-studio
```

[0.4.0]: https://github.com/enderahmetyurt/podcast-studio/compare/v0.3.0...v0.4.0
[0.3.0]: https://github.com/enderahmetyurt/podcast-studio/compare/v0.2.0...v0.3.0
[0.2.0]: https://github.com/enderahmetyurt/podcast-studio/compare/v0.1.0...v0.2.0
[0.1.0]: https://github.com/enderahmetyurt/podcast-studio/releases/tag/v0.1.0
