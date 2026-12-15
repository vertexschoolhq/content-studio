"""Content Studio setup check: is everything this PC needs installed, and is the workspace ready?

    python doctor.py --pc-only [--json]                 this PC's programs only (before a workspace exists)
    python doctor.py --workspace "<folder>" [--json]    the programs and that workspace
    python doctor.py [--json]                           the programs and the workspace set up last on this PC

Prints one line per check: OK, MISSING (with the exact command that fixes it) or OPTIONAL. Changes nothing.
Exit code 0 when every required check passes.
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

CONFIG = Path.home() / ".content-studio" / "config.json"


def out(cmd):
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=30, shell=isinstance(cmd, str))
        return (r.stdout or r.stderr or "").strip().splitlines()[0] if (r.stdout or r.stderr) else ""
    except (OSError, subprocess.TimeoutExpired, IndexError):
        return ""


def which(*names):
    return next((shutil.which(n) for n in names if shutil.which(n)), None)


def winget_exe(pattern):
    base = Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft" / "WinGet" / "Packages"
    hits = sorted(base.glob(pattern)) if base.exists() else []
    return str(hits[-1]) if hits else None


def python_script(name):
    """A console script pip installed for this Python, even when its Scripts folder is not on PATH."""
    found = which(name)
    if found:
        return found
    import site
    import sysconfig
    folders = [sysconfig.get_path("scripts"), sysconfig.get_path("scripts", f"{os.name}_user"),
               str(Path(site.getuserbase()) / "Scripts")]
    for folder in folders:
        for ext in (".exe", ""):
            if folder and (Path(folder) / (name + ext)).exists():
                return str(Path(folder) / (name + ext))
    return None


def module(name):
    try:
        __import__(name)
        return True
    except Exception:  # noqa: BLE001
        return False


def voice_bonus_on(workspace):
    """The creator switched on the voice bonus (/content-studio:bonus-voice): profile.json says "voiceover": "elevenlabs"."""
    try:
        profile = json.loads((Path(workspace) / "profile" / "profile.json").read_text(encoding="utf-8"))
        return profile.get("voiceover") == "elevenlabs"
    except (OSError, TypeError, ValueError, AttributeError):
        return False


def has_value(workspace, name):
    """True if NAME has a value as an environment variable or in <workspace>/tools/.env. Never returns the value."""
    if os.environ.get(name):
        return True
    try:
        lines = (Path(workspace) / "tools" / ".env").read_text(encoding="utf-8").splitlines()
    except (OSError, TypeError):
        return False
    return any(k.strip() == name and v.strip().strip('"') for k, _, v in (line.partition("=") for line in lines))


def bonus_row(workspace, asked=False):
    """The voice bonus's row, or None: a creator who never switched it on never sees it."""
    if not (asked or (workspace and voice_bonus_on(workspace))):
        return None
    key, voice = has_value(workspace, "ELEVENLABS_API_KEY"), has_value(workspace, "ELEVENLABS_VOICE_ID")
    return {"check": "Voice bonus: key and voice", "ok": bool(key and voice), "required": False,
            "detail": "set" if key and voice else "the key is set, the voice ID is missing" if key else "",
            "fix": "/content-studio:bonus-voice",
            "why": "the AI clone of your voice (a bonus); recording your own voiceover needs nothing"}


def checks(workspace, bonus=False):
    rows = []

    def add(name, ok, detail="", fix="", required=True, why=""):
        rows.append({"check": name, "ok": bool(ok), "required": required, "detail": detail, "fix": fix, "why": why})

    add("Windows", sys.platform.startswith("win"), sys.platform,
        "Content Studio's start script and screen recorder are Windows-only for now.", why="the app")
    add("Python 3.10+", sys.version_info >= (3, 10), sys.version.split()[0],
        "winget install Python.Python.3.12", why="the app and the pipeline runner")
    node = out(["node", "--version"]) if which("node") else ""
    major = int(node.lstrip("v").split(".")[0]) if node[1:2].isdigit() else 0
    add("Node.js 18+", major >= 18, node, "winget install OpenJS.NodeJS.LTS", why="Remotion renders the video")
    add("npm", which("npm", "npm.cmd"), "", "comes with Node.js: winget install OpenJS.NodeJS.LTS", why="installs Remotion")
    add("Git", which("git"), out(["git", "--version"]), "winget install Git.Git", why="keeps your versions; plugin updates")
    add("ffmpeg", which("ffmpeg") and which("ffprobe"), out(["ffmpeg", "-version"])[:40],
        "winget install Gyan.FFmpeg", why="cuts clips, masters the voiceover, makes check sheets")
    ytdlp = which("yt-dlp") or winget_exe("yt-dlp*/yt-dlp.exe")
    add("yt-dlp", ytdlp, ytdlp or "", "winget install yt-dlp.yt-dlp", why="game or reference footage from YouTube")
    add("Claude Code command line", which("claude"), out(["claude", "--version"]) if which("claude") else "",
        "npm install -g @anthropic-ai/claude-code   (then: claude auth login)", required=False,
        why="only for the automatic game-breakdown tools; everything you do with Claude in the desktop app works without it")
    add("Pillow (Python)", module("PIL"), "", f'"{sys.executable}" -m pip install pillow', why="contact sheets")
    watch = python_script("watch-skill")
    add("watch-skill", watch, watch or "", f'"{sys.executable}" -m pip install watch-skill==1.4.3',
        why="lets Claude watch your reels and your library (frames, on-screen text, transcript)")
    add("pyautogui (Python)", module("pyautogui"), "", f'"{sys.executable}" -m pip install pyautogui',
        required=False, why="only for Unreal tutorials where Claude clicks through the app itself")
    row = bonus_row(workspace, bonus)
    if row:
        rows.append(row)

    if workspace:
        w = Path(workspace)
        add("Workspace folder", (w / "src" / "reel-kit").exists() and (w / "tools" / "tutor" / "autopilot.py").exists(), str(w),
            "run setup_workspace.py --to <folder>", why="the project itself")
        add("Workspace: Remotion installed", (w / "node_modules" / "remotion").exists(), "",
            f'cd "{w}" && npm install', why="first-time install, about a minute")
        add("Workspace: profile", (w / "profile" / "profile.json").exists(), "", "/content-studio:onboard",
            required=False, why="who you are; written during onboarding")
        voice = (w / "src" / "reel-kit" / "VOICE.md")
        add("Workspace: your voice learned", voice.exists() and "Not learned yet" not in voice.read_text(encoding="utf-8"),
            "", "/content-studio:onboard", required=False, why="scripts are checked against it")
        gloss = (w / "src" / "reel-kit" / "GLOSSARY.md")
        entries = sum(1 for line in gloss.read_text(encoding="utf-8").splitlines() if line.startswith("### ")) if gloss.exists() else 0
        add("Workspace: your glossary", entries > 0, f"{entries} entries", "/content-studio:onboard", required=False,
            why="your terms and what to show on screen for each")
    return rows


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--workspace")
    ap.add_argument("--pc-only", action="store_true", help="check this PC's programs only, no workspace")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--bonus", action="store_true", help="also check the voice bonus (/content-studio:bonus-voice)")
    a = ap.parse_args()
    ws = None if a.pc_only else a.workspace
    if not ws and not a.pc_only and CONFIG.exists():
        ws = json.loads(CONFIG.read_text(encoding="utf-8")).get("workspace")
    rows = checks(ws, a.bonus)
    failed = [r for r in rows if r["required"] and not r["ok"]]
    if a.json:
        print(json.dumps({"workspace": ws, "ready": not failed, "checks": rows}, indent=1))
    else:
        for r in rows:
            state = "OK      " if r["ok"] else "MISSING " if r["required"] else "OPTIONAL"
            print(f"{state} {r['check']:<32} {r['detail'][:60]}")
            if not r["ok"]:
                print(f"           for: {r['why']}\n           fix: {r['fix']}")
        print(f"\n{'READY' if not failed else str(len(failed)) + ' required item(s) missing'}"
              + (f" | workspace: {ws}" if ws else " | no workspace yet"))
    sys.exit(1 if failed else 0)
