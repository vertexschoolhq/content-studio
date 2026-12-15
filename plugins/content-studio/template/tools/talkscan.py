"""Talk scan: look at the studio's talk once, not just read its captions.

Caption search only finds a demo when the speaker happens to say the right words. God of War Wind's best footage
(the wind vectors drawn around Kratos, 20:27-22:09 of the GDC talk) was never picked, because look.scan() only runs
after a shot fails its check. So once per talk, before shots are picked:
- frames():  one frame every ~15 s across the whole talk, the full 16:9 frame (slides must be recognisable).
             From the cached video if the app already has it, otherwise from YouTube's own storyboard thumbnails
             (a few MB of JPEG sheets, no video download, so the 20-minute download limit is never touched).
- scan():    the numbered sheets go to Claude as image blocks (~1.5K tokens a sheet, ~10-20K a talk); it tags the
             stretches that SHOW the system running (debug views, in-engine demos, gameplay), not slides or the
             speaker. The result is cached in cache/scan/<id>.json, so every later reel or Revise on the same
             talk gets it free.
- refs():    those stretches as D# candidates that Autopilot and Revise list first for any line about how a
             system or technique works, ahead of talk moments, slide cards and diagrams.
"""

import json
import tempfile
import urllib.request
from collections import Counter
from datetime import datetime
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

import look
import youtube

STEP = 15.0            # seconds between frames: ~240 frames for an hour-long talk
COLS, ROWS = 6, 5      # cells per sheet
CELL = (240, 135)      # full 16:9 frame per cell
SCAN_DIR = youtube.CACHE / "scan"
FONT = Path(r"C:\Windows\Fonts\arialbd.ttf")

# Words speakers use while a system is on screen (God of War Wind: "visualize", "draw", "vectors", "debug").
# Added to every AAA run's caption search; free, and it pulls those stretches into the topic moments.
DEMO_WORDS = "debug visualization vectors draw"

SYSTEM = """You look through a game studio's conference talk or dev diary for the editor of a vertical Instagram
Reel. You get sheets of numbered frames, one every ~15 seconds across the whole video, each the full frame.
Tag the stretches where the screen SHOWS something running, which is the footage a reel wants:
- "debug": a debug or visualisation view of a system in the game or engine (arrows, vectors, grids, wireframes,
  heatmaps, colour-coded overlays, volumes or paths drawn over the scene)
- "demo": the game or engine running to demonstrate a feature (before/after toggles, in-engine captures,
  a side-by-side of the effect on and off)
- "tool": a live screen recording of an art or dev tool being used in real time: ZBrush, Substance, Maya,
  Photoshop or an engine editor fills the frame while someone sculpts, paints or changes settings. A screenshot
  of a tool placed on a slide is not this.
- "gameplay": plain gameplay or trailer footage of the game
Do not tag slides of text, bullet points, charts or code, title cards, logos, the speaker, the stage or the
audience. A frame where a video or screenshot sits inside a slide with a title bar counts only if the picture
is most of the frame; say so with "framed": true.
Merge consecutive cells that show the same thing. Put the stretches that best show the reel's topic first.
Reply with JSON only:
{"moments": [{"cells": [first, last], "kind": "debug|demo|tool|gameplay", "shows": "<what is on screen, under 12 words>",
"framed": false}]}  (an empty list if the talk is all slides)"""


def _font(size):
    try:
        return ImageFont.truetype(str(FONT), size)
    except OSError:
        return ImageFont.load_default()


def _from_file(path, dur, folder):
    """Frames from a cached video: one input-seek per frame (fast; no decode of the whole file)."""
    out = []
    t = 2.0
    while t < dur - 1:
        f = folder / f"f{len(out):04d}.jpg"
        if look._ff(["-ss", f"{t:.1f}", "-i", str(path), "-frames:v", "1", "-vf", f"scale={CELL[0]}:-2",
                     "-q:v", "4", "-y", str(f)], timeout=60) and f.exists():
            out.append((t, Image.open(f).convert("RGB")))
        t += STEP
    return out


def _from_storyboard(vid, folder):
    """Frames from YouTube's storyboard sheets (the hover-preview thumbnails): no video download."""
    info = json.loads(youtube.run(["-J", f"https://www.youtube.com/watch?v={vid}"], timeout=90))
    boards = [f for f in info.get("formats") or [] if str(f.get("format_id", "")).startswith("sb")
              and f.get("fragments") and f.get("fps")]
    if not boards:
        return [], info.get("duration") or 0
    sb = max(boards, key=lambda f: f.get("width") or 0)
    w, h, cols, rows, fps = sb["width"], sb["height"], sb.get("columns") or 1, sb.get("rows") or 1, sb["fps"]
    per = cols * rows
    tiles = []  # (seconds, image) for every thumbnail
    for s, frag in enumerate(sb["fragments"]):
        url = frag.get("url") or (sb.get("fragment_base_url", "") + frag.get("path", ""))
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        p = folder / f"sb{s:03d}.jpg"
        p.write_bytes(urllib.request.urlopen(req, timeout=30).read())
        sheet = Image.open(p).convert("RGB")
        for j in range(per):
            x, y = (j % cols) * w, (j // cols) * h
            if y + h > sheet.height or x + w > sheet.width:
                break
            tiles.append(((s * per + j) / fps, sheet.crop((x, y, x + w, y + h))))
    dur = info.get("duration") or (tiles[-1][0] if tiles else 0)
    tiles = [tl for tl in tiles if tl[0] < dur]
    # Thin to ~one every STEP seconds (storyboards are often one every 2-10 s).
    out, next_t = [], 0.0
    for t, im in tiles:
        if t >= next_t:
            out.append((t, im.resize(CELL)))
            next_t = t + STEP
    return out, dur


def frames(vid, folder, say=lambda m: None):
    """[(seconds, PIL image)] across the whole talk, plus where they came from. The talk is downloaded whole
    (once, cached; the 20-minute limit doesn't apply to the studio's talk) so Claude watches the real video and
    its demos can be clipped. If the download fails, YouTube's storyboard thumbnails stand in."""
    try:
        have = youtube.full_video(vid, say, max_secs=youtube.MAX_TALK_SECS)
        dur = look.duration(have)
        if dur:
            return _from_file(have, dur, folder), "the video"
    except Exception as e:  # noqa: BLE001 - fall back to thumbnails rather than skip the scan
        say(f"Couldn't download the talk ({str(e)[:60]}); watching YouTube's preview frames instead")
    got, _ = _from_storyboard(vid, folder)
    return got, "YouTube storyboard"


def sheets(frames_, folder):
    """Numbered contact sheets, COLS x ROWS cells each; cell n is frames_[n - 1]."""
    per, font, out = COLS * ROWS, _font(22), []
    for k in range(0, len(frames_), per):
        chunk = frames_[k:k + per]
        rows = (len(chunk) + COLS - 1) // COLS
        sheet = Image.new("RGB", (COLS * (CELL[0] + 4) + 4, rows * (CELL[1] + 4) + 4), "white")
        d = ImageDraw.Draw(sheet)
        for j, (_, im) in enumerate(chunk):
            x, y = 4 + (j % COLS) * (CELL[0] + 4), 4 + (j // COLS) * (CELL[1] + 4)
            sheet.paste(im.resize(CELL), (x, y))
            label = str(k + j + 1)
            box = d.textbbox((x + 4, y + 4), label, font=font)
            d.rectangle((box[0] - 3, box[1] - 3, box[2] + 3, box[3] + 3), fill="black")
            d.text((x + 4, y + 4), label, font=font, fill="yellow")
        p = folder / f"sheet_{len(out) + 1:02d}.jpg"
        sheet.save(p, quality=85)
        out.append(p)
    return out


def cached(vid):
    p = SCAN_DIR / f"{vid}.json"
    try:
        return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None
    except (OSError, json.JSONDecodeError):
        return None


def scan(ctx, vid, topic, say=lambda m: None, force=False):
    """Tag the moments of talk `vid` that show something running. Cached per talk (force=True watches it
    again); a failed scan returns None and never blocks a reel (shots are then picked from captions as before).
    Each tagged stretch keeps one picture (cache/scan/<id>/D<n>.jpg) so the page can show what Claude saw."""
    hit = None if force else cached(vid)
    if hit is not None:
        return hit
    pics_dir = SCAN_DIR / vid
    try:
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            say("Watching the studio's talk for demo footage (once per talk, ~1-3 min)")
            fr, source = frames(vid, d, say)
            if len(fr) < 4:
                return None
            times = [t for t, _ in fr]
            pics = sheets(fr, d)
            say(f"Claude is looking at {len(fr)} frames of the talk")
            prompt = (f"The reel is about {topic}.\n{len(fr)} cells across {len(pics)} sheets, numbered in order; "
                      f"cell n is at {', '.join(f'{n}={int(t // 60)}:{int(t % 60):02d}' for n, t in list(enumerate(times, 1))[::10])}"
                      f" (one every ~{STEP:.0f} s).")
            meta = {}
            v = ctx.look_meta(SYSTEM, prompt, pics, 300, meta)
            moments = []
            for m in v.get("moments") or []:
                try:
                    a, b = int(m["cells"][0]), int(m["cells"][-1])
                except (KeyError, TypeError, ValueError, IndexError):
                    continue
                if not 1 <= a <= b <= len(times):
                    continue
                t1 = times[b] if b < len(times) else times[-1] + STEP
                pics_dir.mkdir(parents=True, exist_ok=True)
                name = f"D{len(moments) + 1}.jpg"
                fr[(a + b) // 2 - 1][1].save(pics_dir / name, quality=85)  # the middle of the stretch
                moments.append({"t": round(times[a - 1], 1), "end": round(t1, 1),
                                "kind": str(m.get("kind") or "demo")[:10], "shows": str(m.get("shows") or "")[:100],
                                "framed": m.get("framed") is True, "pic": name})
    except Exception as e:  # noqa: BLE001 - a scan that can't run never stops a reel
        say(f"Talk scan skipped: {str(e)[:80]}")
        return None
    usage = meta.get("usage") or {}
    out = {"vid": vid, "topic": topic, "source": source, "frames": len(fr), "sheets": len(pics),
           "moments": moments, "at": datetime.now().isoformat(timespec="seconds"),
           "tokens": {k: usage.get(k) for k in ("input_tokens", "output_tokens", "cache_creation_input_tokens",
                                                "cache_read_input_tokens") if usage.get(k) is not None}}
    SCAN_DIR.mkdir(parents=True, exist_ok=True)
    (SCAN_DIR / f"{vid}.json").write_text(json.dumps(out, indent=1), encoding="utf-8")
    say(f"Talk scan: {len(moments)} demo stretches tagged")
    return out


def pick_talk(ys):
    """The studio's talk: the video behind most of the topic moments (Y#), which is where the facts come from."""
    counts = Counter(y["vid"] for y in ys)
    if not counts:
        return None
    vid = counts.most_common(1)[0][0]
    return next(y for y in ys if y["vid"] == vid)


def refs(result, talk):
    """D# candidates for the editor, in the scan's order (best first)."""
    out = []
    for m in (result or {}).get("moments") or []:
        fast = f", plays {m['speed']:.0f}x as a timelapse" if m.get("speed") else ""
        out.append({"ref": f"D{len(out) + 1}", "vid": talk["vid"], "title": talk["title"], "channel": talk["channel"],
                    "t": m["t"], "end": m["end"], "kind": m["kind"], "shows": m["shows"], "pic": m.get("pic", ""),
                    **({"speed": m["speed"]} if m.get("speed") else {}),
                    "text": f"[{m['kind'].upper()}{', inside a slide' if m.get('framed') else ''}{fast}] {m['shows']} "
                            f"({int(m['t'] // 60)}:{int(m['t'] % 60):02d}-{int(m['end'] // 60)}:{int(m['end'] % 60):02d})"})
    return out[:12]


def moving_only(result, vid):
    """Drop tagged stretches that are mostly frozen in the downloaded talk: held screenshots and slideshows
    aren't demos (Firewatch Fog: "colours changing on the fly" at 10:32 was one still). ffmpeg only, no tokens.
    A live tool recording (kind "tool") is the exception: a brush stroke changes a few pixels, so sculpting reads
    as frozen at normal speed (Marcin Klicki's ZBrush talk: all 11 finds dropped). It is measured played at
    look.TIMELAPSE instead and kept with that speed, starting at its busiest minute; the shot is then cut as a
    timelapse. Slides never get this: a frozen slide beside a moving webcam stays a still (EDITING.md, Kratos)."""
    have = youtube.CACHE / "video" / f"{vid}.mp4"
    if not result or not have.exists():
        return result
    keep = []
    for m in result.get("moments") or []:
        share = look.frozen_share(have, m["t"], min(60.0, max(2.0, m["end"] - m["t"])))
        if share <= look.FROZEN_MAX:
            t = look.first_motion(have, m["t"], max(2.0, m["end"] - m["t"]))
            keep.append({**m, "t": t if t < m["end"] - 1 else m["t"], "frozen": share})
        elif m.get("kind") == "tool":
            best = _timelapse_start(have, m["t"], m["end"])
            if best:
                keep.append({**m, "t": best[0], "frozen": best[1], "speed": look.TIMELAPSE})
    return {**result, "moments": keep}


def _timelapse_start(have, t, end, chunk=60.0, most=12):
    """(start, frozen share) of the minute of a live tool recording that moves most when played at
    look.TIMELAPSE, or None if even that minute is a still."""
    length = max(2.0, end - t)
    chunk = min(chunk, length)
    n = max(1, min(most, int(length // chunk)))
    starts = [t + k * (length - chunk) / (n - 1) for k in range(n)] if n > 1 else [t]
    share, start = min((look.frozen_share(have, s, chunk, speed=look.TIMELAPSE), s) for s in starts)
    return (round(start, 1), share) if share <= look.FROZEN_MAX else None


def demo_moments(ctx, ys, topic, say=lambda m: None, force=False):
    """Scan the studio's talk (cached after the first time) and return its D# candidates that really move."""
    talk = pick_talk(ys)
    if not talk:
        return []
    return refs(moving_only(scan(ctx, talk["vid"], topic, say, force), talk["vid"]), talk)


def shown(ds):
    """What the Autopilot page lists under "What Claude saw in the talk"."""
    return [{k: d.get(k) for k in ("ref", "vid", "t", "end", "kind", "shows", "pic", "text", "speed")
             if k != "speed" or d.get(k)} for d in ds]


def watch_reel(ctx, home, say, force=True):
    """The "Watch the talk" button: scan an existing reel's talk and put what Claude saw on its Autopilot page.
    It changes no shot; the creator uses a find through Revise ("beat 6: use D1, the wind vectors at 19:17")."""
    import autopilot  # here, not at the top: autopilot imports this module
    st = autopilot.load_state(home) or {}
    p = st.get("params") or {}
    ys = st.get("sources") or []
    if not ys:
        raise youtube.ApiError("This reel has no talk sources yet (Autopilot hasn't researched it).")
    subject = p.get("game") or p.get("tool") or home.name
    ds = demo_moments(ctx, ys, f"{subject}: {p.get('feature', '')}", say, force)
    st = autopilot.load_state(home) or st  # re-read: don't overwrite anything written meanwhile
    st["demo_moments"] = shown(ds)
    autopilot.state_path(home).write_text(json.dumps(st, indent=1), encoding="utf-8")
    return f"Watched the talk: {len(ds)} demo stretches"


LISTING_HEAD = ("Demo moments from the studio's talk (the screen SHOWS the system running; for any line about how a "
                "system or technique works, pick one of these first, ahead of Y#/B#x talk moments, slide cards and "
                "diagrams; use \"clip\" with the D# ref):")


def listing(ds):
    return (LISTING_HEAD + "\n" + "\n".join(f"{x['ref']}: {x['channel']} - {x['title'][:60]} @ {x['t']:.0f}s: {x['text']}"
                                            for x in ds) + "\n\n") if ds else ""


def also_with_demo(also):
    """'Also listen for' plus the demo words, for the caption search of an AAA run (the creator's own words stay first)."""
    have = set(youtube.terms_of(also))
    extra = [w for w in DEMO_WORDS.split() if w not in have]
    return " ".join([also.strip(), *extra]).strip()
