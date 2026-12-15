"""Who this workspace belongs to.

Onboarding writes <workspace>/profile/profile.json (name, handle, niche, audience, goal) and may write
profile/posted.txt (topics already posted) and profile/performance.md (what has worked on their account). Every
Claude call the pipeline makes goes through apply(), so its prompts are about THIS creator. With no profile yet,
prompts stay general.
"""
import json
import re
from pathlib import Path

WORKSPACE = Path(__file__).resolve().parent.parent
PROFILE_DIR = WORKSPACE / "profile"


def load():
    try:
        return json.loads((PROFILE_DIR / "profile.json").read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def text(name):
    """A profile text file's contents, or "" if it isn't there yet."""
    try:
        return (PROFILE_DIR / name).read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def apply(system):
    """A system prompt, re-pointed at this creator, with what onboarding learned about them appended."""
    p = load()
    if not p:
        return system
    out = system
    account = (p.get("account_line") or "").strip()  # e.g. "Ana Ruiz (ZBrush character sculptor, @anasculpts)"
    if account:
        out = out.replace("the creator's", f"{account}'s").replace("for the creator", f"for {account}")
    about = [f"- {label}: {p[key]}" for key, label in (
        ("name", "Creator"), ("handle", "Instagram"), ("niche", "What their reels are about"),
        ("audience", "Who watches"), ("library", "Their own footage"), ("goal", "What the reels are for"),
    ) if p.get(key)]
    if about:
        out += ("\n\nAbout the creator this is for (their own footage and their own voice come first; outside "
                "footage is a hook or a reference, not the subject, unless they ask for it):\n" + "\n".join(about))
    return out


def ideas_system(system):
    """The idea-pitch prompt with this account's own track record, once profile/performance.md exists."""
    mine = text("performance.md")
    if not mine:
        return system
    return re.sub(r"What works on this account.*?(?=Each idea must be:)", mine.rstrip() + "\n", system, flags=re.S)
