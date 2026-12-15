# How this workspace works

Two parts. First the folders, then how a reel is actually made out of code.

## 1. The folders

You never run anything yourself. You talk to Claude in the Claude desktop app (the Code tab, with this folder picked); Claude runs what is in here.

```
Content Studio/                 <- pick THIS folder in the Claude desktop app; Claude works from here
|
|- CLAUDE.md                    Claude reads this at the start of every session: the house rules
|- GUIDE.md                     this file
|
|- profile/                     WHO YOU ARE (written during onboarding)
|   |- profile.json             name, Instagram, niche, audience, what the reels are for
|   |- PROFILE.md               the same, readable, plus what Claude saw in your reels
|   |- learned/                 one note per reel Claude watched (the evidence behind VOICE and EDITING)
|   `- onboarding.json          which onboarding steps are done, so it can resume
|
|- library/                     AN INDEX OF YOUR FOOTAGE (your files stay where they are)
|   |- catalog.json             every video and image: where it is, how long, what's in it
|   `- sheets/                  small contact sheets Claude looks at instead of opening big files
|
|- src/                         THE CODE THAT DRAWS THE REELS
|   |- Root.tsx                 the list of every video this workspace can render
|   |- style/                   YOUR LOOK AND YOUR MOTION GRAPHICS (see part 2): starts plain, built from your reels
|   |   |- look.ts              your colours, fonts, captions, card frame: every part reads it
|   |   `- Caption, Card, ...   your parts; Claude adds new ones with you
|   |- reel-kit/                your rules, and the machinery that times and mixes a reel
|   |   |- VOICE.md             how you talk       \
|   |   |- EDITING.md           how you cut         > the three files that make reels sound like you
|   |   |- GLOSSARY.md          your vocabulary    /
|   |   `- vo.ts, Composition, StudioMix   word timing and Content Studio's sound mix
|   |- starter/                 the plain starter reel, to see your look on
|   |- storyboard/              a reel drawn from a list of shots, with your parts
|   `- <reel-id>/               one folder per custom reel: its timing and its layout
|
|- public/                      THE FILES A REEL PLAYS (video, images, sound, fonts)
|   |- fonts/                   your font files, if your look uses any
|   |- starter/                 the starter reel's computer voice
|   `- <reel-id>/               each reel's own clips, stills and voiceover
|
|- <Reel Name>/                 ONE FOLDER PER REEL, at the top level (e.g. "Dam Standard Folds")
|   |- (your clips)             sorted into folders your way: Claude reads the names, notes and pictures
|   |- reel.json                what this reel is made from
|   |- script.txt               the approved script, one line per shot
|   |- storyboard.md            the picture planned for each line
|   |- vo/                      your recording (vo-raw.wav) and the finished voiceover (vo.mp3)
|   |- footage/                 the clips used, with credits.csv
|   |- check/                   contact sheets of the last render, for checking
|   |- sheets/                  small picture sheets of your clips, and what Claude read from your folders
|   `- <Reel Name> v1.mp4       every version you have seen, never deleted
|
|- tools/                       THE CODE CLAUDE RUNS FOR YOU (nothing in here for you to open or start)
|   |- tutor/autopilot.py       the pipeline runner: voiceover, timing, clips, render, check
|   |- tutor/tools/             the two voiceover tools (trim the pauses; the voice bonus)
|   |- youtube.py and friends   finding and cutting game or reference footage when a reel needs it
|   `- tutor/ (the rest)        for Unreal users only: lets Claude click through Unreal and record it
|
|- scripts/reel/                small tools: transcribe a voiceover, time it, render a reel
|- studio/                      Content Studio: the live preview where you watch a reel and pin notes on frames
|- out/                         where renders land before they are filed into the reel's folder
`- node_modules/, whisper.cpp/  installed tools. Never edit; safe to delete and reinstall
```

The split to remember: **`src/` is instructions, `public/` is ingredients, `<Reel Name>/` is the paperwork and
the finished versions.**

## 2. How Remotion makes the motion graphics

Remotion is a tool that makes video from code instead of from a timeline. There is no editing app with clips
on tracks. A reel is a small program that answers one question, sixty times per second of video: *"it is frame
number N, what is on screen?"* Remotion asks that for every frame, takes a picture of each answer in a hidden
browser, and stitches the pictures and the sound into an mp4.

That one idea explains everything else:

- **A composition** is one video: a size (1080x1920), a speed (60 frames a second), a length in frames, and
  the program that draws it. `src/Root.tsx` lists them. `npm run dev` opens Remotion Studio, where you can
  scrub any of them like a video player.
- **Animation is arithmetic on the frame number.** "Fade in over 12 frames starting at frame 300" is a line
  of code that turns the frame number into an opacity. Nothing is keyframed by hand, so nothing drifts.
- **A sequence** is "this piece is on screen from frame A to frame B". A reel is a stack of sequences: the
  background clip, a card over it, a title, a caption.

### Timing comes from your voice

Nobody types frame numbers here. The voiceover decides the timing:

1. `npm run transcribe` listens to `vo.mp3` (with Whisper, on this PC) and finds when each word is spoken.
2. `npm run measure` lines those words up with `script.txt` and writes `src/<reel>/vo.gen.ts`: every word of
   the script with its start and end frame.
3. The reel's `beats.ts` then says things like `cue(VO, "crease")`: *the frame where you say "crease"*.
   A card appears on a word, a highlight lands on a word, a cut happens on a word.

Re-record the voiceover, run the two commands again, and the whole reel re-times itself. If a word a beat
depends on is no longer in the script, the build stops and says which one.

### A custom reel is three small files

In `src/<reel-id>/`:

| File | What it holds |
|---|---|
| `beats.ts` | WHEN: every beat, as a word of the voiceover |
| `shots.ts` | WHERE: which part of each clip is shown and where it sits on the frame (pixels) |
| `Reel.tsx` | WHAT: the layers, bottom to top (background, cards, titles, pointers, captions) |

### Your style is yours, and it grows

`src/style/` is your motion graphics. It starts with a few plain parts and nothing of anyone else's style:

| Part | What it does |
|---|---|
| `look.ts` | Your colours, fonts, caption size and position, card frame, how much footage zooms. Every part reads it, so one change restyles every reel. |
| `Caption` | The spoken words on screen, one at a time or as a short phrase |
| `Card` | A picture or clip in your frame, arriving your way, with a label |
| `Media` | A picture or clip filling its box, with your slow push-in |
| `TextCard`, `EndCard` | A line on its own; the call to action at the end |

It becomes yours three ways: onboarding fills in `look.ts` from your own reels; `/content-studio:style` is a
design session where Claude shows you options as still frames and builds new parts with you (a lower third, a
progress bar, arrows, a before/after); and your notes on a reel change it when you say "always". `vo.ts` in
`src/reel-kit/` has `cue()`, the word-to-frame lookup. Keep text between x 80-1000 and y 260-1400: Instagram
covers the rest.

### Two ways to make a reel

- **Custom reel** (what Claude does with you in a session): Claude writes the three files above for this one
  reel from your parts in `src/style/`, pinned to your voiceover and your footage. Most control.
- **Storyboard reel**: Claude fills the ready-made `Storyboard` layout from a list of shots instead of writing
  a layout for this one reel. Faster, less control; it uses the same parts, so it still looks like you.

### The pipeline runner

`python tools/tutor/autopilot.py "<Reel Name>"` runs a custom reel's stages in order and skips whatever is
already up to date:

`script -> vo -> timing -> footage -> render -> check`

It stops and waits at the two points that need you: approving the script (before any voiceover is made), and,
for Unreal tutorials only, keeping your hands off the mouse while Claude records. `--status` shows where a reel is.
`--deliver` files the finished render into the reel's folder as the next version.

### Bonus: an AI clone of your voice

You never need it: your own recording is how every reel is made. `/content-studio:bonus-voice` switches on an AI
clone of your own voice for voiceovers, and sound effects made from a description, with your own account at a
voice service. It costs that account's credits, and you can switch it off the same way.

## 3. Licences

This folder is a Remotion project, and Remotion has its own licence: it is free for an individual, a
non-profit, or a company of up to 3 people. A bigger company needs a Remotion Company Licence for each person
who makes videos with it. The terms are at https://www.remotion.dev/license and are between you and Remotion.

Footage Claude finds for you belongs to its owners. Every clip a reel uses keeps its credit in
`footage/credits.csv`, and clips whose rights you should check are marked; using them is your call.
