"""Index a creator's own footage so Claude can find a clip without opening every file.

    python library_index.py --workspace W --add "<folder>" [--limit 150]   scan a folder (again later: only new files)
    python library_index.py --workspace W --summary                        what is in the library
    python library_index.py --workspace W --pending 12                     entries Claude has not described yet
    python library_index.py --workspace W --describe ID --note "..." --tags "a,b,c" [--kind process|render|tutorial|...]
    python library_index.py --workspace W --search "dam standard crease"   find clips by words in notes, tags, names

The footage stays where it is; only library/catalog.json (the list) and library/sheets/<id>.jpg (a small
contact sheet per video, 12 frames with their times) are written into the workspace. Nothing is uploaded.
Describing is Claude's job: it looks at a sheet and writes one line and a few tags with --describe.
"""
import argparse
import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path

VIDEO = {".mp4", ".mov", ".mkv", ".avi", ".webm", ".m4v", ".wmv"}
IMAGE = {".png", ".jpg", ".jpeg", ".webp", ".tif", ".tiff", ".bmp"}
PROJECT = {".zpr", ".ztl", ".zbr", ".zbp", ".blend", ".spp", ".sbs", ".psd", ".ma", ".mb", ".fbx", ".obj"}
SKIP_DIRS = {"node_modules", ".git", "__pycache__", "whisper.cpp", "$RECYCLE.BIN", "System Volume Information"}
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def run(cmd, timeout=120):
    return subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout,
                          creationflags=NO_WINDOW)


def probe(path):
    r = run(["ffprobe", "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(path)], 60)
    try:
        d = json.loads(r.stdout)
    except json.JSONDecodeError:
        return None
    v = next((s for s in d.get("streams", []) if s.get("codec_type") == "video"), None)
    if not v:
        return None
    num, _, den = (v.get("avg_frame_rate") or "0/1").partition("/")
    return {"secs": round(float(d.get("format", {}).get("duration") or 0), 1), "w": v.get("width"), "h": v.get("height"),
            "fps": round(float(num) / float(den or 1), 2) if float(den or 1) else 0,
            "audio": any(s.get("codec_type") == "audio" for s in d.get("streams", []))}


def loud(path):
    """Mean volume of the first minute, to tell a talked-over video from a silent timelapse. None if unknown."""
    r = run(["ffmpeg", "-hide_banner", "-t", "60", "-i", str(path), "-vn", "-af", "volumedetect", "-f", "null", "-"], 120)
    m = re.search(r"mean_volume:\s*(-?[\d.]+) dB", r.stderr or "")
    return float(m.group(1)) if m else None


def sheet(path, secs, out, tiles=12, cols=4, width=320):
    """12 frames spread over the video, each stamped with its time, as one JPG."""
    from PIL import Image, ImageDraw
    frames = []
    for i in range(tiles):
        t = secs * (i + 0.5) / tiles
        tile = out.with_name(f"_{out.stem}_{i}.jpg")
        run(["ffmpeg", "-y", "-loglevel", "error", "-ss", f"{t:.2f}", "-i", str(path), "-frames:v", "1",
             "-vf", f"scale={width}:-2", "-q:v", "4", str(tile)], 60)
        if tile.exists():
            im = Image.open(tile).convert("RGB")
            label = f"{int(t // 60)}:{t % 60:04.1f}"
            d = ImageDraw.Draw(im)
            d.rectangle((0, 0, 10 + 7 * len(label), 15), fill="black")
            d.text((4, 2), label, fill="yellow")
            frames.append(im)
            tile.unlink()
    if not frames:
        return False
    h = max(f.height for f in frames)
    grid = Image.new("RGB", (cols * width, ((len(frames) + cols - 1) // cols) * h), "black")
    for i, im in enumerate(frames):
        grid.paste(im, ((i % cols) * width, (i // cols) * h))
    grid.save(out, quality=78)
    return True


def thumb(path, out, width=640):
    from PIL import Image
    try:
        im = Image.open(path).convert("RGB")
    except Exception:  # noqa: BLE001
        return None
    size = im.size
    im.thumbnail((width, width))
    im.save(out, quality=78)
    return size


class Library:
    def __init__(self, workspace):
        self.dir = Path(workspace) / "library"
        self.sheets = self.dir / "sheets"
        self.path = self.dir / "catalog.json"
        self.sheets.mkdir(parents=True, exist_ok=True)
        self.data = json.loads(self.path.read_text(encoding="utf-8")) if self.path.exists() else {"folders": [], "items": {}}

    def save(self):
        self.path.write_text(json.dumps(self.data, indent=1, ensure_ascii=False), encoding="utf-8")

    def add(self, folder, limit):
        root = Path(folder).expanduser().resolve()
        if not root.is_dir():
            sys.exit(f"not a folder: {root}")
        if str(root) not in self.data["folders"]:
            self.data["folders"].append(str(root))
        new = skipped = projects = 0
        for p in sorted(root.rglob("*")):
            if any(part in SKIP_DIRS for part in p.parts) or not p.is_file():
                continue
            ext = p.suffix.lower()
            if ext in PROJECT:
                projects += 1
                continue
            if ext not in VIDEO | IMAGE:
                continue
            st = p.stat()
            key = hashlib.sha1(f"{p}|{st.st_size}|{int(st.st_mtime)}".encode()).hexdigest()[:12]
            if key in self.data["items"]:
                continue
            if new >= limit:
                skipped += 1
                continue
            item = {"path": str(p), "name": p.name, "folder": str(p.parent.relative_to(root)), "mb": round(st.st_size / 1e6, 1),
                    "modified": int(st.st_mtime), "note": "", "tags": [], "kind": ""}
            if ext in VIDEO:
                info = probe(p)
                if not info or info["secs"] <= 0:
                    continue
                item.update(type="video", **info)
                item["shape"] = "vertical" if info["h"] > info["w"] else "wide" if info["w"] > info["h"] else "square"
                item["mean_db"] = loud(p) if info["audio"] else None
                item["sound"] = ("none" if not info["audio"] else "quiet" if (item["mean_db"] or -99) < -45 else "talk or music")
                item["sheet"] = f"sheets/{key}.jpg" if sheet(p, info["secs"], self.sheets / f"{key}.jpg") else ""
            else:
                size = thumb(p, self.sheets / f"{key}.jpg")
                if not size:
                    continue
                item.update(type="image", w=size[0], h=size[1], sheet=f"sheets/{key}.jpg")
            self.data["items"][key] = item
            new += 1
            if new % 10 == 0:
                self.save()
                print(f"  {new} indexed...", flush=True)
        self.save()
        print(f"indexed {new} new files from {root}" + (f"; {skipped} more wait for the next run (--limit)" if skipped else "")
              + (f"; {projects} project files (.zpr, .ztl, ...) noted but not indexed" if projects else ""))

    def summary(self):
        items = list(self.data["items"].values())
        vids = [i for i in items if i["type"] == "video"]
        print(f"library: {len(items)} files in {len(self.data['folders'])} folder(s); "
              f"{sum(1 for i in items if i['note'])} described")
        for folder in self.data["folders"]:
            print(f"  {folder}")
        print(f"  videos: {len(vids)} ({sum(i['secs'] for i in vids) / 3600:.1f} h)   images: {len(items) - len(vids)}")
        for label, test in (("under 1 min", lambda s: s < 60), ("1-10 min", lambda s: 60 <= s < 600),
                            ("10-60 min", lambda s: 600 <= s < 3600), ("over 1 h", lambda s: s >= 3600)):
            print(f"    {label:<12} {sum(1 for i in vids if test(i['secs']))}")
        for key in ("shape", "sound", "kind"):
            counts = {}
            for i in vids:
                counts[i.get(key) or "?"] = counts.get(i.get(key) or "?", 0) + 1
            print(f"  by {key}: " + ", ".join(f"{k} {v}" for k, v in sorted(counts.items(), key=lambda kv: -kv[1])))

    def pending(self, n):
        todo = [(k, i) for k, i in self.data["items"].items() if not i["note"]]
        todo.sort(key=lambda kv: (kv[1]["type"] != "video", -kv[1].get("modified", 0)))
        print(json.dumps([{"id": k, "name": i["name"], "folder": i["folder"], "type": i["type"], "secs": i.get("secs"),
                           "shape": i.get("shape"), "sound": i.get("sound"), "sheet": str(self.dir / i["sheet"])}
                          for k, i in todo[:n]], indent=1))
        print(f"{len(todo)} still to describe", file=sys.stderr)

    def describe(self, key, note, tags, kind):
        if key not in self.data["items"]:
            sys.exit(f"no such id: {key}")
        item = self.data["items"][key]
        item["note"] = note.strip()
        item["tags"] = [t.strip().lower() for t in (tags or "").split(",") if t.strip()]
        if kind:
            item["kind"] = kind.strip().lower()
        self.save()
        print(f"{key}: {item['name']} described")

    def search(self, words, n=15):
        terms = [w.lower() for w in re.findall(r"[\w'-]+", words) if len(w) > 2]
        hits = []
        for k, i in self.data["items"].items():
            hay = " ".join([i["name"], i["folder"], i["note"], " ".join(i["tags"]), i.get("kind", "")]).lower()
            score = sum((3 if t in i["tags"] else 0) + hay.count(t) for t in terms)
            if score:
                hits.append((score, k, i))
        hits.sort(key=lambda h: -h[0])
        for score, k, i in hits[:n]:
            length = f"{i['secs']:.0f}s {i.get('shape', '')} {i.get('sound', '')}" if i["type"] == "video" else "image"
            print(f"{k} | {i['path']} | {length} | {i['note'] or '(not described yet)'} | sheet: {self.dir / i['sheet']}")
        if not hits:
            print("no match (describe more of the library, or try other words)")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--workspace", required=True)
    ap.add_argument("--add")
    ap.add_argument("--limit", type=int, default=150)
    ap.add_argument("--summary", action="store_true")
    ap.add_argument("--pending", type=int)
    ap.add_argument("--describe")
    ap.add_argument("--note", default="")
    ap.add_argument("--tags", default="")
    ap.add_argument("--kind", default="")
    ap.add_argument("--search")
    a = ap.parse_args()
    lib = Library(a.workspace)
    if a.add:
        lib.add(a.add, a.limit)
    if a.describe:
        lib.describe(a.describe, a.note, a.tags, a.kind)
    if a.pending:
        lib.pending(a.pending)
    if a.search:
        lib.search(a.search)
    if a.summary or not (a.add or a.describe or a.pending or a.search):
        lib.summary()
