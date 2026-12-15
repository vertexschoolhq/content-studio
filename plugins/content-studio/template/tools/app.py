"""Content Studio - footage for the creator's reels, built on Content Studio's engine.

Three modes: AAA breakdown (how a shipped game built a feature), Tools (software features from
official channels), ArtStation (other artists' work, with credit). YouTube results show the
moments where the feature is actually talked about; "Clip" saves just those seconds.
Everything saves into the reel's own folder in the Remotion repo: <Reel>/footage/ + credits.csv.

Standard library only (plus yt-dlp and ffmpeg). Run: python app.py -> http://localhost:8788
"""

import base64
import concurrent.futures as cf
import csv
import hashlib
import http.client
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import artstation
import creator
import autopilot
import engine
import glossary
import sources
import ideas
import revise
import storyboard
import talkscan
import youtube
from engine import ApiError

ROOT = engine.ROOT
PORT = int(os.environ.get("CONTENT_STUDIO_APP_PORT", "8788"))  # Footage Finder keeps 8787
# This code lives in <workspace>/tools; the workspace itself is the Remotion project the reels are made in.
DEFAULT_REEL_ROOT = str(Path(__file__).resolve().parent.parent)
NOT_REELS = {"src", "public", "scripts", "node_modules", "out", "whisper.cpp", "build", "dist",
             "art-program", "gdp_reel"}
REEL_SUBFOLDERS = {"audio", "background video", "screen recording", "screens", "footage",
                   "brand assets", "instructor photo", "lead magnet"}

TOOLS = {  # official YouTube channels, matched loosely against the channel name
    "Substance Designer": ["adobe substance 3d", "substance 3d"],
    "Substance Painter": ["adobe substance 3d", "substance 3d"],
    "Unreal Engine": ["unreal engine"],
    "Maya": ["autodesk maya", "autodesk media"],
    "ZBrush": ["zbrush", "maxon"],
    "Blender": ["blender"],
    "Houdini": ["sidefx", "houdini"],
    "Marmoset Toolbag": ["marmoset"],
}

STATIC = {}

# Fingerprint of this copy's code. start.bat compares it with an already-running copy and replaces
# that copy if the code changed since it started (an old server behind a new page breaks every tab).
BUILD = hashlib.sha1("".join(
    f"{p.name}{p.stat().st_mtime_ns}{p.stat().st_size}" for p in sorted(ROOT.glob("*.py"))
).encode()).hexdigest()[:10]

RIGHTS = {
    "free": "Pixabay license (free)",
    "artist": "ASK ARTIST - permission + on-screen credit",
    "check": "CHECK RIGHTS - commentary use, credit on screen",
}


# ----------------------------------------------------------- reel folders ---

def reel_root():
    root = Path(engine.key("REEL_ROOT") or DEFAULT_REEL_ROOT)
    if not root.is_dir():
        raise ApiError(f"Can't find the reels folder {root}. Set REEL_ROOT in .env.")
    return root


def list_reels():
    root = reel_root()
    reels = []
    for p in root.iterdir():
        if not p.is_dir() or p.name.startswith(".") or p.name in NOT_REELS:
            continue
        subs = {c.name.lower() for c in p.iterdir() if c.is_dir()}
        if " " in p.name or subs & REEL_SUBFOLDERS:
            reels.append((p.stat().st_mtime, p.name))
    return [name for _, name in sorted(reels, reverse=True)]


WINDOWS_RESERVED = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)),
                    *(f"LPT{i}" for i in range(1, 10))}
SAVE_EXT = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".avif", ".mp4", ".webm", ".mov"}


def reel_dir(reel, create=False):
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "", (reel or "")).strip().rstrip(". ")
    if not name:
        raise ApiError("Pick a reel first (top bar).")
    if name.upper() in WINDOWS_RESERVED or name.startswith(".") or name.lower() in NOT_REELS:
        raise ApiError("That can't be a reel folder name.")
    root = reel_root()
    if (root / name).resolve().parent != root.resolve():
        raise ApiError("Reels must be folders directly inside the reels folder.")
    folder = root / name / "footage"
    if create:
        folder.mkdir(parents=True, exist_ok=True)
    return folder


def new_reel(name):
    name = re.sub(r'[<>:"/\\|?*]+', "", (name or "")).strip()
    if len(name) < 3:
        raise ApiError("Give the reel a name, e.g. 'Black Flag Interiors'.")
    reel_dir(name, create=True)
    return {"reel": name}


def write_credit(folder, beat, file, item, rights):
    path = folder / "credits.csv"
    new = not path.exists()
    try:
        f = path.open("a", newline="", encoding="utf-8")
    except PermissionError:
        raise ApiError(f"Saved {file}, but credits.csv is open in another program (Excel?). "
                       "Close it and save again so the credit gets logged.")
    with f:
        w = csv.writer(f)
        if new:
            w.writerow(["saved_at", "beat", "file", "source", "rights", "title", "creator",
                        "credit_line", "page_url", "media_url", "start", "end"])
        w.writerow([datetime.now().isoformat(timespec="seconds"), beat, file,
                    item.get("source", ""), RIGHTS[rights], item.get("title", ""),
                    item.get("creator", ""), credit_line(item), item.get("page", ""),
                    item.get("media", ""), item.get("start", ""), item.get("end", "")])


def credit_line(item):
    who = (item.get("creator") or "").strip()
    src = item.get("source", "")
    if src == "artstation":
        return f"Art: {who}" + (f" (artstation.com/{item['username']})" if item.get("username") else "")
    if src == "youtube":
        return f"Footage: {who}" if who else "Footage: YouTube"
    if src == "steam":
        return f"{who} (official footage)" if who else "Official game footage"
    return f"Source: {who or item.get('site', '')}".strip()


def file_name(beat, source, key, ext):
    tag = hashlib.sha1(key.encode()).hexdigest()[:4]
    return f"beat{int(beat or 0)}_{engine.safe_name(source, 'web')[:14]}_{tag}{ext}"


# ------------------------------------------------------------------ save ---

def save(body):
    item, beat = body.get("item") or {}, int(body.get("beat") or 0)
    folder = reel_dir(body.get("reel"), create=True)
    url = item.get("media")
    if not url or not str(url).startswith("http"):
        raise ApiError("This one can't be downloaded - open its page instead.")
    rights = "free" if item.get("free") else ("artist" if item.get("rights") == "artist" else "check")
    if item.get("stream") or ".m3u8" in url:
        name = file_name(beat, item.get("source", "web"), url, ".mp4")
        engine.save_stream(item, folder, name)
        write_credit(folder, beat, name, item, rights)
        return {"file": name}
    tries = [url] + ([item["fallback"]] if item.get("fallback") not in (None, "", url) else [])
    for i, u in enumerate(tries):  # ArtStation: try the 4K original, then the large size
        try:
            data, ctype = download(u, item.get("page") or u)
            url = u
            break
        except ApiError:
            if i == len(tries) - 1:
                raise
    ext = engine.ext_for(url, ctype).lower()
    if ext not in SAVE_EXT:
        raise ApiError(f"That link isn't an image or video ({ext}).")
    name = file_name(beat, item.get("source", "web"), url, ext)
    (folder / name).write_bytes(data)
    write_credit(folder, beat, name, {**item, "media": url}, rights)
    return {"file": name}


def download(url, referer):
    req = urllib.request.Request(url, headers={"User-Agent": engine.ua_for(url), "Referer": referer})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            ctype = r.headers.get("Content-Type", "")
            if "text/html" in ctype:
                raise ApiError("That link is a web page, not a file.")
            data = bytearray()
            while chunk := r.read(1 << 16):
                data += chunk
                if len(data) > engine.MAX_DOWNLOAD:
                    raise ApiError("File is over 300 MB - skipped.")
            return bytes(data), ctype
    except urllib.error.HTTPError as e:
        raise ApiError(f"The site refused the download (HTTP {e.code}).")
    except urllib.error.URLError as e:
        raise ApiError(f"Download failed: {e.reason}")
    except (OSError, ValueError, http.client.HTTPException) as e:  # timeouts, dropped connections
        raise ApiError(f"Download failed: {type(e).__name__}")


def clip(body):
    folder = reel_dir(body.get("reel"), create=True)
    beat, vid = int(body.get("beat") or 0), body.get("vid", "")
    if not re.fullmatch(r"[\w-]{11}", vid):
        raise ApiError("That isn't a YouTube video id.")
    start, end = float(body.get("start") or 0), float(body.get("end") or 0)
    name = file_name(beat, "youtube", f"{vid}{start}{end}", ".mp4")
    item = {"source": "youtube", "title": body.get("title", ""), "creator": body.get("channel", ""),
            "page": f"https://www.youtube.com/watch?v={vid}&t={int(start)}s", "media": "",
            "start": f"{start:.1f}", "end": f"{end:.1f}"}
    jid = youtube.start_clip(vid, start, end, folder, name,
                             lambda info, out: write_credit(folder, beat, out.name, item, "check"))
    return {"job": jid, "file": name}


def saved(reel):
    try:
        folder = reel_dir(reel)
    except ApiError:
        return []
    path = folder / "credits.csv"
    if not path.exists():
        return []
    with path.open(encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    return [{**{k: v or "" for k, v in r.items() if k}, "url":
             f"/reel-file/{urllib.parse.quote(reel)}/{urllib.parse.quote(r['file'])}"}
            for r in reversed(rows) if r.get("file") and (folder / r["file"]).is_file()]


# ----------------------------------------------------------------- modes ---

def run_parallel(jobs):
    """{name: (fn, args)} -> ({name: result}, {name: error})"""
    out, errors = {}, {}
    with cf.ThreadPoolExecutor(max_workers=6) as pool:
        futs = {pool.submit(fn, *args): name for name, (fn, args) in jobs.items()}
        for f in cf.as_completed(futs):
            try:
                out[futs[f]] = f.result()
            except Exception as e:  # noqa: BLE001 - shown on the page
                errors[futs[f]] = str(e)
    return out, errors


def articles(q):
    res = engine.brave_get("web", q)
    return [{"title": re.sub(r"<[^>]+>", "", r.get("title") or ""), "url": r.get("url", ""),
             "desc": re.sub(r"<[^>]+>", "", r.get("description") or ""),
             "site": engine.host(r.get("url", "")).replace("www.", ""),
             "thumb": (r.get("thumbnail") or {}).get("src", "")}
            for r in (res.get("web") or {}).get("results") or []][:10]


def aaa(game, feature, also="", talk=""):
    game, feature = (game or "").strip(), (feature or "").strip()
    if not feature:
        raise ApiError("Type the feature, e.g. 'fake interiors' or 'grass'.")
    topic = f"{game} {feature}".strip()

    def yt():
        vids = youtube.search_many([topic, f"{topic} GDC talk", f"{topic} tech breakdown"], 8)
        game_words = youtube.terms_of(game)
        if game_words:  # loose searches drift into unrelated videos; keep ones that name the game
            vids = [v for v in vids if youtube._hits(f"{v['title']} {v['channel']}", game_words)]
        # A talk the creator names goes first and skips the game-name filter: an artist's own talk often doesn't name
        # the game ("Marcin Klicki - Micro Detail Maps for Creatures" for a Cyberpunk 2077 reel found nothing).
        tid = (re.search(r"(?:v=|youtu\.be/|^)([\w-]{11})(?:[&?#]|$)", talk.strip()) or [None, None])[1] if talk else None
        if tid:
            info = youtube.video_info(tid)
            vids = [{"id": tid, "title": info.get("title") or "", "channel": info.get("channel") or info.get("uploader") or "",
                     "duration": info.get("duration") or 0, "views": info.get("view_count") or 0,
                     "url": f"https://www.youtube.com/watch?v={tid}",
                     "thumb": f"https://i.ytimg.com/vi/{tid}/hqdefault.jpg"}] + [v for v in vids if v["id"] != tid]
        return youtube.with_moments(vids, f"{feature} {also}")

    jobs = {
        "youtube": (yt, ()),
        "images": (engine.brave_images, (topic,)),
        "articles": (articles, (f"{topic} breakdown how it works",)),
    }
    if game:
        jobs["steam"] = (engine.steam_game, (game,))
    res, errors = run_parallel(jobs)
    # Source check: AI-tool demos, stock, reposts and fan art never reach a game reel (sources.py).
    steam = res.get("steam") or {}
    media = steam.get("results", []) + sources.keep(res.get("images", []), game or topic,
                                                    owners=steam.get("owners") or (), game=bool(game))
    return {"youtube": res.get("youtube"), "media": media, "articles": res.get("articles", []),
            "errors": errors}


def tools(tool, feature, also=""):
    tool, feature = (tool or "").strip(), (feature or "").strip()
    if tool not in TOOLS:
        raise ApiError("Pick a tool.")
    if not feature:
        raise ApiError("Type the feature, e.g. 'tile generator' or 'nanite'.")
    channels = TOOLS[tool]
    topic = f"{tool} {feature}"

    def yt():
        vids = youtube.search_many([f"{channels[0]} {feature}", topic, f"{topic} tutorial"], 10)
        for v in vids:
            v["official"] = any(c in v["channel"].lower() for c in channels)
        vids.sort(key=lambda v: not v["official"])  # stable: official channels first
        res = youtube.with_moments(vids, f"{feature} {also}", limit=10)
        res["videos"].sort(key=lambda v: (not v.get("official"), -v.get("best", 0)))
        return res

    res, errors = run_parallel({"youtube": (yt, ()),
                                "images": (engine.brave_images, (topic,)),
                                "articles": (articles, (f"{topic} documentation",))})
    return {"youtube": res.get("youtube"), "media": sources.keep(res.get("images", []), tool, game=False),
            "articles": res.get("articles", []), "errors": errors}


def artstation_search(q):
    kind, val = artstation.parse_link(q)
    if kind == "project" and "artstation" in (q or ""):
        return {"project": artstation.project(val)}
    if kind == "user" and "artstation" in (q or ""):
        return {"user": artstation.user_projects(val)}
    return {"discover": artstation.discover(q)}


# ------------------------------------------------------------- ask claude ---

ASK_SYSTEM = """You plan footage for the creator's Instagram reels (vertical 1080x1920, game art education:
Substance Designer/Painter, Unreal Engine, Maya, ZBrush, Blender, AAA game tech). Split the script into
beats, one per 3-6 seconds of voiceover (usually 6-10 beats). For each beat pick ONE mode:
"aaa" = how a shipped game did something (needs game + feature, e.g. game "Assassin's Creed Black Flag",
feature "fake interiors"), "tools" = a software feature (tool must be one of: Substance Designer,
Substance Painter, Unreal Engine, Maya, ZBrush, Blender, Houdini, Marmoset Toolbag), "artstation" = other
artists' finished work (search = 2-6 words artists would tag it with), "record" = the creator must screen-record
it himself (say exactly what to record). Prefer a moving, finished, beautiful shot over UI.
Reply with JSON only, no prose, no code fences:
{"beats": [{"line": "<the VO words, under 15>", "mode": "aaa|tools|artstation|record", "game": "",
"tool": "", "feature": "<2-5 words>", "search": "<artstation search, else empty>",
"note": "<what the shot must show, under 12 words>"}]}"""


IMAGE_TYPES = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp"}


def claude_json(system, prompt, timeout=150, images=(), meta=None):
    """One Claude Code call on the creator's subscription, no tools, JSON object back. `images` go in the message
    itself as image blocks (stream-json input). Never via the Read tool: that path cost ~209K tokens per
    picture against ~1.7K this way, for the same answer."""
    system = creator.apply(system)  # whose reels these are: profile/profile.json
    exe = engine.claude_exe()
    if not exe:
        raise ApiError("Claude Code isn't installed on this PC, so this can't run.")
    # The system prompt goes in a file, not on the command line: Windows caps a command line at 32,767
    # characters, and EDITING.md alone passed that on 2026-11-19 (Autopilot died with WinError 206).
    with tempfile.NamedTemporaryFile("w", suffix=".txt", encoding="utf-8", delete=False) as f:
        f.write(system)
        system_file = f.name
    args = [exe, "-p", "--model", "sonnet", "--system-prompt-file", system_file, "--tools", "", "--setting-sources", ""]
    if images:
        blocks = [{"type": "image", "source": {"type": "base64", "media_type": IMAGE_TYPES.get(Path(p).suffix.lower(), "image/png"),
                                               "data": base64.b64encode(Path(p).read_bytes()).decode()}} for p in images]
        stdin = json.dumps({"type": "user", "message": {"role": "user", "content": blocks + [{"type": "text", "text": prompt}]}})
        args += ["--input-format", "stream-json", "--output-format", "stream-json", "--verbose"]
    else:
        stdin = prompt
        args += ["--output-format", "json"]
    with tempfile.TemporaryDirectory() as cwd:  # empty folder: nothing local for it to read
        try:
            r = subprocess.run(args, input=stdin, capture_output=True, text=True, encoding="utf-8",
                               timeout=timeout, cwd=cwd, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except subprocess.TimeoutExpired:
            raise ApiError(f"Claude took over {timeout // 60} minutes. Try again.")
        finally:
            Path(system_file).unlink(missing_ok=True)
    try:
        if images:  # stream-json: one JSON object per line; the answer is the "result" line
            outer = next(d for d in (json.loads(x) for x in r.stdout.splitlines() if x.strip().startswith("{"))
                         if d.get("type") == "result")
        else:
            outer = json.loads(r.stdout)
    except (json.JSONDecodeError, StopIteration):
        raise ApiError("Claude didn't answer: " + (r.stderr or r.stdout).strip()[-200:])
    if outer.get("is_error"):
        raise ApiError("Claude said: " + str(outer.get("result", ""))[:200])
    if meta is not None:  # the caller wants the token count (talkscan records it per talk)
        meta["usage"] = outer.get("usage") or {}
    m = re.search(r"\{.*\}", str(outer.get("result", "")), re.S)
    try:
        return json.loads(m.group(0)) if m else {}
    except json.JSONDecodeError:
        return {}


SUGGEST_SYSTEM = """You help a game-art educator find reel topics. Given a game (or a 3D tool), list the visual
techniques and features in it that a game artist could learn from AND that have been explained publicly (GDC talks,
developer interviews, Digital Foundry, studio breakdowns, official tool videos). Prefer things that look great on
screen and have a production reason (budget, memory, draw calls, team size, deadline). Be specific: "interior mapping
on windows", not "graphics". If you don't know the game well, say so in "note" and keep to safe, common techniques.
Reply with JSON only, no prose, no code fences:
{"note": "", "features": [{"feature": "<2-5 words to search>", "also": "<3-5 words an expert would say about it>",
"why": "<one short line: what's interesting about it>"}]}"""


def suggest(mode, name):
    name = (name or "").strip()[:80]
    if len(name) < 2:
        raise ApiError("Type the game first." if mode == "aaa" else "Pick the tool first.")
    what = f"the game {name}" if mode == "aaa" else f"the 3D tool {name}"
    # Ground it in what YouTube actually covers, so newer games get real answers, not guesses.
    queries = ([f"{name} breakdown", f"how {name} was made", f"{name} graphics tech"] if mode == "aaa"
               else [f"{name} new features", f"{name} official tutorial"])
    vids = youtube.search_many(queries, 8)
    if mode == "aaa":
        words = youtube.terms_of(name)
        vids = [v for v in vids if not words or youtube._hits(v["title"], words)]
    covered = "\n".join(f"- {v['title']} ({v['channel']})" for v in vids[:20])
    prompt = f"List 6 features for {what}."
    if covered:
        prompt += ("\n\nVideos about it on YouTube right now (prefer features these actually cover, so "
                   "there's footage):\n" + covered)
    data = claude_json(SUGGEST_SYSTEM, prompt, timeout=120)
    feats = [f for f in data.get("features") or [] if isinstance(f, dict) and f.get("feature")][:8]
    if not feats:
        raise ApiError("No suggestions came back. Try again, or type a feature yourself.")

    # Same footage check as Ideas: a suggestion is only useful if a video explains it.
    def check(f):
        idea = {"mode": mode, "game": name if mode == "aaa" else "", "tool": name if mode == "tools" else "",
                "feature": f["feature"], "also": f.get("also", "")}
        try:
            ideas.check_footage(idea, TOOLS, {})
        except ApiError:
            pass
        if idea.get("footage"):
            v, m = idea["footage"]["video"], idea["footage"]["moment"]
            f["proof"] = {"title": v.get("title", ""), "channel": v.get("channel", ""), "t": m["t"]}
        return f

    with cf.ThreadPoolExecutor(max_workers=4) as pool:
        feats = list(pool.map(check, feats))
    feats.sort(key=lambda f: not f.get("proof"))  # proven ones first
    return {"name": name, "note": str(data.get("note") or ""), "features": feats}


def ask_claude(text):
    text = (text or "").strip()
    if len(text) < 20:
        raise ApiError("Paste the script (or at least a few sentences of it).")
    beats = claude_json(ASK_SYSTEM, "Plan the footage beats for this reel script:\n\n" + text[:8000]
                        ).get("beats") or []
    for b in beats:
        if isinstance(b, dict):
            b["mode"] = str(b.get("mode", "")).strip().lower().replace(" ", "")
    beats = [b for b in beats if isinstance(b, dict)
             and b["mode"] in ("aaa", "tools", "artstation", "record")][:16]
    if not beats:
        raise ApiError("Claude's answer had no beats. Try pasting more of the script.")
    return {"beats": beats}


# ---------------------------------------------------------------- status ---

def status():
    env, warning = engine.load_env()
    keys = {name: ("set" if env.get(k) else "missing") for name, k in (
        ("brave", "BRAVE_API_KEY"), ("firecrawl", "FIRECRAWL_API_KEY"),
        ("pixabay", "PIXABAY_API_KEY"), ("steamgriddb", "STEAMGRIDDB_API_KEY"))}
    try:
        root = str(reel_root())
    except ApiError as e:
        root = "ERROR: " + str(e)
    return {"warning": warning, "keys": keys, "ytdlp": bool(youtube.ytdlp_path()),
            "ffmpeg": bool(engine.ffmpeg_path()), "claude": bool(engine.claude_exe()),
            "reel_root": root, "tools": list(TOOLS), "programs": ideas.PROGRAMS, "build": BUILD}


# ---------------------------------------------------------------- server ---

class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        pass

    def send_json(self, obj, code=200):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        path = urllib.parse.urlsplit(self.path)
        q = urllib.parse.parse_qs(path.query or "")
        try:
            if path.path in ("/", "/index.html"):
                body = (ROOT / "index.html").read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            elif path.path == "/api/status":
                self.send_json(status())
            elif path.path == "/api/reels":
                self.send_json({"reels": list_reels()})
            elif path.path == "/api/story":
                self.send_json(story_get(q.get("reel", [""])[0]))
            elif path.path == "/api/autopilot":
                home = reel_home(q.get("reel", [""])[0], create=False)
                ok = home.is_dir()
                self.send_json({"run": autopilot.load_state(home) if ok else None,
                                "revise": revise.load_state(home) if ok else None,
                                "versions": storyboard.load(home).get("versions") or [] if ok else []})
            elif path.path.startswith("/reel-media/"):
                self.send_reel_media(urllib.parse.unquote(path.path[len("/reel-media/"):]))
            elif path.path.startswith("/scan-media/"):  # the pictures of what Claude saw in a talk (talkscan)
                self.send_scan_media(urllib.parse.unquote(path.path[len("/scan-media/"):]))
            elif path.path == "/api/saved":
                self.send_json({"items": saved(q.get("reel", [""])[0])})
            elif path.path == "/api/jobs":
                with youtube._jobs_lock:
                    jobs = sorted((dict(j) for j in youtube.JOBS.values()), key=lambda j: -j["started"])
                self.send_json({"jobs": jobs[:20]})
            elif path.path.startswith("/reel-file/"):
                self.send_reel_file(urllib.parse.unquote(path.path[len("/reel-file/"):]))
            elif path.path in STATIC:
                self.send_static(STATIC[path.path]())
            else:
                self.send_json({"error": "not found"}, 404)
        except ApiError as e:
            self.send_json({"error": str(e)}, 400)
        except Exception as e:  # noqa: BLE001 - e.g. a hand-edited credits.csv
            self.send_json({"error": f"{type(e).__name__}: {e}"}, 500)

    def send_static(self, target):
        if not target.is_file():
            return self.send_json({"error": "not found"}, 404)
        data = target.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", {".svg": "image/svg+xml", ".otf": "font/otf"}[target.suffix])
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "max-age=86400")
        self.end_headers()
        self.wfile.write(data)

    def send_scan_media(self, rel):
        root = talkscan.SCAN_DIR.resolve()
        target = (root / rel).resolve()
        if root not in target.parents or not target.is_file() or target.suffix.lower() != ".jpg":
            return self.send_json({"error": "not found"}, 404)
        data = target.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", "image/jpeg")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(data)

    def send_reel_media(self, rel):
        """Footage, the VO and the rendered reel, for the Storyboard preview. Supports byte
        ranges so <video>/<audio> can seek."""
        reel, _, name = rel.partition("/")
        home = reel_home(reel, create=False).resolve()
        target = (home / name).resolve()
        if (home not in target.parents or not target.is_file()
                or target.suffix.lower() not in SAVE_EXT | AUDIO_EXT):
            return self.send_json({"error": "not found"}, 404)
        size = target.stat().st_size
        start, end = 0, size - 1
        m = re.match(r"bytes=(\d*)-(\d*)", self.headers.get("Range") or "")
        if m and (m.group(1) or m.group(2)):
            if m.group(1):
                start, end = int(m.group(1)), int(m.group(2) or size - 1)
            else:
                start = max(0, size - int(m.group(2)))
            end = min(end, size - 1)
        length = max(0, end - start + 1)
        self.send_response(206 if m else 200)
        self.send_header("Content-Type", engine.mimetypes.guess_type(target.name)[0] or "application/octet-stream")
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(length))
        self.send_header("X-Content-Type-Options", "nosniff")
        if m:
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        self.end_headers()
        with target.open("rb") as f:
            f.seek(start)
            left = length
            while left > 0:
                chunk = f.read(min(1 << 20, left))
                if not chunk:
                    break
                try:
                    self.wfile.write(chunk)
                except (ConnectionError, OSError):
                    return  # the browser stopped reading (normal when seeking)
                left -= len(chunk)

    def send_reel_file(self, rel):
        reel, _, name = rel.partition("/")
        folder = reel_dir(reel).resolve()
        target = (folder / name).resolve()
        if (folder not in target.parents or not target.is_file()
                or target.suffix.lower() not in SAVE_EXT):
            return self.send_json({"error": "not found"}, 404)
        data = target.read_bytes()
        self.send_response(200)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Type", engine.mimetypes.guess_type(target.name)[0]
                         or "application/octet-stream")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_POST(self):
        origin = self.headers.get("Origin")
        if origin and not re.match(r"https?://(localhost|127\.0\.0\.1)(:\d+)?$", origin):
            return self.send_json({"error": "blocked"}, 403)
        split = urllib.parse.urlsplit(self.path)
        if split.path == "/api/story/vo":  # raw audio file, not JSON
            try:
                n = int(self.headers.get("Content-Length") or 0)
                if n > 200 * 1024 * 1024:
                    raise ApiError("That audio file is over 200 MB.")
                return self.send_json(story_vo_upload(split.query, self.rfile.read(n)))
            except ApiError as e:
                return self.send_json({"error": str(e)}, 400)
        try:
            n = int(self.headers.get("Content-Length") or 0)
            b = json.loads(self.rfile.read(n) or b"{}")
        except (ValueError, json.JSONDecodeError):
            return self.send_json({"error": "bad request"}, 400)
        if self.path.startswith("/api/story/"):
            try:
                res = story_route(self.path, b)
                return self.send_json(res) if res is not None else self.send_json({"error": "not found"}, 404)
            except ApiError as e:
                return self.send_json({"error": str(e)}, 400)
            except Exception as e:  # noqa: BLE001
                return self.send_json({"error": f"{type(e).__name__}: {e}"}, 500)
        routes = {
            "/api/aaa": lambda: aaa(b.get("game"), b.get("feature"), b.get("also", "")),
            "/api/tools": lambda: tools(b.get("tool"), b.get("feature"), b.get("also", "")),
            "/api/artstation": lambda: artstation_search(b.get("q", "")),
            "/api/artstation/project": lambda: {"project": artstation.project(b.get("hash", ""))},
            "/api/grab": lambda: engine.grab(b.get("url", "").strip()),
            "/api/save": lambda: save(b),
            "/api/clip": lambda: clip(b),
            "/api/ask": lambda: ask_claude(b.get("text", "")),
            "/api/autopilot": lambda: autopilot_start(b),
            "/api/autopilot/approve": lambda: autopilot_approve(b),
            "/api/revise": lambda: revise_start(b),
            "/api/talkscan": lambda: story_job(str(b.get("reel") or ""), "Watch the talk",
                                               lambda repo, home, say: talkscan.watch_reel(AutopilotContext, home, say)),
            "/api/suggest": lambda: suggest(b.get("mode", "aaa"), b.get("name", "")),
            "/api/ideas": lambda: ideas.run(b.get("focus", ""), b.get("program", ""),
                                            lambda s, p: claude_json(s, p, timeout=240), TOOLS),
            "/api/ideas/log": lambda: ideas.log(b.get("action", ""), b.get("idea") or {}),
            "/api/reels/new": lambda: new_reel(b.get("name")),
            "/api/open": lambda: open_reel(b.get("reel")),
            "/api/ping": lambda: (PRESENCE.ping(b.get("client", "")), {"ok": True})[1],
            "/api/bye": lambda: (PRESENCE.bye(b.get("client", "")), {"ok": True})[1],
        }
        try:
            if self.path == "/api/quit":
                self.send_json({"ok": True})
                threading.Thread(target=SERVER[0].shutdown, daemon=True).start()
            elif self.path in routes:
                self.send_json(routes[self.path]())
            else:
                self.send_json({"error": "not found"}, 404)
        except ApiError as e:
            self.send_json({"error": str(e)}, 400)
        except Exception as e:  # noqa: BLE001
            self.send_json({"error": f"{type(e).__name__}: {e}"}, 500)


# ------------------------------------------------------------- storyboard ---

AUDIO_EXT = {".mp3", ".wav", ".m4a", ".aac", ".flac", ".ogg"}
_busy_reels = set()
_busy_lock = threading.Lock()


def reel_home(reel, create=True):
    """The reel's folder. Plain page loads (GET) pass create=False so they never make folders."""
    return reel_dir(reel, create=create).parent


def story_get(reel):
    home = reel_home(reel, create=False)
    if not home.is_dir():
        raise ApiError("That reel folder doesn't exist any more. Pick another reel.")
    story = storyboard.attach_new(home, storyboard.load(home))
    plan = storyboard.plan(home, story) if story.get("beats") else None
    return {"story": story, "files": storyboard.footage(home), "plan": plan,
            "voice_rules": (reel_root() / "src" / "reel-kit" / "VOICE.md").exists()}


def story_job(reel, label, fn):
    home = reel_home(reel)
    with _busy_lock:  # a double-click must not start two renders
        if home.name in _busy_reels:
            raise ApiError("This reel is already timing or rendering. Wait for it to finish.")
        _busy_reels.add(home.name)

    def work(say):
        try:
            return fn(reel_root(), home, say)
        finally:
            _busy_reels.discard(home.name)

    return {"job": youtube.start_task(f"{home.name}: {label}", work)}


def voice_rules():
    p = reel_root() / "src" / "reel-kit" / "VOICE.md"
    return p.read_text(encoding="utf-8") if p.exists() else "(No VOICE.md found: check general reel craft only.)"


def story_route(path, b):
    reel = b.get("reel")
    if path == "/api/story/save":
        return {"story": storyboard.save(reel_home(reel), b.get("story") or {})}
    if path == "/api/story/split":
        home = reel_home(reel)
        return {"story": storyboard.resplit(home, storyboard.load(home), str(b.get("script", "")))}
    if path == "/api/story/check":
        script = str(b.get("script", ""))
        used = glossary.brief(glossary.find(glossary.load(glossary_path()), script), ("what it is", "why it is used"))
        return storyboard.check_script(script, voice_rules(), lambda s, p: claude_json(s, p, timeout=150), used)
    if path == "/api/story/assemble":
        home = reel_home(reel)
        return {"story": storyboard.assemble(home, storyboard.load(home),
                                             lambda s, p: claude_json(s, p, timeout=150))}
    if path == "/api/story/shots":
        home = reel_home(reel)
        return {"story": storyboard.suggest_shots(reel_root(), home, storyboard.load(home),
                                                  lambda s, p: claude_json(s, p, timeout=180))}
    if path == "/api/story/prompt":
        home = reel_home(reel)
        story = storyboard.load(home)
        return storyboard.remotion_prompt(home, story, storyboard.plan(home, story))
    if path == "/api/story/tts":
        home = reel_home(reel)
        return {"story": storyboard.placeholder_vo(home, storyboard.load(home))}
    if path == "/api/story/time":
        return story_job(reel, "timing to the voiceover",
                         lambda repo, home, say: (storyboard.time_to_vo(repo, home, say),
                                                  "Timed to the voiceover")[1])
    if path == "/api/story/render":
        return story_job(reel, "render", storyboard.render)
    return None


class AutopilotContext:
    """What autopilot.py needs from the app, without importing app (no circular import)."""
    aaa = staticmethod(lambda game, feature, also, talk="": aaa(game, feature, also, talk))
    tools = staticmethod(lambda tool, feature, also: tools(tool, feature, also))
    claude = staticmethod(lambda system, prompt, timeout: claude_json(system, prompt, timeout=timeout))
    look = staticmethod(lambda system, prompt, images, timeout=150: claude_json(system, prompt, timeout, images))
    look_meta = staticmethod(lambda system, prompt, images, timeout, meta: claude_json(system, prompt, timeout, images, meta))
    save = staticmethod(lambda body: save(body))
    write_credit = staticmethod(lambda folder, beat, file, item: write_credit(folder, beat, file, item, "check"))
    voice_rules = staticmethod(lambda: voice_rules())
    editing_rules = staticmethod(lambda: editing_rules())
    glossary = staticmethod(lambda: glossary.load(glossary_path()))  # parsed GLOSSARY.md (cached)
    learn_rules = staticmethod(lambda rules, reel: learn_rules(rules, reel))
    repo = staticmethod(lambda: reel_root())


def editing_path():
    return reel_root() / "src" / "reel-kit" / "EDITING.md"


def glossary_path():
    return reel_root() / "src" / "reel-kit" / "GLOSSARY.md"


def editing_rules():
    p = editing_path()
    return p.read_text(encoding="utf-8") if p.exists() else "(No EDITING.md yet.)"


_rules_lock = threading.Lock()


def learn_rules(rules, reel):
    """Append the general rules a revision taught to EDITING.md (skipping ones already there)."""
    p = editing_path()
    if not p.exists():
        return 0
    with _rules_lock:
        text = p.read_text(encoding="utf-8")
        have = text.lower()
        new = [r.strip().rstrip(".") for r in rules if isinstance(r, str) and len(r.strip()) > 12
               and r.strip().rstrip(".").lower() not in have]
        if new:
            stamp = datetime.now().date().isoformat()
            text = text.rstrip() + "\n" + "".join(f"- {stamp} ({reel}): {r}.\n" for r in new)
            p.write_text(text, encoding="utf-8")
        return len(new)


def revise_start(b):
    reel = str(b.get("reel") or "")
    notes = str(b.get("notes") or "").strip()
    if len(notes) < 10:
        raise ApiError("Write what you want changed (timestamps help).")
    return story_job(reel, "Revise", lambda repo, home, say: revise.run(AutopilotContext, home, notes[:6000], say))


def autopilot_start(b):
    mode = "tools" if b.get("mode") == "tools" else "aaa"
    params = {"mode": mode, "game": str(b.get("game") or "").strip()[:80],
              "tool": str(b.get("tool") or "").strip()[:40], "feature": str(b.get("feature") or "").strip()[:80],
              "also": str(b.get("also") or "").strip()[:80], "angle": str(b.get("angle") or "").strip()[:200],
              "program": str(b.get("program") or "").strip()[:60], "keyword": str(b.get("keyword") or "").strip()[:20],
              "talk": str(b.get("talk") or "").strip()[:120]}  # the talk's YouTube link or id (optional)
    if not params["feature"] or not (params["game"] if mode == "aaa" else params["tool"] in TOOLS):
        raise ApiError("Fill in the game (or pick a tool) and the feature.")
    name = str(b.get("reel") or "").strip() or f"{params['game'] or params['tool']} {params['feature']}".title()
    reel = new_reel(name[:60])["reel"]
    job = story_job(reel, "Autopilot",
                    lambda repo, home, say: autopilot.run(AutopilotContext, home, params, say))
    return {"reel": reel, **job}


def autopilot_approve(b):
    """the creator approved (and maybe edited) the script: Autopilot continues with footage, checks and render."""
    reel = str(b.get("reel") or "")
    home = reel_home(reel)
    state = autopilot.load_state(home) or {}
    if state.get("state") != "waiting_script":
        raise ApiError("This Autopilot run isn't waiting for a script approval.")
    script = str(b.get("script") or "").strip()
    job = story_job(reel, "Autopilot",
                    lambda repo, home, say: autopilot.run(AutopilotContext, home, state.get("params") or {}, say,
                                                          approved=script))
    return {"reel": reel, **job}


def story_vo_upload(query, body):
    q = urllib.parse.parse_qs(query or "")
    home = reel_home(q.get("reel", [""])[0])
    return {"story": storyboard.store_vo(home, storyboard.load(home), q.get("name", ["vo.mp3"])[0], body)}


def open_reel(reel):
    folder = reel_dir(reel, create=True)
    engine.open_folder(folder)
    return {"ok": True, "folder": str(folder)}


def running_build(url):
    try:
        with urllib.request.urlopen(url + "/api/status", timeout=5) as r:
            return json.loads(r.read()).get("build")
    except (OSError, ValueError):
        return None


def replace_old(url):
    """Ask the outdated copy to quit, then wait until its port is free."""
    req = urllib.request.Request(url + "/api/quit", data=b"{}", method="POST",
                                 headers={"Content-Type": "application/json"})
    try:
        urllib.request.urlopen(req, timeout=5).read()
    except OSError:
        pass
    for _ in range(40):
        if not engine.already_running(url):
            return
        time.sleep(0.25)
    sys.exit("An older Content Studio is still running. Restart the PC or end pythonw in Task Manager.")


PRESENCE = engine.Presence()
SERVER = [None]


def main():
    if sys.version_info < (3, 10):
        sys.exit("Content Studio needs Python 3.10 or newer.")
    url = f"http://localhost:{PORT}"
    show = "--no-browser" not in sys.argv
    if engine.already_running(url):
        if running_build(url) == BUILD:
            engine.say(f"Content Studio is already running at {url}")
            if show:
                engine.open_app_window(url)
            return
        engine.say("An older copy is running - replacing it with this one.")
        replace_old(url)
    server = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    SERVER[0] = server
    engine.say(f"Content Studio running at {url}")
    if show:
        threading.Timer(0.4, lambda: engine.open_app_window(url)).start()
    if "--stay" not in sys.argv and show:
        threading.Thread(target=PRESENCE.watch, args=(server,), daemon=True).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    try:
        main()
    except Exception:  # noqa: BLE001 - pythonw hides errors, so keep a log
        import traceback
        (ROOT / "content-studio-error.log").write_text(traceback.format_exc(), encoding="utf-8")
        raise
