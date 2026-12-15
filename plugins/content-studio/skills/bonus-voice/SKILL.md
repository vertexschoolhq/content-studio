---
name: bonus-voice
description: Optional bonus for a Content Studio workspace - switch on (or off) an AI clone of the creator's own voice for voiceovers, and AI sound effects in Content Studio's sound panel, using the creator's own ElevenLabs account. Use only when they ask for it - "clone my voice", "AI voice", "I don't want to record", "voice bonus", "make sound effects from a description" - or say they have an ElevenLabs account. Never offer it during onboarding or in the middle of a reel; recording their own voice is how Content Studio works.
argument-hint: "[on | off | test]"
---

# Bonus: an AI clone of your voice

Content Studio is complete without this. Every reel is made from the creator's own recording
(`<Reel Name>/vo/vo-raw.wav`). This bonus is for a creator who asks for it. Never talk anyone into it.

What it is, in the words to use with them:

- **What it adds:** a voiceover made from the approved script in an AI copy of their own voice, for reels where
  they don't record. And, in Content Studio's sound panel, sound effects made from a short description.
- **What it costs:** their own ElevenLabs account and its credits. Every voiceover and every sound effect spends
  some.
- **What leaves their PC:** the script text (for a voiceover) or the description (for a sound effect) goes to
  ElevenLabs. Nothing else does.
- **Whose voice:** only a clone of their own voice, made by them in their own account. Never set this up with
  anyone else's voice, and say so if they ask.

Read `profile/profile.json` first. If it is missing, onboarding has not run: offer `/content-studio:onboard` and stop.

## Switching it on

1. **Say the four points above in a few lines and ask** (AskUserQuestion): **Switch it on** / **Not now**. On
   "not now", stop: nothing changed.
2. **What they need before you can go on:** an ElevenLabs account, a voice in it cloned from their own
   recordings, that voice's ID, and an API key. They make these on ElevenLabs' own site; you cannot do it for
   them, and you never ask for the password. If they don't have a cloned voice yet, tell them that is the first
   thing to do there, and stop until they say it is ready.
3. **The two values go in a file, never in the chat.** Open `tools/.env` for them in Notepad
   (run `notepad tools\.env` yourself; if it is missing, copy `tools/.env.example` to `tools/.env` first). Point at the two lines
   `ELEVENLABS_API_KEY=` and `ELEVENLABS_VOICE_ID=`; they paste each value after the `=` and save.
   - If they paste a key into the chat, tell them at once to delete that key on ElevenLabs' site and make a new
     one, because a key in a chat is no longer private. Do not use the pasted one.
   - Never read `tools/.env`, never print it, never repeat a value. You check only that the two names have a value:
     `python "${CLAUDE_PLUGIN_ROOT}/scripts/doctor.py" --workspace . --bonus`
     prints the row "Voice bonus: key and voice" as OK, or says which of the two is missing.
4. **Switch it on:** set `"voiceover": "elevenlabs"` in `profile/profile.json`, and add one line to
   `profile/PROFILE.md`: "Voice bonus on since <date>: reels without a recording use the cloned voice."
5. **Offer one test, and run it only on a yes** (it spends a few credits). Write one short sentence in their
   voice to `out/bonus-voice-test.txt`, then:
   `python tools/tutor/tools/eleven_vo.py out/bonus-voice-test.txt out/bonus-voice-test.mp3`
   Open the file for them. You cannot hear it: ask them whether it sounds like them. If it fails, read the error
   to them in plain words (wrong key, wrong voice ID, no credits) without showing any value.
6. **Sound effects:** tell them the sound panel in Content Studio now has "Make a sound effect". If Content Studio is
   already running, restart it (`npm run studio`) so it finds the key.

## How reels use it afterwards

- A reel **with** their recording (`vo/vo-raw.*`) always uses the recording. The clone is never used over it.
- A reel **without** a recording gets the cloned voice, and only after they have said yes to the script
  (`python tools/tutor/autopilot.py "<Reel Name>" --approve`).
- It costs credits each time. Never make a voiceover twice for the same script, and never make a new take
  after a note without a yes (`/content-studio:reel-notes` says the same).
- A name the voice says wrong: change the spelling in the text sent to the voice, keep the caption as they
  wrote it, and note the pair in `src/reel-kit/VOICE.md` under a heading "How the cloned voice says it"
  (add the heading the first time).

## Switching it off ("off")

Set `"voiceover": "own"` in `profile/profile.json` and update the line in `PROFILE.md`. From then on a reel
without a recording waits for one. The two values stay in `tools/.env` until they remove them: offer to open the
file so they can clear the two lines themselves, and remind them they can delete the key on ElevenLabs' site.

## "test"

Step 5 above, with a yes first.
