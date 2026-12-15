---
name: learn-style
description: Teach Content Studio more about the creator from new content - watch more of their reels to refine VOICE.md and EDITING.md, re-sample their look (src/style/look.ts), add terms to their glossary, or index more of their footage library. Use when they say "learn from these reels", "update my voice", "add this to my glossary", "index this folder", "I posted new reels", or pass one of voice, look, glossary, library.
argument-hint: "[voice | look | glossary | library] [links or folder]"
---

# Learn more about this creator

Onboarding did each of these once. This skill does one of them again with new material. Pick the part from
what they asked for; if it is not clear, ask which. Everything you conclude is shown to them before it is
written as a rule, with their own lines as evidence, and nothing they already approved is rewritten.

watch-skill may not be on PATH: `python "${CLAUDE_PLUGIN_ROOT}/scripts/doctor.py" --json` gives its full path.

## voice - how they talk

1. Watch the new reels or tutorials they give you (`watch-skill watch "<link or file>" --whisper-model small`;
   one `reel-watcher` agent each, in parallel). Notes go in `profile/learned/`.
2. Compare with `src/reel-kit/VOICE.md`. Propose only **changes**: a new rule the new reels show (with a
   quoted line), a rule the new reels contradict, updated numbers. Do not restate the file.
3. On their yes, edit VOICE.md: add, amend, or move a rule to Never. Add the best new transcript to the
   reference scripts. Keep "Learned from your rewrites" untouched.

## look - how they cut and what it looks like

From the same watched reels: propose changes to `src/reel-kit/EDITING.md` (shot length, what they cut on,
on-screen text, first two seconds) and to `src/style/look.ts` (colours sampled from their frames, fonts,
caption size and position, cards, zoom), each with the reel it came from. Show a still of the starter reel
before and after (`npx remotion still src/index.ts StarterReel out/look-after.png --frame=250`) before keeping
it. New graphics their reels use go to `/content-studio:style`.

## glossary - their vocabulary

Add entries to `src/reel-kit/GLOSSARY.md` the same way onboarding built it:

1. Collect terms from the new transcripts and the names readable on screen in the new recordings.
2. Skip what is already there (`### ` headings and their aliases).
3. Ask them about any term whose meaning or wording you are not sure of. Check feature names against ZBrush's
   own documentation rather than memory.
4. Draft the new entries, let them correct, then write them.

Each entry: `### Term (aliases)`, then `- **What it is:**`, `- **Why it is used:**`,
`- **On screen:**`, `- **Reel line:**` (in their voice, passing VOICE.md), `- **Says / doesn't say:**`.
A correction to an existing entry replaces that entry's line; do not add a second entry for the same term.

## library - their footage

```
python "${CLAUDE_PLUGIN_ROOT}/scripts/library_index.py" --workspace . --add "<folder>"
python "${CLAUDE_PLUGIN_ROOT}/scripts/library_index.py" --workspace . --summary
```

Then describe what is new: `--pending 12` lists files with no description; send `library-describer` agents
(10-12 files each, several in parallel). Their files are never moved, copied or uploaded.
