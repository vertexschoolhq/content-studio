"""the creator's ElevenLabs voiceover for a reel script, called by Claude from the content-studio skill (step 5).

    python eleven_vo.py <script.txt> <out.mp3> [--voice VOICE_ID] [--model eleven_v4]
        [--stability 0.17] [--similarity 1.0] [--clone-strength 0.35]   (defaults = the creator's settings)

The API key and voice id come from Windows user environment variables the creator sets himself
(ELEVENLABS_API_KEY, ELEVENLABS_VOICE_ID). They're read from the registry too, so a key set with `setx`
works without restarting the app. The key is never printed or written anywhere.
The result is the raw ElevenLabs take: run tighten-vo on it next (--split 0.35, stereo, -14 LUFS).
"""

import argparse
import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path


def user_env(name):
    v = os.environ.get(name)
    if v:
        return v.strip()
    try:  # set with `setx` after this process started: read it from the user's registry hive
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as k:
            return str(winreg.QueryValueEx(k, name)[0]).strip()
    except OSError:
        pass
    env = Path(__file__).resolve().parents[2] / ".env"  # <workspace>/tools/.env
    if env.exists():
        for line in env.read_text(encoding="utf-8").splitlines():
            k, _, v = line.partition("=")
            if k.strip() == name and v.strip():
                return v.strip().strip('"')
    return ""


def main():
    p = argparse.ArgumentParser()
    p.add_argument("script")
    p.add_argument("out")
    p.add_argument("--voice", default="")
    # the creator's settings from the ElevenLabs site (2026-11-06): Eleven v4, Stability 17%, Similarity 100%,
    # Clone strength 35%. clone_strength only exists on v4 models.
    p.add_argument("--model", default="eleven_v4")
    p.add_argument("--stability", type=float, default=0.17)
    p.add_argument("--similarity", type=float, default=1.0)
    p.add_argument("--clone-strength", type=float, default=0.35)
    a = p.parse_args()

    key = user_env("ELEVENLABS_API_KEY")
    voice = a.voice or user_env("ELEVENLABS_VOICE_ID")
    if not key:
        sys.exit("No ElevenLabs key: the creator sets it once with  setx ELEVENLABS_API_KEY \"<key>\"")
    if not voice:
        sys.exit("No voice id: pass --voice or set ELEVENLABS_VOICE_ID (ElevenLabs > Voices > your clone > ID)")
    text = Path(a.script).read_text(encoding="utf-8").strip()
    if len(text.split()) < 10:
        sys.exit("The script file is nearly empty.")

    settings = {"stability": a.stability, "similarity_boost": a.similarity}
    if "v4" in a.model:
        settings["clone_strength"] = a.clone_strength
    req = urllib.request.Request(
        f"https://api.elevenlabs.io/v1/text-to-speech/{voice}?output_format=mp3_44100_128",
        data=json.dumps({"text": text, "model_id": a.model, "voice_settings": settings}).encode("utf-8"),
        headers={"xi-api-key": key, "Content-Type": "application/json", "Accept": "audio/mpeg"},
        method="POST")
    try:
        with urllib.request.urlopen(req, timeout=180) as r:
            audio = r.read()
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", "replace")[:300]
        sys.exit(f"ElevenLabs said {e.code}: {detail}")
    Path(a.out).write_bytes(audio)
    print(f"Saved {a.out} ({len(audio) // 1024} KB, {len(text)} characters used)")


if __name__ == "__main__":
    main()
