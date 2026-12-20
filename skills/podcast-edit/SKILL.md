---
name: podcast-edit
description: Clean up raw podcast recordings before the mix - joins several raw files into one, finds retakes, false starts, "let me say that again" moments and long pauses from a word-timed transcript, proposes every cut for the user to approve, then renders one clean recording with click-free joins. Use when the user has raw takes to merge, wants mistakes, restarts or dead air removed, or asks to edit or tighten a recording before /podcast-episode. Usage /podcast-edit <recording> [<recording> ...] [out.wav].
argument-hint: <recording> [<recording> ...] [out.wav]
---

# Raw edit

Arguments: `$ARGUMENTS` → one or more raw recordings, optionally ending with an output name (default `<first-recording>-edited.wav`).
If none are given, list audio files in the folder (`ls *.wav *.mp3 *.m4a *.aiff`) and ask which ones to use.

Work in the episode folder. Talk to the user in their language.

## 0. Scripts and config

Scripts: `PS="$(cd -P "<this skill's base directory>/../.." && pwd)/scripts"`; print it once and use the absolute path. Python: `${PODCAST_STUDIO_VENV:-~/.cache/podcast-studio-venv}/bin/python -I`; if it does not exist run `bash <scripts>/setup.sh`.

Read `podcast.json` if there is one (walk up from the episode folder) for the show's `language`. This skill works without it.

## 1. Takes or tracks?

First decide what the files are:
- **Takes**: recordings made one after another (part 1, part 2, a re-recorded intro). They are joined end to end.
- **Tracks**: one session recorded per speaker, as remote recording tools (Riverside, Zencastr, SquadCast...) export it. Telltales: the same start time in the file names, a guest name or email in one name, and durations within a second of each other (`ffprobe -v error -show_entries format=duration -of csv=p=0 <file>`). They must be mixed on top of each other with `--tracks`; joining them end to end doubles the episode.

When unsure, ask. For tracks, copy them to short speaker names first (`raw/host.mp3`, `raw/jane.mp3`) so the transcript labels read well, and never touch the originals.

## 2. Order

Takes are joined in the order given. If the user did not give an order, propose one (by name, then by modification time: `ls -ltr`) and confirm it before going on. Never overwrite an existing output without asking.

## 3. Prep

Run in the background (`run_in_background: true`); it transcribes the whole joined recording:

```bash
<python> -I <scripts>/edit.py prep edit <rec1> <rec2> ...            # takes
<python> -I <scripts>/edit.py prep edit --tracks <host> <guest> ...   # tracks
```

Pass `--language <code>` when there is no `podcast.json`; auto-detect can pick the wrong language on a long intro.

It writes into `edit/`: `raw.wav` (the joined recording), `words.json`, `transcript.txt`, `hints.txt` and an empty `cuts.txt`. Each file gets one fixed gain to -16 LUFS before joining so takes or mics recorded at different gains match; pass `--no-level` to keep levels as they are.

## 4. Find what to cut

Read all of `transcript.txt` and `hints.txt`. Lines look like `[03:12.4-03:15.9] text`; markers between lines:
- `.. pause 2.4s`: silence. Long pauses are shortened automatically at render; don't list them as cuts.
- `!! untranscribed audio 3.1s (...)`: sound where Whisper wrote nothing. Whisper tends to skip repeated words, false starts and fillers, so this is often a botched take. Look at the lines around it; if the next line repeats the previous one, cut the stretch.
- With `--tracks`, each line starts with the speaker whose track is loudest (`jane: ...`). Lines where both talk get one label; don't rely on it for short interjections.
- `=== file 2: name.wav (12:30.0) ===`: where a recording starts. Check that the end of one file and the start of the next don't repeat the same sentence.

Look for:
- **Retakes**: a sentence that starts again. Keep the last, complete take; cut from the start of the first take to the start of the last one. `hints.txt` lists lines that open with the same three words as a line shortly before; check each, they are hints, not decisions.
- **Spoken retake cues**: "let me say that again", "sorry, again", "cut that", "from the top", and in Turkish "bir daha alayım", "baştan alıyorum", "pardon", "kes bunu", "tekrar". Cut the cue together with the failed take before it.
- **Countdowns and notes to self**: a countdown before a fresh take ("3, 2, 1", "üç, iki, bir") and the speaker talking to themself about where to restart ("from the second paragraph", "okay, again from here", "baştan hatta şey yapayım", "ikinci paragraftan alayım"). They mark the start of the take that follows: cut from the start of the failed take through the countdown, up to the first word of the new take.
- **False starts**: a sentence abandoned after a few words and restarted differently.
- **Off-mic or off-topic bits** the speaker clearly did not mean to keep ("is it recording?", talk with someone in the room).

With two or more speakers, also look for: a pre-show or post-show chat ("are we recording?", "I'll stop it now") at the very start or end, and technical breaks ("you froze", "can you hear me?") with the repeat that follows. Never cut one speaker's reply without the question it answers, or the other way round.

**Read from a script?** Intros, ad reads and solo segments are often read from a text. If the user gave one, or the folder has one (`ls *.md *.txt`: names with `intro`, `script`, `metin`, `ad`, `reklam`), read it and line it up with the transcript. Where a sentence was read twice, keep the take that matches the script; a take that drops or swaps words is the failed one even if it comes last. Spoken words that are not in the script (cues, countdowns, notes to self) are cut candidates. Don't cut a take only because it differs slightly from the script: speakers rephrase on purpose. List it as a question.

Do not cut content just because it is long, a tangent, or a joke, and do not tidy single fillers ("um", "yani"); that changes the speaker's voice. Only remove what was meant to be redone. When unsure, list it as a question, not a cut.

Write each cut into `edit/cuts.txt` as `START|END|note`, using the line times from the transcript: START at the start of the first removed line, END at the start of the line that follows (the kept take). Edges move to the quietest point of the gap at render, so line times are enough. For a cut inside a line, read the word times from `words.json`.

## 5. Review with the user

```bash
<python> -I <scripts>/edit.py render edit <out.wav> --dry-run
```

It prints each cut with the removed words and the words on both sides of the join, plus how much the pause shortening saves. Show the user a short list: time, what is removed, why. Ask for approval; edit `cuts.txt` with their changes and run the dry run again until they agree.

Pause defaults: pauses over `--max-pause 1.2` s become `--keep-pause 0.6` s. For a conversational show the user may want 1.5 / 0.8; for a tight solo episode 0.9 / 0.5.

## 6. Render

```bash
<python> -I <scripts>/edit.py render edit <out.wav> [--max-pause 1.2] [--keep-pause 0.6]
```

Send the file to the user and list the join times (`joins at MM:SS.s in the edit`) so they can listen to each one. Say plainly that you cannot listen to audio: joins need a listen, and a cut that sounds wrong is fixed by editing `cuts.txt` and rendering again (`raw.wav` is never changed).

Optional check: transcribe the output (`<scripts>/transcribe.py <out.wav> edited.txt`) and read it for doubled or missing sentences at the joins.

When there is a script, this check is not optional: transcribe the output and compare it with the script sentence by sentence. Report sentences that are missing, read twice, or read with different words (e.g. script "kullandıracağımızı", audio "kullanacağını"), with their time in the edit. Whisper misspells names and brand words ("Alas" for "Alaz"); don't report those as reading mistakes. A sentence missing from every take can't be fixed by cutting: tell the user which lines to record again.

## Notes

- The output is a WAV for the next step; the mix in `/podcast-episode` normalizes loudness and encodes the MP3. Next: `/podcast-episode <out.wav>`.
- Delete `edit/` only when the user says the edit is final.
- zsh treats `$VAR[...]` and `$VAR:a` as modifiers; write `${VAR}` inside commands.
