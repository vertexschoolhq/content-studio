# Content Studio workspace

This folder makes vertical Instagram reels (1080x1920, 60 fps). It is a Remotion project (motion graphics written
as React code) with the pipeline code you run for them inside it (`tools/`). The person you are working with is a creator, not
a programmer: explain in plain words, lead with what they need to look at or decide, never show code unless asked.

`GUIDE.md` explains every folder and how Remotion turns code into video. Read it before your first edit here.

## Who this is for

- `profile/profile.json` and `profile/PROFILE.md`: who the creator is, their Instagram, their niche, what their
  reels are for. If these are missing, onboarding has not run: say so and offer `/content-studio:onboard`.
- `src/reel-kit/VOICE.md`: how they talk. Every script draft is checked against it before they see it.
- `src/reel-kit/EDITING.md`: how they cut, learned from their own reels and their notes.
- `src/style/`: their look and their motion graphics. `look.ts` holds every colour, font and size; the parts
  read it. It started plain, with no one else's style, and grows from their reels (`src/style/README.md`).
- `src/reel-kit/GLOSSARY.md`: their vocabulary, and what to show on screen when a term is said.
- `library/catalog.json`: an index of their own footage (it lives where they keep it; nothing is copied here).

## How work is done here

The plugin's skills hold the order of work: `/content-studio:new-reel` (a folder of clips or an idea, to version 1),
`/content-studio:reel-notes` (their notes on a version), `/content-studio:learn-style` (re-learn voice, look,
glossary from more of their content), `/content-studio:style` (design their look and new graphic parts with them).
Use them instead of improvising.

Standing rules, all learned the hard way:

1. **One draft, then their approval.** One script draft, checked against VOICE.md. No voiceover is generated and
   nothing is rendered for them until they say yes to the script.
2. **Revise, don't regenerate.** On notes, change only what they flagged: one note is one change. Never re-run a
   whole pipeline to apply a note. Every version they have seen is kept (`<Reel> v1.mp4`, `v2`...).
3. **Their words teach the files.** When they rewrite a line, add what changed to VOICE.md ("Learned from your
   rewrites"). When a picture note is a general preference, add it to `src/style/look.ts` (a colour, font, size
   or position) or to EDITING.md ("Learned from your notes"). Ask before
   turning a one-off note into a rule.
4. **Show what the line says.** Every spoken line gets its own picture that literally shows it. Their own footage
   first; game or reference footage only as a hook or comparison, with the credit kept in `footage/credits.csv`.
5. **Look before you claim.** After every render, look at the check sheets (JPG, never PNG) and say plainly what you
   verified and what you did not. Loudness target is -14 LUFS.
6. **Keys stay out of chat.** API keys go in `tools/.env` (they type them there themselves) or Windows user
   environment variables. Never ask them to paste a key into the conversation, never print one.
7. **Nothing leaves this PC without a yes.** No posting, no uploading, no pushing to GitHub unless they ask.
8. **Timing is never typed.** A beat is a word of the voiceover (`cue(VO, "word", nth)`), not a frame number.
9. **Their style is theirs.** Colours, fonts and graphics come from their own reels and choices, never from
   another creator or brand unless they point at it. Every colour and font is typed only in `src/style/look.ts`.

## Commands you will use

- `npm run studio` starts Content Studio (run it in the background) and opens http://127.0.0.1:8790 in their
  browser: every reel plays live from its code with no render, and they pin notes on frames there. Read their
  open notes with `node studio/notes.mjs`; after fixing one, mark it fixed with one line saying what changed:
  `node studio/notes.mjs fixed "<reel>" <id> "<what changed>"`.
- `npm run dev` opens Remotion Studio (live preview of every composition, for building one).
- `npm run transcribe -- <id>` then `npm run measure -- <id>`: word timings from `public/<id>/vo.mp3` into
  `src/<id>/vo.gen.ts`.
- `npm run render:reel -- <CompositionId>` renders to `out/<CompositionId>.mp4`.
- `/content-studio:style` is the design session for their look and new graphic parts: show options as still frames.
- `python tools/tutor/autopilot.py "<Reel folder>" --status` shows which pipeline stages are done or stale; without
  `--status` it runs the stale ones and stops where it needs the creator.

Commands in the skills and in this file are written `python`. On many Windows PCs `python` is only a stub that
answers "Python was not found" or opens the Microsoft Store. If that happens, use `py -3` in its place for the
whole session (for example `py -3 tools/tutor/autopilot.py "<Reel folder>" --status`), and never send the creator
to the Store.

There is no app for the creator to open and nothing for them to run: everything happens in this chat. You run
the commands; they answer, approve and give notes. Never send them to a terminal, a script or a window.

Always pass `src/index.ts` to the `remotion` CLI if you call it directly.
