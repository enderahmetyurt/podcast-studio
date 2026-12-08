# Changelog

All notable changes to podcast-studio are listed here. Versions follow [Semantic Versioning](https://semver.org/).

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

[0.2.0]: https://github.com/enderahmetyurt/podcast-studio/compare/v0.1.0...v0.2.0
[0.1.0]: https://github.com/enderahmetyurt/podcast-studio/releases/tag/v0.1.0
