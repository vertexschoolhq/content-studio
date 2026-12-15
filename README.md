# Content Studio

Claude makes your videos with you, from your own footage, in your own voice and your own look: reels for
Instagram, TikTok or Shorts, or long videos for YouTube. A motion-graphics kit does the captions, cards and
highlights. Everything happens in a chat in the Claude desktop app. There is no code editor and nothing for you
to run: you answer, approve and give notes, and Claude does the rest.

You need a Windows PC, a paid Claude plan, and the Claude desktop app. Claude installs anything else that is
missing, with your OK.

## Read this first

### How a video gets made

A video goes through seven stages. Claude does the building, and stops at the four that are yours.

| Stage | Who | What happens |
|---|---|---|
| Sort your clips | You | Folders your way, a line about each. Or Claude pitches ideas from your footage. |
| Reads your folders | Claude | The order, the pop-ups and the shot under every line. |
| Approve the plan | You | One plan and one script in your voice. Nothing is built until you say yes. |
| Record the voiceover | You | You read the script. Claude trims the pauses. |
| Builds the edit | Claude | Captions, cards and cuts in your look, timed to your words. |
| Renders version 1 | Claude | It checks the frames before you see it. |
| Give your notes | You | One note is one change. The rest stays. |

The order matters: your voiceover comes before the edit, because every caption and every cut is timed to the
words you said. Nobody types frame numbers.

### What stays on your PC

Content Studio has no account and no server of its own. It is a set of skills and tools that Claude runs on your
computer, in your Content Studio folder.

- **Stays on your PC:** your footage (only an index of it is kept), your voice recordings, every version of every
  video, the files that hold your voice, editing rules, glossary and look, and the live preview.
- **Goes to Claude:** what you type in the chat, the scripts and notes it reads and writes, and small contact
  sheets of your footage, under your own Claude plan and its terms.
- **Only when a video needs it:** search words sent to video and image search services, when a video needs game
  or reference footage. Footage it finds belongs to its owners: Content Studio keeps a credit for every clip and
  marks the ones whose rights you should check.

## The steps, in order

Every step works the same way: copy the line, paste it into the chat in the Claude desktop app, and answer
Claude.

### 1. Install Content Studio

Make a home for your videos: create a new empty folder, for example `Videos\Content Studio`. Then open the
Claude desktop app, go to the **Code** tab, start a new session and pick that folder as the project folder.
Everything you make will live in that folder.

```
/plugin install content-studio --marketplace vertexschoolhq/content-studio
```

If Claude asks where to install it, choose **User**, so it works in every folder.

### 2. Install Remotion

Remotion is the engine that turns your edit into a video file. This line starts setup, and the first thing setup
does is check your PC and install what is missing: Remotion and the programs it needs. Say yes when Claude asks.

```
/content-studio:onboard
```

Claude then makes a two-second test video and opens it. If it plays, Remotion works on your PC. Stay in the same
chat: setup carries on from here.

### 3. Set up your studio

Nothing to paste: setup carries on in the same chat. It takes about an hour, and Claude does most of the work.
Claude asks who you are, watches videos you already posted, builds your glossary with you, makes an index of your
footage, and starts your first video. You approve what it learned about you before any of it becomes a rule.

Setup writes five files that make a video sound and look like you. Claude reads them before every video. They
are plain text you can open and read, and nothing in them changes without your yes.

| | File | What it holds |
|---|---|---|
| Who you are | `PROFILE.md` | Your name, what your videos are about, who watches them, and what you want from them. |
| How you talk | `VOICE.md` | How you open a video, how long your sentences are, and the words you use and never use. Every script is checked against it. |
| How you cut | `EDITING.md` | How fast, how long a shot stays, and when a card or a caption comes in. It grows from your notes. |
| Your words | `GLOSSARY.md` | The terms of your craft, the way you explain them, and what has to be on screen when a video says one. |
| Your look | `look.ts` | Colours, fonts, captions, card frames and zoom. Every graphic reads it, so one change restyles every video. |

You can stop anytime. If you closed the chat, paste `/content-studio:onboard` again and setup picks up where it
left off.

### 4. Play with motion graphics

A motion graphic is anything that moves on top of your footage: captions, cards, arrows, a progress bar. Ask
Claude for one, see it as a still and a two-second test clip, and keep the ones that feel like you. Nothing goes
in a video until you say you like it.

```
/content-studio:style
```

Learn the names: when you know what a graphic is called, it is easy to ask for. Some to try:

- **Text and captions:** kinetic typography, typewriter, highlight marker, word swap, strike-through, mask reveal
- **Explain a step:** numbered step, checklist, timeline, progress bar
- **Compare:** before and after slider, split screen
- **Point at something:** callout arrow, circle draw, zoom box
- **Numbers and charts:** counter, bar chart, line chart, progress ring, countdown
- **Software on screen:** cursor click, keyboard shortcut, value slider
- **Transitions:** wipe, iris reveal, punch-in zoom, glitch
- **Name, quote and ending:** lower third, quote card, follow button

For example: `/content-studio:style build me a numbered step graphic`. Ask for two or three versions and pick one.
A graphic Claude builds for you can be used in every video after that.

### 5. Make your first video

Pick the format: a reel (vertical, up to a minute, for Instagram, TikTok or Shorts) or a long video (wide, for
YouTube). Make a folder for the video inside your Content Studio folder and drop your clips in, sorted the way you
picture the edit: a folder for the opening shot, one for the steps, one for the pictures that pop up, one for what
runs underneath. Numbers or words like first, next and last set the order. For a long video, a folder per chapter
works well. Then tell Claude what each clip is: a line each in the chat, a note in the folder, or a voice memo.

```
/content-studio:new-reel
```

Claude reads how you sorted your clips and writes one plan and one script, like an outline you would write by
hand. It asks at most two questions, with its best guess first. No clips yet? Say "pitch me ideas" instead.

### 6. Record your voice

When the script is approved, read it out loud with any recorder, on your phone or your PC. Save it in the video's
folder as `vo\vo-raw.wav` (an .mp3 or .m4a works too) and tell Claude it is there. Claude trims the pauses and sets
the loudness. Leave your pauses in, and record again any time: the whole video re-times itself to the new take.

### 7. Watch it and give notes

Ask Claude to "open Content Studio": it starts a live preview on your PC where you watch the video and pin a note
on the exact frame. Then paste this, or just type your notes.

```
/content-studio:reel-notes
```

One note is one change, and everything you did not mention stays as it was. Every version you have seen is kept.

### 8. Teach it more

Use this after you post new videos, when you start using a new term, or when you have more footage to index.

```
/content-studio:learn-style
```

### 9. Build your agent team

An agent is a helper Claude starts for one job. Give each part of your video its own agent, and they work side by
side. Claude writes each one as a small file in your folder and tells you its job in plain words before it saves
it.

```
Build me a team of agents for my videos, one for each part: script, edit, motion graphics, sound, and a final check. Use what you learned about me.
```

### 10. Make it one skill

The final step. Claude gathers your voice, your cut, your look, your words, how you sort your clips and your agent
team into one skill of your own. From then on, one line starts a video your way.

```
Compile everything you learned about me into one skill called my-studio: my voice, my editing, my look, my glossary, how I sort my clips, and my agent team.
```

Then start a video with `/my-studio`. Run the line again after you have changed a lot, to bring it up to date.
The skill lives in your folder, and Content Studio updates never overwrite it.

`GUIDE.md` in your Content Studio folder explains every folder and how the motion graphics are made.

## If something goes wrong

- **The install line is not recognised:** type these two lines instead, one at a time:
  `/plugin marketplace add vertexschoolhq/content-studio`, then `/plugin install content-studio@content-studio`.
- **The `/content-studio` commands do not appear:** type `/reload-plugins`, or close the Claude desktop app and
  open it again.
- **Claude says a program is missing:** say yes when it offers to install it. If it still cannot find the program
  afterwards, close the Claude desktop app, open it again and paste `/content-studio:onboard` again.

## Getting a newer version

In your Content Studio folder, tell Claude "update Content Studio". It fetches the newest version, asks you to type
`/reload-plugins` (or to close and reopen the Claude desktop app), then refreshes your folder's kit. It never
touches your voice, your glossary, your look or your videos.

## Bonus: an AI clone of your voice

You never need this: recording your own voice is how Content Studio works. If you have an ElevenLabs account with a
clone of your own voice, type `/content-studio:bonus-voice`. Claude explains what it adds (voiceovers in your
cloned voice, and sound effects made from a description), what it costs (your ElevenLabs credits), and sets it up
with you. You switch it off the same way.

## Licences

- **Remotion.** Content Studio is built on [Remotion](https://www.remotion.dev), the video engine that turns the
  code in your Content Studio folder into video. Remotion has its own licence: it is free for an individual, a
  non-profit, or a company of up to 3 people. A bigger company needs a Remotion Company Licence for each person
  who makes videos with it. Read the terms at [remotion.dev/license](https://www.remotion.dev/license); they are
  between you and Remotion.
- **The services you sign up for** (Claude and the footage search services, and ElevenLabs if you switch on the
  voice bonus) each have their own terms, which you accept when you create your account.
- **Footage Claude finds for you** belongs to its owners. Content Studio keeps a credit for every clip it uses and
  marks the ones whose rights you should check; using them is your call.
- **Content Studio itself:** © 2026 KoreyVS. All rights reserved.
