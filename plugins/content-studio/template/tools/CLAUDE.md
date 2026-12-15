# tools/: the reel pipeline

**This folder is a toolbox, not an app.** The creator works only in the Claude Code chat and never opens a
window, a terminal or a script: Claude runs this code for them.

What each part does:

- `tutor/autopilot.py "<Reel folder>"`: runs a reel's stages in order (script, voiceover, timing, footage,
  render, check) and only re-runs a stage whose inputs changed. `--status` shows where a reel is. It waits for
  `--approve` before spending voiceover credits, and `--deliver` files the render as `<Reel> vN.mp4` (versions
  are never overwritten).
- `storyboard.py`: script beats + footage -> a plan (`public/<reel>/storyboard.json`) -> a render through the
  `Storyboard` composition (`src/storyboard/Storyboard.tsx`), which draws everything with the creator's own
  parts in `src/style/`.
- `autopilot.py`: a first version from an idea: research, a script checked against `src/reel-kit/VOICE.md`,
  footage picked per beat, a look check, a render.
- `revise.py`: notes on a finished reel -> only the flagged beats change -> a new version. General preferences
  in the notes are added to `src/reel-kit/EDITING.md`.
- `look.py`: Claude looks at frames of a shot to check it shows what the line says. Pictures go to Claude as
  image blocks, never through the Read tool (that costs about a hundred times more).
- `youtube.py`, `engine.py`, `sources.py`, `artstation.py`, `talkscan.py`: finding and cutting outside footage
  (YouTube, image search, ArtStation, a studio's talk). Every clip is credited in `<Reel>/footage/credits.csv`.
- `ideas.py`: reel ideas, using the creator's own posted topics and track record once onboarding has written
  `profile/posted.txt` and `profile/performance.md`.
- `glossary.py`: looks up the creator's own terms in `src/reel-kit/GLOSSARY.md`.
- `creator.py`: points every prompt at this creator (`profile/profile.json`).
- `tutor/` (driver, recorder, ue_*): for tutorial reels where Claude clicks through an app itself (Unreal
  Engine today). Optional.

Keys go in `tools/.env` (names in `.env.example`), typed by the creator, never printed.
