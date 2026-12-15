---
name: style
description: A design session for the creator's own look and motion graphics in a Content Studio workspace - change colours, fonts, captions, cards or zoom, try options side by side as still frames, or build a new graphic part (lower third, progress bar, arrow, before/after, logo sting, numbered step) that every reel can use. Use when they say "change my look", "try a different font", "make my captions bigger", "I want a lower third", "build me a graphic for...", "design my style", or pass colours, fonts, captions, cards or a part name.
argument-hint: "[colours | fonts | captions | cards | new part <what> | reference <link or file>]"
---

# Develop your style

The creator's look and graphics live in `src/style/` and nowhere else: `look.ts` holds every colour, font and
size; the parts (`Caption`, `Card`, `TextCard`, `EndCard`, `Media` and any built for them) read it. It started
plain and belongs to them. Your job is to help them shape it, by showing, not describing.

Read `src/style/README.md` and `look.ts` first, and `profile/PROFILE.md` ("Graphics to build next").

## Ground rules

- **Show, don't describe.** Every proposal is a still frame they can look at. Two or three options side by
  side, the current look first, so they compare against what they have. Never more than three.
- **Their taste wins.** Suggest from their own reels and the references they give; never from another
  creator's or a brand's style unless they point at it and say "like this".
- **One look file.** Colours and fonts are typed only in `look.ts`. A part never hard-codes a colour or a font.
- **Changes reach every reel.** Before saving, say which of their reels will look different, and get a yes.
- **Keep what they approved.** Change only what they asked about.

## Changing the look (colours, fonts, captions, cards, zoom)

1. Ask what they want in one line if it is not clear. If they give a reference (a reel, a screenshot, a brand
   page), look at it and say what you see in it: colours (sample the pixels), type, size, position.
2. Make the options: for each, a copy of `look.ts` with only the changed values, rendered as a still of the
   starter reel on a frame that shows the change (captions: a word on screen; cards: frame 250):
   `npx remotion still src/index.ts StarterReel out/style/<option>.png --frame=<n>`. Copy `src/style/look.ts` to
   `out/style/look.backup.ts` first; write each option into `src/style/look.ts`, render its still, and copy the
   backup back before the next one and when you are done.
3. Put them side by side (`ffmpeg -i a.png -i b.png -i c.png -filter_complex hstack=inputs=3 out/style/compare.png`; with two options, `inputs=2`),
   open it for them, and name each option in one line.
4. Save the one they pick in `look.ts`. Fonts: an installed font needs only `family`; a file they give you goes
   in `public/fonts/` and is named in `file`. Check the licence of a font they did not make or buy: say so if
   it is not free for commercial use.
5. If one of their reels is open in Content Studio, tell them it updates live; otherwise render a still of their
   latest reel in the new look.

## Building a new part

1. Agree what it is in one sentence, and where it appears (which line of which reel, or "every reel").
2. If they have it in their own reels already, find the moment (reel and second) and look at it: match its
   size, place and motion. If not, sketch it in words and ask before building.
3. Write it as `src/style/<Name>.tsx`: a React component that reads colours and fonts from `look.ts` and
   `fonts.ts`, takes its text and timing as props, and animates from the frame number (no keyframes). Keep text
   inside x 80-1000 and y 260-1400. Add a line to the table in `src/style/README.md`.
4. Show it: a still at the moment it is fully on screen, and a two-second render of it on the starter reel
   if it moves (register a small test composition, render, then remove the test composition).
5. Type-check (`npx tsc --noEmit`) before you show it. If it is on their "Graphics to build next" list in
   `profile/PROFILE.md`, cross it off.

## After any change

Add one dated line to EDITING.md "Learned from your notes" when the change is a rule about how they edit
("captions always two words at a time"), not just a value. Say plainly what changed and what you did not test.
