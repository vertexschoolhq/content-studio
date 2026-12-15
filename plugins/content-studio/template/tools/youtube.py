"""YouTube through yt-dlp: search, caption "moments", and clipping just the seconds you need."""

import concurrent.futures as cf
import json
import os
import re
import shutil
import subprocess
import threading
import time
import uuid
from pathlib import Path

import engine
from engine import ApiError

CACHE = engine.ROOT / "cache"
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
FORMAT = "bv*[height<=1080][vcodec^=avc1]+ba[ext=m4a]/bv*[height<=1080]+ba/b[height<=1080]/b"
MAX_FULL_MINUTES = 180  # GDC talks run ~60 min (~1 GB at 1080p); cached, so later clips are instant

STOP = set("""a an and are as at be but by for from has have how i in into is it its of on or so
that the their them then there these they this to was were what when where which who why will
with you your game games video does did do using use used made make making""".split())


def ytdlp_path():
    found = shutil.which("yt-dlp")
    if found:
        return found
    winget = Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft" / "WinGet" / "Packages"
    hits = sorted(winget.glob("yt-dlp*/yt-dlp.exe")) if winget.exists() else []
    return str(hits[-1]) if hits else None


def run(args, timeout=60):
    exe = ytdlp_path()
    if not exe:
        raise ApiError("YouTube needs yt-dlp. Install it with: winget install yt-dlp.yt-dlp")
    try:
        r = subprocess.run([exe, "--no-warnings", *args], capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=timeout, creationflags=NO_WINDOW)
    except subprocess.TimeoutExpired:
        raise ApiError("YouTube took too long to answer. Try again.")
    if r.returncode:
        raise ApiError("yt-dlp: " + (r.stderr.strip().splitlines() or ["failed"])[-1][:200])
    return r.stdout


# ---------------------------------------------------------------- search ---

def search(q, n=12):
    data = json.loads(run([f"ytsearch{n}:{q}", "--flat-playlist", "-J"], timeout=60) or "{}")
    out = []
    for e in data.get("entries") or []:
        if not e or not e.get("id") or e.get("ie_key", "Youtube") != "Youtube":
            continue
        out.append({"id": e["id"], "title": e.get("title") or "", "channel": e.get("channel") or "",
                    "duration": e.get("duration") or 0, "views": e.get("view_count") or 0,
                    "url": f"https://www.youtube.com/watch?v={e['id']}",
                    "thumb": f"https://i.ytimg.com/vi/{e['id']}/hqdefault.jpg"})
    return out


def search_many(queries, n=10):
    """Several searches at once, merged, first query's results first, no duplicates."""
    seen, out, errors = set(), [], []

    def one(q):
        try:
            return search(q, n)
        except ApiError as e:
            errors.append(str(e))
            return []

    with cf.ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(one, queries))
    if errors and not any(results):  # e.g. yt-dlp missing or outdated: say so, don't show "nothing"
        raise ApiError(errors[0] + " (if this keeps happening: winget upgrade yt-dlp.yt-dlp)")
    for res in results:
        for v in res:
            if v["id"] not in seen:
                seen.add(v["id"])
                out.append(v)
    return out


# -------------------------------------------------------------- captions ---

def captions(vid):
    """[(seconds, text), ...] from the video's English captions (auto or uploaded). Cached."""
    folder = CACHE / "subs"
    folder.mkdir(parents=True, exist_ok=True)
    files = sorted(folder.glob(f"{vid}.*.json3"))
    if not files:
        run([f"https://www.youtube.com/watch?v={vid}", "--skip-download", "--write-subs",
             "--write-auto-subs", "--sub-langs", "en.*,en", "--sub-format", "json3",
             "-o", str(folder / "%(id)s.%(ext)s")], timeout=60)
        files = sorted(folder.glob(f"{vid}.*.json3"))
        if not files:
            (folder / f"{vid}.none.json3").write_text("{}", encoding="utf-8")
            return []
    best = next((f for f in files if f.name == f"{vid}.en.json3"), files[0])
    try:
        data = json.loads(best.read_text(encoding="utf-8") or "{}")
    except (json.JSONDecodeError, UnicodeDecodeError):
        best.unlink(missing_ok=True)  # half-written cache file: fetch again next time
        return []
    lines = []
    for ev in data.get("events") or []:
        text = "".join(s.get("utf8", "") for s in ev.get("segs") or []).replace("\n", " ").strip()
        if text:
            lines.append((ev.get("tStartMs", 0) / 1000, text))
    return lines


def terms_of(q):
    words = re.findall(r"[a-z0-9]+", (q or "").lower())
    return sorted({w for w in words if len(w) > 2 and w not in STOP})


def _hits(text, terms):
    text = text.lower()
    # match word starts, so "interior" also finds "interiors"
    return {t for t in terms if re.search(r"\b" + re.escape(t[:max(4, len(t) - 2)]), text)}


def moments(lines, terms, window=14, top=4):
    """Best stretches of the video where the search words are spoken."""
    if not lines or not terms:
        return []
    need = min(2, len(terms))  # one common word ("fake") alone matched unrelated videos
    scored = []
    for i, (t, _) in enumerate(lines):
        chunk = [x for x in lines[i:i + 40] if x[0] < t + window]
        text = " ".join(x[1] for x in chunk)
        hit = _hits(text, terms)
        if len(hit) >= need:
            low = text.lower()
            count = sum(len(re.findall(r"\b" + re.escape(h[:5]), low)) for h in hit)
            scored.append((len(hit) * 3 + count, t, text, hit))
    scored.sort(key=lambda s: -s[0])
    picked = []
    for score, t, text, hit in scored:
        if all(abs(t - p["t"]) > 25 for p in picked):
            picked.append({"t": round(t, 1), "text": text[:260], "score": score, "hits": sorted(hit)})
        if len(picked) == top:
            break
    return sorted(picked, key=lambda p: p["t"])


def with_moments(videos, q, limit=10):
    """Adds caption moments to the first `limit` videos, then puts the best-talking ones first."""
    terms = terms_of(q)

    def one(v):
        try:
            v["moments"] = moments(captions(v["id"]), terms)
        except ApiError as e:
            v["moments"], v["caption_error"] = [], str(e)
        v["best"] = max((m["score"] for m in v["moments"]), default=0)
        return v

    head, tail = videos[:limit], videos[limit:]
    with cf.ThreadPoolExecutor(max_workers=6) as pool:
        head = list(pool.map(one, head))
    head.sort(key=lambda v: -v["best"])
    return {"terms": terms, "videos": head + tail}


# ------------------------------------------------------------------ clips ---

JOBS = {}
_jobs_lock = threading.Lock()


def job_update(jid, **kw):
    with _jobs_lock:
        JOBS[jid].update(kw)


def start_task(label, work):
    """Any long job (timing, rendering) in the background, shown in the same jobs panel.
    `work(say)` gets a callback for progress messages."""
    jid = uuid.uuid4().hex[:8]
    with _jobs_lock:
        JOBS[jid] = {"id": jid, "state": "working", "msg": "Starting", "file": label,
                     "started": time.time()}

    def run_it():
        try:
            done_msg = work(lambda m: job_update(jid, msg=str(m)[:300]))
            job_update(jid, state="done", msg=done_msg or "Done")
        except Exception as e:  # noqa: BLE001 - shown on the page
            job_update(jid, state="error", msg=str(e)[:300])

    threading.Thread(target=run_it, daemon=True).start()
    return jid


def start_clip(vid, start, end, folder, name, on_done):
    """Runs in the background; the page polls /api/jobs for progress."""
    jid = uuid.uuid4().hex[:8]
    with _jobs_lock:
        JOBS[jid] = {"id": jid, "state": "working", "msg": "Starting", "file": name,
                     "started": time.time()}
    threading.Thread(target=_clip, args=(jid, vid, start, end, folder, name, on_done),
                     daemon=True).start()
    return jid


def _clip(jid, vid, start, end, folder, name, on_done):
    try:
        info, out = cut(vid, start, end, Path(folder) / name, lambda m: job_update(jid, msg=m))
        on_done(info, out)
        job_update(jid, state="done", msg=f"Saved {name}")
    except Exception as e:  # noqa: BLE001 - shown on the page
        job_update(jid, state="error", msg=str(e)[:300])


def cut(vid, start, end, out, say=lambda m: None, speed=1.0):
    """Save seconds start-end of a YouTube video to `out` (1080p h264). Returns (info, out).
    Used by the Clip button (in a job) and by the Autopilot (in its own job). speed > 1 plays the
    stretch faster (a pan or reveal that must finish inside a shorter line); its audio is dropped."""
    start, end = max(0.0, float(start)), float(end)
    if end - start < 1 or end - start > 180:
        raise ApiError("Clips must be 1 second to 3 minutes long.")
    ff = engine.ffmpeg_path()
    if not ff:
        raise ApiError("Clipping needs ffmpeg: winget install Gyan.FFmpeg")
    info = video_info(vid)
    duration = info.get("duration") or 0
    if duration > MAX_FULL_MINUTES * 60:
        raise ApiError(f"Videos over {MAX_FULL_MINUTES // 60} hours aren't supported.")
    if duration:
        if start >= duration - 0.5:
            raise ApiError(f"The video is only {int(duration // 60)}:{int(duration % 60):02d} long.")
        end = min(end, duration)
    # Whole video then a local cut: ~7 s for 130 MB, where a YouTube section download took 5+ min.
    src = full_video(vid, say)
    say("Cutting the clip")
    out = Path(out)
    fast = ["-vf", f"setpts=PTS/{speed:.3f}", "-an"] if speed > 1.01 else ["-c:a", "aac", "-b:a", "192k"]
    r = subprocess.run([ff, "-nostdin", "-v", "error", "-ss", f"{start:.2f}", "-t", f"{end - start:.2f}",
                        "-i", str(src), *fast, "-c:v", "libx264", "-preset", "veryfast",
                        "-crf", "18", "-movflags", "+faststart",
                        "-y", str(out)], capture_output=True, timeout=600, creationflags=NO_WINDOW)
    if r.returncode or not out.exists():
        raise ApiError("ffmpeg couldn't cut the clip: " + r.stderr.decode("utf-8", "replace")[-160:])
    return info, out


_download_locks = {}


def video_info(vid):
    """id/title/channel/duration, cached next to the video. Cutting a video that's already downloaded
    needs no network (YouTube sometimes answers metadata calls with a bot check)."""
    folder = CACHE / "video"
    folder.mkdir(parents=True, exist_ok=True)
    saved = folder / f"{vid}.info.json"
    if saved.exists():
        try:
            return json.loads(saved.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            saved.unlink(missing_ok=True)
    try:
        full = json.loads(run([f"https://www.youtube.com/watch?v={vid}", "-J", "--skip-download"], timeout=60))
    except ApiError:
        have = folder / f"{vid}.mp4"
        if not have.exists():
            raise
        ff = engine.ffmpeg_path()
        probe = Path(ff).with_name("ffprobe" + Path(ff).suffix) if ff else "ffprobe"
        r = subprocess.run([str(probe), "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0",
                            str(have)], capture_output=True, text=True, timeout=30, creationflags=NO_WINDOW)
        try:
            return {"id": vid, "duration": float(r.stdout.strip() or 0)}
        except ValueError:
            return {"id": vid}
    info = {k: full.get(k) for k in ("id", "title", "channel", "uploader", "duration", "webpage_url")}
    saved.write_text(json.dumps(info), encoding="utf-8")
    return info


MAX_FULL_SECS = 20 * 60  # the creator: ~10 min of gameplay is plenty; never multi-hour downloads
# The studio's talk is the exception (the creator, 2026-11-06): Claude watches it, and its demos get clipped, so
# talkscan downloads it whole once (up to 3 h). Gameplay and everything else keeps the 20-minute limit.
MAX_TALK_SECS = MAX_FULL_MINUTES * 60


def full_video(vid, say=lambda m: None, max_secs=MAX_FULL_SECS):
    folder = CACHE / "video"
    folder.mkdir(parents=True, exist_ok=True)
    have = folder / f"{vid}.mp4"
    with _jobs_lock:
        lock = _download_locks.setdefault(vid, threading.Lock())
    if lock.locked():
        say("Waiting for the same video's download to finish")
    with lock:  # two Clip clicks on one video share a single download
        if have.exists():
            return have
        # Never pull a whole multi-hour video just to scan it: a 16 h "FULL GAME" walkthrough reached 6 GB before
        # it was stopped (God of War Wind v3). Longer videos are skipped; the caller tries its next source.
        out = run([f"https://www.youtube.com/watch?v={vid}", "--skip-download", "--print", "duration"], timeout=60)
        try:
            dur = float((out or "").strip().splitlines()[-1])
        except (ValueError, IndexError):
            dur = 0
        if dur > max_secs:
            raise ApiError(f"That video is {dur / 3600:.1f} h long; too big to download whole (limit "
                           f"{max_secs // 60} min).")
        say("Downloading the video (first clip from it only)")
        run([f"https://www.youtube.com/watch?v={vid}", "-f", FORMAT, "-N", "8",
             "--merge-output-format", "mp4", "-o", str(folder / "%(id)s.%(ext)s"), "--no-progress"],
            timeout=1800)
        if not have.exists():
            raise ApiError("The download finished but no video file appeared.")
        return have
