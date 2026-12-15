"""Create a creator's Content Studio workspace from the plugin's template, or bring an existing one up to date.

    python setup_workspace.py --to "<folder>"            new workspace (the folder must be empty or not exist)
    python setup_workspace.py --to "<folder>" --update   after a plugin update: refresh the kit, keep their work

Nothing of the creator's is ever overwritten. Each file's fingerprint is remembered when it is installed
(.content-studio/manifest.json); on --update a file is replaced only if it is still exactly as installed.
Anything they or Claude changed (VOICE.md, EDITING.md, GLOSSARY.md, their look and parts in src/style, their reels) is kept
and listed, and the new version is saved next to it as <name>.new for comparison.
"""
import argparse
import hashlib
import json
import shutil
import sys
from datetime import datetime
from pathlib import Path

TEMPLATE = Path(__file__).resolve().parent.parent / "template"
CONFIG = Path.home() / ".content-studio" / "config.json"
STARTERS = {"tools/.env.example": "tools/.env"}  # copied once, never touched again


def sha(p):
    return hashlib.sha1(p.read_bytes()).hexdigest()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--to", required=True)
    ap.add_argument("--update", action="store_true")
    a = ap.parse_args()
    if not TEMPLATE.exists():
        sys.exit(f"The plugin's template folder is missing: {TEMPLATE}")
    ws = Path(a.to).expanduser().resolve()
    meta = ws / ".content-studio"
    manifest_path = meta / "manifest.json"
    # a folder VS Code or Claude has just been opened in already holds .vscode or .claude: that still counts as empty
    exists = ws.exists() and any(not p.name.startswith(".") for p in ws.iterdir())
    if exists and not a.update:
        if manifest_path.exists():
            sys.exit(f"{ws} is already a Content Studio workspace. Use --update to refresh it.")
        sys.exit(f"{ws} is not empty. Pick a new folder, so nothing of yours is overwritten.")
    if a.update and not manifest_path.exists():
        sys.exit(f"{ws} is not a Content Studio workspace (no .content-studio/manifest.json).")
    old = json.loads(manifest_path.read_text(encoding="utf-8"))["files"] if a.update else {}

    added, refreshed, kept, files = [], [], [], {}
    for src in sorted(p for p in TEMPLATE.rglob("*") if p.is_file()):
        rel = src.relative_to(TEMPLATE).as_posix()
        dst, new = ws / rel, sha(src)
        if not dst.exists():
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)
            added.append(rel)
        elif sha(dst) == new:
            pass
        elif old.get(rel) == sha(dst):  # untouched since it was installed: safe to replace
            shutil.copy2(src, dst)
            refreshed.append(rel)
        else:  # theirs now
            shutil.copy2(src, dst.with_name(dst.name + ".new"))
            kept.append(rel)
            files[rel] = old.get(rel, "")
            continue
        files[rel] = new

    for example, real in STARTERS.items():
        if (ws / example).exists() and not (ws / real).exists():
            shutil.copy2(ws / example, ws / real)
    for folder in ("profile/learned", "library/sheets", "out"):
        (ws / folder).mkdir(parents=True, exist_ok=True)
    meta.mkdir(exist_ok=True)
    manifest_path.write_text(json.dumps({"updated": datetime.now().isoformat(timespec="seconds"), "files": files},
                                        indent=1), encoding="utf-8")
    CONFIG.parent.mkdir(exist_ok=True)
    CONFIG.write_text(json.dumps({"workspace": str(ws)}, indent=1), encoding="utf-8")

    print(f"workspace: {ws}")
    print(f"  {len(added)} files added, {len(refreshed)} refreshed, {len(kept)} kept as yours")
    for rel in kept:
        print(f"  kept yours: {rel}   (new version saved beside it as {Path(rel).name}.new)")
    if not a.update:
        print('next: run "npm install" in that folder (about a minute)')


if __name__ == "__main__":
    main()
