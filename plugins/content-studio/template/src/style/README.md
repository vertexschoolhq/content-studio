# Your style

This folder is how your reels look. Nothing in it is anyone else's style: it starts plain, and it becomes
yours from your own reels.

| File | What it is |
|---|---|
| `look.ts` | Your colours, fonts, caption settings, card frame and how much footage zooms. Every part reads it. |
| `fonts.ts` | Loads the font files named in `look.ts` from `public/fonts/`. |
| `Caption.tsx` | The spoken words on screen: one word at a time, or a short phrase with the spoken word highlighted. |
| `Card.tsx` | A picture or clip in a frame, arriving your way (pop, fade or cut), with an optional label. |
| `Media.tsx` | A picture or clip filling its box, with your slow push-in. |
| `TextCard.tsx` | A line on its own, with one part in your accent colour. |
| `EndCard.tsx` | The call to action at the end ("Comment KEYWORD", "Follow"). |

## How it grows

- **Onboarding** watches 5 to 10 of your reels and fills in `look.ts`: your colours sampled from your frames,
  your fonts, how big and where your captions sit, how your cards look.
- **`/content-studio:style`** is a design session any time: Claude shows two or three options as still frames,
  you pick, and it saves the choice here. It also builds new parts with you, when your reels use graphics
  these don't cover (a lower third, a progress bar, a before/after slider, a callout arrow). New parts go in
  this folder, read `look.ts`, and get a line in the table above.
- **Your notes** on a reel ("captions smaller", "less zoom") change `look.ts` when you say they are for every
  reel, not just that one.

Rules for Claude: every part reads its colours and fonts from `look.ts`, never a typed-in colour. A change here
changes every reel, so show the creator a still frame before and after, and get a yes.
