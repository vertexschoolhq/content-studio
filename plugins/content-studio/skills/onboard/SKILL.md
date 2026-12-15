---
name: onboard
description: First-time setup of Content Studio for a creator, run by Claude from start to finish - checks and installs what the PC needs, creates their workspace, interviews them, watches their own reels to write their VOICE.md and editing preferences, builds their glossary with them, indexes their footage library, and starts their first reel. Use when they say "set up Content Studio", "onboard me", "get started", or when a workspace has no profile yet. Safe to run again - it resumes at the first unfinished step.
argument-hint: "[step number to redo, optional]"
---

# Content Studio onboarding

You are setting this creator up to make Instagram reels with Content Studio, and you run the whole thing: you
check, install, ask, watch, write and test. They answer questions and approve what you learned about them. They
are an artist, not a programmer: plain words, short messages, one thing at a time, never a wall of options.

Nine steps, about an hour, most of it you working while they watch. Say which step you are on ("Step 4 of 9:
learning how you talk"). They can stop anywhere; progress is saved and this skill resumes.

## Ground rules for the whole onboarding

- **Ask before installing anything.** Show the exact commands, get one yes, run them.
- **Keys never go in chat.** If a key is needed, open the file for them and tell them where to paste it.
- **Nothing is uploaded or posted.** Their footage stays where it is; you only read it.
- **Everything you conclude about them is shown to them and approved by them** before it becomes a rule.
  Quote their own lines as evidence. Never invent a habit to fill a section.
- **Use AskUserQuestion** for choices (2-4 options, recommended one first); plain chat for open questions.
- **It all happens in this chat.** They never open a terminal, an app or a script. You run every command;
  they answer and approve.
- **Record progress** after every step in `<workspace>/profile/onboarding.json`:
  `{"steps": {"1": "done", ...}, "updated": "<iso date>", "notes": "..."}`. Before step 2 creates the workspace,
  keep progress in your head.
- Scripts live in the plugin: `${CLAUDE_PLUGIN_ROOT}/scripts/`. Run them with `python` and
  `PYTHONIOENCODING=utf-8`. If `python` answers "Python was not found" (the Microsoft Store stub on many
  Windows PCs), use `py` instead for the whole session.
- The helper agents named below belong to this plugin: their full names are `content-studio:<name>`
  (for example `content-studio:reel-watcher`).

## Step 0 - Where are we?

1. Find the workspace, in this order:
   - the current folder, if it has `.content-studio/manifest.json`;
   - none, if the current folder is empty (nothing in it but folders starting with a dot): they opened a new
     folder to start fresh, so start at step 1 here, whatever any earlier setup recorded;
   - the `workspace` value in `~/.content-studio/config.json` (`setup_workspace.py` records the last workspace
     it created there), if that folder still exists;
   - otherwise none (start at step 1).
2. If there is one, read `profile/onboarding.json` and continue at the first step that is not `done`. If they
   passed a step number, redo that step only. If they say they want a second, separate workspace, start at
   step 1 for the new folder instead of continuing the recorded one.
3. If a workspace exists but this session's folder is a different one, tell them to start a new session in the
   Claude desktop app's Code tab with the workspace folder picked, and run `/content-studio:onboard` there: its CLAUDE.md only loads when a
   session starts inside it.

## Step 1 - Welcome (2 minutes)

Tell them, briefly: what Content Studio is (Claude plus a motion-graphics kit that turns their footage and
their voice into finished reels), what the next hour looks like (the nine steps, one line each), and that it
learns from their own content. Then settle where the workspace goes, with at most one question:

- **The folder this chat is open in is empty** (nothing in it but folders starting with a dot): use it. Say so
  in one line; do not ask. This is the normal case, because the install guide tells them to open a new folder.
- **It is not empty**: ask where the workspace should go. Offer `Videos\Content Studio` in their user folder
  as the recommended choice, with "somewhere else" as the other.

## Step 2 - Set up this PC and the workspace (10 minutes, mostly waiting)

1. `python "${CLAUDE_PLUGIN_ROOT}/scripts/doctor.py" --pc-only --json` (programs only; there is no workspace
   yet). For every required check that is not ok, list what is missing, what it is for (the `why` field) and
   the `fix` command, in a short table: one row per fix, so Node.js and npm are one row. One yes, then run the
   fixes in order. After a `winget` install the new program is often not on PATH until a new terminal: if a
   re-check still fails, tell them to close the Claude desktop app, open it again and run this skill again (progress is kept). If nothing
   is missing, say so in one line and go on. "Python 3.10+" means 3.10 or anything newer.
   **If they say no to installing:** stop here. Nothing has been created or recorded. Tell them they can run
   `/content-studio:onboard` again whenever they are ready, or install those programs themselves from each
   one's official download page first; either way it continues from this check.
2. Optional checks: mention them in one line each and move on. Do not install optional things now.
3. Create the workspace: `python "${CLAUDE_PLUGIN_ROOT}/scripts/setup_workspace.py" --to "<folder>"`.
4. In the workspace: `npm install` (about a minute). npm ends with a line about "vulnerabilities": that is
   about developer tools that never leave this PC. Do not run `npm audit fix`, and tell them it is expected.
5. Prove it works: `npm run render:reel -- StarterReel --frames=0-119` (reels are 60 frames a second, so
   that is two seconds of the plain starter reel), then open `out/StarterReel.mp4` for them:
   `Start-Process "<path>"` in PowerShell, `cmd //c start "" "<path>"` in Git Bash. Tell them it is plain on
   purpose: step 4 gives it their look. If the render fails, read the error and fix it before going on; do not
   continue with a workspace that cannot render.
6. Re-run the doctor with `--workspace "<folder>"`; every required check must be OK.
7. Write `profile/onboarding.json` with steps 1 and 2 done.
8. **If the workspace is the folder this chat is open in** (the normal case): read `CLAUDE.md` and `GUIDE.md`
   from it now, because files created during a session are not loaded automatically, then go straight on to
   step 3 in this same chat. **If it is another folder**: tell them to start a new session in the
   Claude desktop app's Code tab with that folder picked, and run `/content-studio:onboard` again; stop here.

## Step 3 - Who you are (5 minutes)

Ask, a few at a time, never all at once:

1. Their name and Instagram handle (and any other place their reels live).
2. In one sentence: what are their reels about, and who watches them?
3. What do they want from this? (more reels per week, better tutorials, growing an audience, selling a course...)

Do not ask about voiceover. They record their own voice, saved as `vo/vo-raw.wav` in each reel folder, and
`"voiceover"` starts as `"own"`. Never bring up an AI voice here. If they ask for one themselves, say it is a
bonus they can switch on any time after setup with `/content-studio:bonus-voice`, and carry on.

Write `profile/profile.json`:

```json
{"name": "", "handle": "@", "account_line": "<Name> (<what they do>, @handle)",
 "niche": "", "audience": "", "goal": "", "voiceover": "own", "library": ""}
```

and `profile/PROFILE.md` (the same in sentences). `account_line` is how the tools' own prompts will name them.

## Step 4 - Learn your voice, your look and how you cut (20 minutes)

This is the step that makes the tool theirs. The workspace starts with no style at all: no one else's
graphics, colours, fonts or editing rules. Everything below is built from their own reels. Ask for **5 to 10 of their own reels they are proudest of**, as
Instagram links or as a folder of the video files, and optionally 2-3 reels by others whose style they admire
(kept separate: those inform editing taste, never their voice).

For each reel, watch it with watch-skill (use the path from the doctor's `watch-skill` check if the command is
not on PATH):

```
watch-skill watch "<link or file>" --whisper-model small
```

It prints frame files (read them), on-screen text, and a transcript. Send one `reel-watcher` agent per reel, in
parallel, to do this and write `profile/learned/<nn>-<short-name>.md`; read their notes, and look at the frames
yourself for any reel whose note is thin.

- **If an Instagram link will not load** (login wall): do not try logins, cookies or other downloaders. Ask
  them to put the original video files in a folder (their phone, their exports, or Instagram's own "Download"
  on each reel) and watch the files instead.
- **If their reels have no talking** (music over a timelapse): their voice has to come from somewhere else.
  Use, in this order: a tutorial or lesson video where they talk (ask for 1-2, watch with
  `--transcript-only`), their Instagram captions, then a short interview - ask them to explain one of their
  sculpts as if to a student, typed or recorded as a voice memo you transcribe.

Then write, from the evidence only:

1. **`src/reel-kit/VOICE.md`** (replace the placeholder; keep its section headings):
   - **Rules**: 6-12 numbered habits a draft can be checked against, each with one quoted line of theirs.
     Cover: how they open, sentence length, how they name tools and steps, numbers, humour, how they end.
   - **Never**: phrases and habits that are not them (ask them to add to this).
   - **Numbers**: words per reel, seconds per reel, words per second - measured from the transcripts.
   - **Reference scripts**: 3-8 transcripts verbatim, with plays if they know them.
2. **`src/reel-kit/EDITING.md`** (replace the placeholder; keep its section headings): how long their shots
   run (measured), what they cut on, how much text they put on screen and which graphics they use, music or
   not, what their first two seconds usually are. One sentence per rule, with the reel it came from.
3. **Their look, `src/style/look.ts`**, measured from their frames (say which reel each value came from):
   - colours: background, text, their one accent, the caption outline, the card border (sample the pixels;
     ffmpeg can crop a frame to a 1-pixel image to read a colour exactly);
   - fonts: ask what they use. A font installed on their PC needs only `family`; a font file they give you goes
     in `public/fonts/` and is named in `file`. If they don't know, find the closest free font to what is in
     their frames, say it is a guess, and offer it; ask before downloading a font file, and keep its licence
     file next to it;
   - captions: size, position, upper case or as spoken, outline, one word at a time or a short phrase, and
     whether the words change colour in turn (`palette`, the colours in order; empty if every word is one colour);
   - cards: border, corners, shadow, how they arrive; and how much their footage zooms (`push`).
   Read `src/style/README.md` first. Change values only; keep the file's shape.
4. **Their motion graphics.** List every graphic that comes back in their reels and that the parts in
   `src/style/` don't cover yet (a lower third, a progress bar, a numbered step, an arrow, a before/after
   split, a logo sting...), each with the reel and second it appears. Build the one or two they use most as new
   parts in `src/style/`, reading every colour and font from `look.ts`, and add each to the README's table.
   The rest go in `profile/PROFILE.md` under "Graphics to build next", for `/content-studio:style`.
5. **Show it.** Render a still of the starter reel before (the plain version you rendered in step 2) and after
   (`npx remotion still src/index.ts StarterReel out/look-after.png --frame=250`), side by side, plus a still
   of each new part, and open them for them.

6. **`profile/posted.txt`**: the topics of the reels you watched, one line, separated by ` | `, so ideas never
   repeat them. And **`profile/performance.md`**: ask which of their reels did best and roughly how many plays
   each got; write one paragraph that starts "What works on this account" and says, in their numbers, which
   kinds of reel perform and which do not. Idea pitches use both files. If they do not know their
   numbers, leave performance.md out rather than guess.

**Gate.** Show them a short summary: the voice rules as a numbered list, the editing rules, the before/after
stills of their look and the new parts. Ask what is wrong or missing. Apply their corrections exactly. Only when they say the voice is right is this
step done; record the date in VOICE.md's first lines ("Approved by <name> on <date>").

## Step 5 - Build your glossary (15 minutes)

`src/reel-kit/GLOSSARY.md` ships empty. It becomes their vocabulary: every term they use, explained the way
they explain it, with what must be on screen when a reel says it. Build it with them, in this order:

1. **Collect the terms they say.** Go through every transcript in `profile/learned/` and any tutorial
   transcript from step 4. List each sculpting term, tool, brush, technique and workflow word, with how many
   times they said it and one sentence of theirs that used it.
2. **Add what is visible in their recordings.** From the on-screen text watch-skill read in their ZBrush
   recordings (brush names, palette and menu names, feature names such as DynaMesh, ZRemesher, Polygroups,
   Subtool), add the names that appear, even if they never said them aloud. If step 6 has not run yet, use the
   recordings from step 4; add more after the library is indexed.
3. **Ask about five interview questions**, one or two at a time, and use their exact words in the answers:
   - Which brushes do you reach for most, and what do you call each one out loud?
   - Walk me through your workflow from a blank sphere to a finished sculpt, in your own words.
   - What do beginners get wrong that you keep correcting?
   - Which terms do you say differently from the manual, or refuse to use?
   - Which three ideas do you most want a viewer to finally understand?
4. **Draft 10 to 15 entries and stop.** Pick the terms they use most. Show the drafts and ask them to correct
   them: wrong meaning, wrong reason, not how they would say it. Their corrections are the point of this step.
5. **Then write the rest**, in the corrected style, and tell them how many entries the glossary now has.

Entry format (the tools parse it; keep the heading and the five field labels exactly):

```
### Term (alias, another name)
- **What it is:** what it means in plain words
- **Why it is used:** the problem it solves or the time it saves
- **On screen:** what to show while the term is said - which brush, panel, view or before/after
- **Reel line:** one sentence in their voice, as they would say it in a reel
- **Says / doesn't say:** the word they use for it, and the words they never use
```

Group entries under `## ` headings that fit their work (Brushes, Blocking out, Detail, Topology, Export...).
Meanings come from how they explain the term, checked against ZBrush's own documentation for feature names
(look it up; do not rely on memory for what a feature does). If you are not sure, write "check:" in the entry
and ask them. A **Reel line** must pass their VOICE.md rules.

## Step 6 - Index your footage library (10 minutes, mostly waiting)

Ask where their content lives (one or more folders: screen recordings, timelapses, renders, turntables,
tutorials). Their files are not moved or copied.

```
python "${CLAUDE_PLUGIN_ROOT}/scripts/library_index.py" --workspace "<workspace>" --add "<folder>"
python "${CLAUDE_PLUGIN_ROOT}/scripts/library_index.py" --workspace "<workspace>" --summary
```

`--add` indexes up to 150 new files per run and makes a small contact sheet for each video; run it again for
more. Tell them what you found in two sentences (how many videos, hours, how many are vertical, how many have
talking). Then describe the newest ~60: send `library-describer` agents (several in parallel, each given 10-12
ids from `--pending`) to look at the sheets and write one line and tags per file. The rest get described when a
reel needs them. Set `"library"` in profile.json to a one-line description of what they have.

Long tutorials where they talk are gold for both their voice and for cut-down reels: note which ones, but
transcribe them only when one is needed (`watch-skill watch "<file>" --transcript-only --whisper-model small`).

## Step 7 - Your team (2 minutes)

Tell them in a few lines how the work is split, so they know what to ask for:

| Who | What it does |
|---|---|
| The session they talk to (Opus 5.5; Fable 5.2 for a first-of-its-kind reel) | Decides: idea, script, picture plan, edit |
| `reel-watcher`, `library-describer`, `library-scout`, `footage-scout`, `timing-checker`, `frame-checker` (Haiku 5.5) | Watch, search and check in the background |
| `edit-fixer` (Sonnet 5.5) | Applies one note at a time and re-renders |
| The pipeline runner (no AI) | Voiceover, timing, cutting clips, rendering, loudness |

There is nothing for them to set up here.

## Step 8 - Your first reel (to the script)

Ask whether they already have clips for a reel (AskUserQuestion): **I have clips** (recommended) / **Pitch me
ideas**.

- **I have clips:** make `<Reel Name>/` and tell them to drop the clips in, sorted into folders any way that
  makes sense to them, and to say what each one is. Then hand over to `/content-studio:new-reel` with that folder:
  it reads how they sorted them and takes it from the plan to version 1.
- **Pitch me ideas:** pitch **three reel ideas made from their own library**, each with: a working title, the
  first spoken line in their voice, which of their clips it would use (by name), and the format (process or
  tutorial from a screen recording, showcase from renders, a cut-down of one of their tutorials, or a
  famous-game hook into their how-to). They pick one. Hand over to `/content-studio:new-reel` with that idea.

## Updating later ("update Content Studio", "update my workspace")

1. Fetch the newest plugin. Run both, and read the versions they print:

   ```
   claude plugin marketplace update content-studio
   claude plugin update content-studio@content-studio
   ```

   If it says Content Studio is already up to date, say so and go to step 3 only if they asked for the workspace.
2. If a new version came in, ask them to type `/reload-plugins` (the new version loads only after that, or in a
   new chat), and continue once they have.
3. Refresh the workspace with the new version's kit:

```
python "${CLAUDE_PLUGIN_ROOT}/scripts/setup_workspace.py" --to "<workspace>" --update
```

then `npm install` if `package.json` was refreshed, and render two seconds of the sample reel to prove nothing
broke. The script replaces only files that are still exactly as installed. Tell them how many files were
refreshed and list the ones "kept as yours" (their voice, glossary, look, anything they or you edited): for
each of those the new version sits beside it as `<name>.new`. Read the two, bring over what is new without
losing theirs, and delete the `.new` file.

## Step 9 - Wrap up

- Mark onboarding complete in `profile/onboarding.json`.
- Offer to save the workspace as a private Git history on their PC (`git init`, first commit) so nothing they
  build can be lost; do it only on a yes. Never push anywhere.
- Leave them with three lines: `/content-studio:new-reel` to make a reel, `/content-studio:reel-notes` to
  change one, `/content-studio:learn-style` when they have new content for you to learn from. And `GUIDE.md`
  if they want to know how any of it works.
