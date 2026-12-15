"""Render a Content Studio reel and file it as the next version, for Content Studio's Render button.

    python studio/render.py "God of War Kratos" "what changed since the last version"

Same steps Revise uses after a render: storyboard.render() writes "<Reel>.mp4", which is then copied
to "<Reel> vN.mp4" (never over a kept version) and added to the reel's versions list. Prints progress
lines for the studio and ends with VERSION <n> <file>.
"""
import os
import shutil
import sys
from datetime import datetime
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
APP = Path(os.environ.get("CONTENT_STUDIO_TOOLS", REPO / "tools"))


def main():
    if len(sys.argv) < 2:
        sys.exit('Usage: python studio/render.py "<reel folder name>" ["notes"]')
    home = REPO / sys.argv[1]
    notes = (sys.argv[2] if len(sys.argv) > 2 else "").strip() or "Rendered from Content Studio"
    if not (home / "footage" / "storyboard.json").is_file():
        sys.exit(f"No Content Studio reel named {sys.argv[1]!r} in {REPO}")
    sys.path.insert(0, str(APP))
    import storyboard  # Content Studio's storyboard.py

    storyboard.render(REPO, home, lambda msg: print(msg, flush=True))
    story = storyboard.load(home)
    versions = story.get("versions") or []
    n = max([v.get("n", 0) for v in versions] + [0]) + 1
    while (home / f"{home.name} v{n}.mp4").exists():  # never overwrite a kept version
        n += 1
    file = f"{home.name} v{n}.mp4"
    shutil.copy2(home / story["render"]["file"], home / file)
    versions.append({"n": n, "file": file, "at": datetime.now().isoformat(timespec="seconds"), "notes": notes[:2000]})
    storyboard.update_server_fields(home, versions=versions)
    print(f"VERSION {n} {file}", flush=True)


if __name__ == "__main__":
    main()
