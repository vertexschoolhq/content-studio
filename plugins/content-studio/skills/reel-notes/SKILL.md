---
name: reel-notes
description: Apply the creator's notes to an existing reel in a Content Studio workspace and deliver the next version - each note becomes exactly one change, nothing else moves, and general preferences are learned into VOICE.md or EDITING.md. Use when they give feedback on a version ("the card at 0:12 is too early", "change line 4", "v2 notes", "make the captions smaller", "swap that clip").
argument-hint: "[reel name] [notes]"
---

# Notes on a reel -> the next version

The rule that matters most: **revise, don't regenerate.** One note is one change. Everything they did not
mention stays exactly as it was, because they already approved it by not mentioning it. Never re-run the whole
pipeline, never rewrite other lines, never "improve" a shot nobody flagged.

Read first: `CLAUDE.md`, the reel's `script.txt` and `storyboard.md`, its `src/<id>/beats.ts` and `shots.ts`,
and `src/reel-kit/EDITING.md`.

## 1. Turn the notes into a list -> confirm it

Restate their notes as a numbered list, each one mapped to a script line or a time and to the one thing that
will change:

| # | Their note | Line / time | What changes | What it needs |
|---|---|---|---|---|
| 1 | "card comes in too early" | line 4, 0:12 | card lands on "crease" instead of "the" | edit |
| 2 | "say 'block out' not 'rough in'" | line 2 | two words of the script | new voiceover for that line |

If a note is unclear, or two notes conflict, ask about that note only. Show the list and wait for a yes when
any note needs a new recording (or, with the voice bonus on, a new AI voice take); pure edit notes can go straight ahead.

## 2. What each kind of note costs

| The note is about | Do this | Never do this |
|---|---|---|
| Timing, position, size, a crop, a colour, which clip | Send one `edit-fixer` per note with the exact change | Touch the script or the voiceover |
| The picture on a line | Find a new clip (`library-scout`), update `reel.json` and `storyboard.md` for that line, `--only footage render check` | Re-pick other lines' clips |
| The words | Change that line in `script.txt`. They re-record that line (or the whole take), saved as `vo/vo-raw.wav`; then `--from vo` | Make a new AI voice take (the voice bonus) without a yes: it spends their credits |
| The look in general ("captions smaller", "less text") | Ask: this reel only, or always? Always goes in `src/style/look.ts` if it is a colour, font, size or position, otherwise in EDITING.md "Learned from your notes"; show a still before and after | Change their look for every reel without asking |

After a script change, add to VOICE.md "Learned from your rewrites": what you wrote, what they changed it to,
and the rule in one sentence. After a picture note that is a general preference, add one line to EDITING.md
"Learned from your notes" with today's date and the reel's name. Ask before adding a rule from a single note.

## 3. Render, check, deliver

```
python tools/tutor/autopilot.py "<Reel Name>" --only render check
```

Look at the check sheets for **every line you touched** and its neighbours (a moved beat can collide with
the next one). Send `frame-checker` for the rest. Then:

```
python tools/tutor/autopilot.py "<Reel Name>" --deliver
```

The new file is `<Reel Name> vN.mp4`; earlier versions are never deleted. Report as a short list: each note,
what changed, and whether you verified it by eye. Say what you did not verify.
