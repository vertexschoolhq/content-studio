"""Storyboard: script beats + saved footage -> a preview plan -> a rendered reel.

The reel's storyboard lives in <Reel>/footage/storyboard.json. Rendering stages the used
files and the VO into the Remotion repo's public/<slug>/, writes src/<slug>/script.txt,
runs the repo's own `npm run transcribe` + `npm run measure` (word timing from the VO),
then renders the reusable `Storyboard` composition with public/<slug>/storyboard.json as
props. the creator writes the script; the app only checks it against src/reel-kit/VOICE.md.
"""

import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
from datetime import datetime
from pathlib import Path

import engine
from engine import ApiError

FPS = 60
TAIL = 60                  # silent hold on the end card after the VO (reel-kit TAIL_FRAMES)
EST_WORD = 18              # preview estimate before a VO is timed: ~3.3 words/second
EST_PAUSE = 12             # extra frames after a sentence ends
MEDIA_EXT = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".avif", ".mp4", ".webm", ".mov"}
VIDEO_EXT = {".mp4", ".webm", ".mov"}
AUDIO_EXT = {".mp3", ".wav", ".m4a", ".aac", ".flac", ".ogg"}
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
BEAT_PROMPT_KEYS = ("treatment", "prompt", "mode", "search", "game", "tool", "keys")
TREATMENTS = {  # the visual vocabulary of the reels already built in the Remotion repo
    "window": "footage in a box under a headline",
    "pop-cards": "1-3 pictures or clips arriving as cards over the footage, each with a label, e.g. BEFORE / AFTER",
    "diagram": "a picture shown whole in a card: a chart, a breakdown sheet, a reference",
    "screen": "a screen recording, cropped close to where the action is",
    "counter": "a number or timer on screen, the same treatment across a contrast",
    "title": "a line on its own as the beat's picture",
    "end-card": "the call to action end card",
}


def norm(w):
    return re.sub(r"[^a-z0-9]", "", (w or "").lower())


def slug(reel):
    s = re.sub(r"[^a-z0-9]+", "-", reel.lower()).strip("-")
    return (s or "reel")[:48]


# ------------------------------------------------------------------ data ---

def path_for(reel_folder):
    return reel_folder / "footage" / "storyboard.json"


def footage(reel_folder):
    """Saved files with what credits.csv knows about them."""
    folder = reel_folder / "footage"
    credits = {}
    if (folder / "credits.csv").exists():
        import csv
        with (folder / "credits.csv").open(encoding="utf-8", newline="") as f:
            for r in csv.DictReader(f):
                if r.get("file"):
                    credits[r["file"]] = r
    out = []
    for p in sorted(folder.glob("*")) if folder.exists() else []:
        if p.suffix.lower() not in MEDIA_EXT:
            continue
        c = credits.get(p.name, {})
        m = re.match(r"beat(\d+)_", p.name)
        out.append({"file": p.name, "kind": "video" if p.suffix.lower() in VIDEO_EXT else "image",
                    "beat": int(m.group(1)) if m else 0, "title": c.get("title") or "",
                    "credit": c.get("credit_line") or "", "rights": (c.get("rights") or "").split(" - ")[0]})
    return out


def split_beats(script):
    """One beat per sentence (or line). Words are whitespace tokens, exactly as `measure` splits."""
    parts = []
    for line in (script or "").splitlines():
        parts += [s for s in re.split(r"(?<=[.!?])\s+", line.strip()) if s.strip()]
    return parts


def load(reel_folder):
    p = path_for(reel_folder)
    if p.exists():
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            pass
    return {"script": "", "look": "fullframe", "beats": [], "headline": [],
            "flip": {"struck": "", "word": ""}, "keyword": "", "freebie": "Free PDF guide",
            "vo": None, "vo_placeholder": False, "timing": None, "render": None}


# Written only by the server (VO upload, timing and render jobs), never taken from the page:
# a page holding an older copy must not wipe a fresh timing, and paths here reach the disk
# and the render command line.
SERVER_FIELDS = ("vo", "vo_placeholder", "timing", "render", "versions")


def save(reel_folder, story, trusted=False):
    p = path_for(reel_folder)
    p.parent.mkdir(parents=True, exist_ok=True)
    if not trusted:
        disk = load(reel_folder)
        story = {**story, **{k: disk.get(k) for k in SERVER_FIELDS},
                 "seen": sorted(set(story.get("seen") or []) | set(disk.get("seen") or []))}
    clean = {
        "script": str(story.get("script", ""))[:20000],
        "look": "window" if story.get("look") == "window" else "fullframe",
        "beats": [{"text": str(b.get("text", ""))[:2000],
                   **{k: str(b.get(k) or "")[:400] for k in BEAT_PROMPT_KEYS},
                   # compare: two pop-up cards; stack: two images filling the top and bottom halves (TLOU v2 note);
                   # videocard: a moving clip shown whole inside a pop-up card (a 16:9 screen recording, uncropped)
                   "layout": b.get("layout") if b.get("layout") in ("compare", "stack", "videocard", "videofill") else "",
                   # an artist credit drawn as a motion graphic over the beat ("Jared Sobotta | Naughty Dog")
                   "credit": str(b.get("credit") or "")[:80],
                   "shots": [{"file": Path(str(s.get("file", ""))).name,
                              "in": max(0.0, _num(s.get("in"))),
                              "label": str(s.get("label") or "")[:24],
                              "out": (_num(s["out"]) if s.get("out") not in (None, "") else None)}
                             for s in b.get("shots") or [] if isinstance(s, dict) and s.get("file")]}
                  for b in story.get("beats") or [] if isinstance(b, dict)],
        "headline": [{"text": str(h.get("text", ""))[:80], "word": str(h.get("word", ""))[:40]}
                     for h in story.get("headline") or [] if isinstance(h, dict) and h.get("text")][:3],
        "flip": {"struck": str(_d(story.get("flip")).get("struck", ""))[:30],
                 "word": str(_d(story.get("flip")).get("word", ""))[:40]},
        "keyword": re.sub(r"[^A-Za-z0-9]", "", str(story.get("keyword", "")))[:20].upper(),
        # Gameplay under every pop-up card (full-frame look), so stills never sit on a dead frame.
        "bed": ({"file": Path(str(_d(story.get("bed")).get("file"))).name, "in": max(0.0, _num(_d(story.get("bed")).get("in")))}
                if _d(story.get("bed")).get("file") else None),
        "freebie": str(story.get("freebie") or "Free PDF guide")[:40],
        # the creator picks the end card: "none" (gameplay runs to the end), "keyword" (the COMMENT card),
        # or an image file in the Remotion repo's public/. Autopilot always leaves it "none".
        "end_card": end_card(story),
        "seen": sorted({Path(str(f)).name for f in story.get("seen") or []})[:2000],
        "vo": story.get("vo"), "vo_placeholder": bool(story.get("vo_placeholder")),
        "timing": story.get("timing"), "render": story.get("render"),
        # Every render the creator has seen: v1 (Autopilot) and each revision. Never deleted.
        "versions": [v for v in story.get("versions") or [] if isinstance(v, dict)][-50:],
    }
    if clean["timing"] and clean["timing"].get("for") != timing_key(reel_folder, clean):
        clean["timing"] = None  # script or VO changed since it was measured
    p.write_text(json.dumps(clean, indent=1), encoding="utf-8")
    return clean


def _d(x):
    return x if isinstance(x, dict) else {}


def _num(x):
    try:
        return float(x or 0)
    except (TypeError, ValueError):
        return 0.0


def update_server_fields(reel_folder, **fields):
    """Jobs write only their own field onto the CURRENT story, so edits made while a
    1-3 minute render ran are kept."""
    story = load(reel_folder)
    story.update(fields)
    return save(reel_folder, story, trusted=True)


def resplit(reel_folder, story, script):
    """New beats from the script. An unchanged sentence keeps its shots and prompt wherever
    it moved; an edited sentence keeps the ones at its position. Only beats that never had
    anything get the footage saved as beatN_."""
    old = story.get("beats") or []
    by_text = {b["text"]: b for b in old}
    new_texts = split_beats(script)
    files = footage(reel_folder)
    beats = []
    for i, text in enumerate(new_texts):
        keep = by_text.get(text)
        if keep is None and i < len(old) and old[i]["text"] not in new_texts:
            keep = old[i]
        keep = keep or {}
        shots = keep["shots"] if "shots" in keep else [
            {"file": f["file"], "in": 0, "out": None} for f in files if f["beat"] == i + 1]
        beats.append({**{k: keep.get(k, "") for k in BEAT_PROMPT_KEYS}, "text": text, "shots": shots,
                      "layout": keep.get("layout", "")})  # a compare card stays a compare
    story.update(script=script, beats=beats, seen=[f["file"] for f in files])
    return save(reel_folder, story)


def attach_new(reel_folder, story):
    """Footage saved since last time as beatN_ lands on beat N (once: removing it sticks)."""
    seen, changed = set(story.get("seen") or []), False
    beats = story.get("beats") or []
    for f in footage(reel_folder):
        if f["file"] in seen:
            continue
        seen.add(f["file"])
        changed = True
        used = any(s["file"] == f["file"] for b in beats for s in b["shots"])
        if not used and 1 <= f["beat"] <= len(beats):
            beats[f["beat"] - 1]["shots"].append({"file": f["file"], "in": 0, "out": None})
    if changed:
        story["seen"] = sorted(seen)
        story = save(reel_folder, story)
    return story


def timing_key(reel_folder, story):
    vo = reel_folder / story["vo"] if story.get("vo") else None
    stamp = f"{vo.stat().st_mtime_ns}" if vo and vo.exists() else "none"
    return hashlib.sha1(f"{story.get('script', '')}|{stamp}".encode()).hexdigest()[:12]


# ------------------------------------------------------------------ plan ---

def estimated_words(script):
    words, t = [], 6
    for tok in script.split():
        words.append({"text": tok, "from": t, "to": t + EST_WORD})
        t += EST_WORD + (EST_PAUSE if re.search(r"[.!?]$", tok) else 0)
    return words, t + 12


# Image sources the reel can trust without a page check: the studio's video, stores, the creator's own frames.
TRUSTED_SOURCES = ("youtube", "steam", "creator", "gameplay", "upload", "user")


def source_audit(reel_folder, story):
    """Re-check every image placed on a beat against where it came from (credits.csv + sources.py), right
    before a render. Image-search stills that are rejected, unknown on a game reel, or have no credit record
    are taken off their beat; example-tier stills get an "EXAMPLE: " label. Returns (story, report)."""
    import csv, json as _json
    import sources, test_sources
    bad = test_sources.failures()
    if bad:  # the source check itself regressed: never render on a broken check
        raise ApiError("The source check failed its own test cases: " + "; ".join(bad)[:300])
    folder = reel_folder / "footage"
    credits = {}
    if (folder / "credits.csv").exists():
        with (folder / "credits.csv").open(encoding="utf-8", newline="") as f:
            for r in csv.DictReader(f):
                if r.get("file"):
                    credits[r["file"]] = r
    ap = folder / "autopilot.json"
    params = (_json.loads(ap.read_text(encoding="utf-8")).get("params") or {}) if ap.exists() else {}
    game = params.get("game") or ""
    subject = game or params.get("tool") or ""
    owners = ()
    if game:
        try:
            owners = tuple(engine.steam_game(game).get("owners") or ())
        except Exception:
            pass
    kinds = {f["file"]: f["kind"] for f in footage(reel_folder)}
    report, changed = [], False
    for i, b in enumerate(story.get("beats") or []):
        keep = []
        for s in b.get("shots") or []:
            if kinds.get(s["file"]) != "image":
                keep.append(s)
                continue
            row = credits.get(s["file"])
            src = (row or {}).get("source", "")
            if row is None:
                tier, why = "unknown", "no credit record: origin unknown"
            elif src in TRUSTED_SOURCES:
                tier, why = "trusted", f"{src}: studio video, store or the creator's own"
            else:
                tier, why = sources.classify({"title": row.get("title", ""), "page": row.get("page_url", ""),
                                              "media": row.get("media_url", "")}, subject, owners)
            ok = tier in ("trusted", "official", "artist", "example") or (tier == "unknown" and not game
                                                                            and row is not None)
            if ok and tier == "example" and not (s.get("label") or "").upper().startswith("EXAMPLE"):
                s = dict(s, label=("EXAMPLE: " + (s.get("label") or "")).strip()[:24].rstrip(": ") or "EXAMPLE")
                changed = True
            report.append({"beat": i + 1, "file": s["file"], "tier": tier, "why": why, "kept": ok})
            if not ok:
                import rejects
                rejects.add("pre-render source check", s["file"], f"{tier}: {why}", beat=i + 1,
                            page=(row or {}).get("page_url"))
            if ok:
                keep.append(s)
            else:
                changed = True
        if len(keep) != len(b.get("shots") or []):
            b["shots"] = keep
            if b.get("layout") == "compare" and sum(kinds.get(x["file"]) == "image" for x in keep) < 2:
                b["layout"] = ""
    (folder / "source_audit.json").write_text(_json.dumps(report, indent=1), encoding="utf-8")
    if changed:
        story = save(reel_folder, story)
    return story, report


def reused_beats(reel_folder, story):
    """Beats whose video repeats a moment another beat already uses (same source within 10 s), or open a
    trailer on its first 3 s (logos), or use a trailer a third time. EDITING.md: never reuse footage."""
    import csv
    credits = {}
    path = reel_folder / "footage" / "credits.csv"
    if path.exists():
        with path.open(encoding="utf-8", newline="") as f:
            for r in csv.DictReader(f):
                credits[r.get("file", "")] = r
    seen, out, trailer_uses = [], set(), {}
    for i, b in enumerate(story.get("beats") or []):
        for s in b.get("shots") or []:
            if Path(s["file"]).suffix.lower() not in VIDEO_EXT:
                continue
            row = credits.get(s["file"], {})
            start = _num(row.get("start")) + _num(s.get("in"))
            if row.get("source") == "steam":
                key = row.get("media_url") or row.get("title") or s["file"]
                trailer_uses[key] = trailer_uses.get(key, 0) + 1
                if start < 3 or trailer_uses[key] > 2:
                    out.add(i + 1)
            else:
                key = re.sub(r"[?&]t=\d+s?$", "", row.get("page_url") or "") or s["file"]
            if any(k == key and abs(t - start) < 10 for k, t, _ in seen):
                out.add(i + 1)
            seen.append((key, start, i + 1))
    return sorted(out)


def end_card(story):
    v = str(story.get("end_card") or "keyword").strip()
    return v if v in ("none", "keyword") else (Path(v).name or "keyword")


TEXT_STOP = set("""a an the and or but so of to in on at for with by is are was were be been it it's its they them
their this that those these as from into than then you your we our not isn't aren't don't doesn't all once same just
only every each there here what when how why who which do does did has have had can could will would also up out
""".split())


KEYS_SYSTEM = """You pick the on-screen text for a vertical Instagram Reel. Over gameplay, instead of captions, a motion
graphic shows a short phrase from each spoken line. For every line give "phrase": 1 to 4 consecutive words copied
exactly from the line (in order, no words added), the part a viewer should remember ("not an animation",
"catch the axe", "one frame late"); and "accent": the single most important word of that phrase.
Reply with JSON only: {"lines": [{"n": 1, "phrase": "...", "accent": "..."}]}"""


def text_keys(story, ask):
    """One small Claude call: the phrase + accent word each line shows as design-system text. Stored on the beat
    as "phrase|accent"; key_lines falls back to picking words itself when a beat has none."""
    beats = story.get("beats") or []
    todo = [i for i, b in enumerate(beats) if not b.get("keys")]
    if not todo:
        return story
    data = ask(KEYS_SYSTEM, "\n".join(f"{i + 1}. {beats[i]['text']}" for i in todo))
    for x in data.get("lines") or []:
        try:
            i = int(x.get("n")) - 1
        except (TypeError, ValueError):
            continue
        if 0 <= i < len(beats) and x.get("phrase"):
            beats[i]["keys"] = f"{str(x['phrase']).strip()[:60]}|{str(x.get('accent') or '').strip()[:30]}"
    return story


def key_lines(words, counts, shots, end_at, beats=()):
    """The design-system text over gameplay (EDITING.md: text over raw gameplay is a Remotion motion graphic, not
    plain captions): for each line that plays over video, up to 4 key words, built as they're spoken; the longest
    is the accent word. Cards, compares, diagrams and the title card carry their own text, so they get none."""
    if not words or len(words) != sum(counts):
        return []
    kinds = {}
    for s in shots:
        kinds.setdefault(s["beat"], s["kind"])
    out, acc = [], 0
    for i, c in enumerate(counts):
        ws, acc = words[acc:acc + c], acc + c
        if not ws or kinds.get(i + 1) != "video" or ws[0]["from"] >= end_at:
            continue
        phrase, _, accent = ((beats[i].get("keys") or "") if i < len(beats) else "").partition("|")
        want = [norm(x) for x in phrase.split() if norm(x)]
        pick = []
        for j in range(len(ws) - len(want) + 1) if want else ():
            if [norm(w["text"]) for w in ws[j:j + len(want)]] == want:
                pick = ws[j:j + len(want)]
                break
        if pick:
            key = next((w for w in pick if norm(w["text"]) == norm(accent)), max(pick, key=lambda w: len(norm(w["text"]))))
        else:  # no stored phrase (or it doesn't match the spoken words): the content words in order
            content = [w for w in ws if norm(w["text"]) not in TEXT_STOP] or ws
            pick = content[:4]
            key = max(pick, key=lambda w: len(norm(w["text"])))
        out.append({"from": ws[0]["from"], "to": min(ws[-1]["to"] + 12, end_at),
                    "words": [{"text": w["text"].strip(".,!?;:\"'"), "from": w["from"], "key": w is key} for w in pick]})
    return out


def _aspect(path):
    """Width / height of a video file (0 if it can't be read)."""
    ff = engine.ffmpeg_path()
    probe = Path(ff).with_name("ffprobe" + Path(ff).suffix) if ff else "ffprobe"
    try:
        r = subprocess.run([str(probe), "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height", "-of", "csv=p=0",
                            str(path)], capture_output=True, text=True, timeout=30, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        w, h = (int(x) for x in r.stdout.strip().split(",")[:2])
        return round(w / h, 4) if h else 0
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return 0


def plan(reel_folder, story, public_prefix=None):
    """Frame-exact layout for the preview and the render. Uses the measured VO timing when
    there is one, else an estimate. public_prefix set = paths for Remotion's staticFile."""
    script = story.get("script", "")
    timing = story.get("timing")
    if timing and timing.get("words"):
        words, vo_end = timing["words"], timing["durationInFrames"]
    else:
        words, vo_end = estimated_words(script)
    beats = story.get("beats") or []
    counts = [len(b["text"].split()) for b in beats]
    total = sum(counts)

    def word_frame(i):
        if not words:
            return 0
        if total and len(words) != total:  # shouldn't happen (same whitespace split), stay safe
            i = round(i * len(words) / total)
        return words[min(i, len(words) - 1)]["from"]

    starts, acc = [], 0
    for c in counts:
        starts.append(0 if acc == 0 else word_frame(acc))
        acc += c
    # The keyword card takes over on the CTA line ("Comment X...", "Follow us/for...",
    # "link in bio"), or after the VO. Not any sentence that happens to say "follow".
    cta = re.compile(r"^\s*(comment\b|follow (us|me|for)\b)|\blink(\s+is)?\s+in\s+(the\s+|our\s+)?bio\b", re.I)
    card = end_card(story)
    if card == "none":  # no end card: the shots run through the CTA line and the tail
        end_at = vo_end + TAIL
    else:
        end_at = starts[-1] if len(beats) > 1 and cta.search(beats[-1]["text"]) else vo_end
    files = {f["file"]: f for f in footage(reel_folder)}
    full = story.get("look") != "window"
    shots, last, quiet = [], None, []
    for i, b in enumerate(beats):
        a = starts[i]
        z = min(starts[i + 1] if i + 1 < len(beats) else end_at, end_at)
        if a >= end_at:
            break
        usable = [s for s in b.get("shots") or [] if s["file"] in files]
        path = (lambda f: f"{public_prefix}/{f}" if public_prefix else f)
        if b.get("treatment") == "drawn-diagram" and all(files[s["file"]]["kind"] == "image" for s in usable):
            # A Remotion graphic over the gameplay bed. Images on the beat become its pictures (a node graph's
            # input and output thumbnails), as src / src2.
            last = {"src": "", "file": "", "kind": "diagram", "text": b.get("prompt") or b["text"], "from": a,
                    "durationInFrames": max(1, z - a), "trimStart": 0, "beat": i + 1}
            for k, s in enumerate(usable[:2]):
                last.update({("src", "src2")[k]: path(s["file"]), ("file", "file2")[k]: s["file"]})
            shots.append(last)
            continue
        if not usable and b.get("treatment") == "title":  # the title card: the line on black
            quiet.append((a, z))
            if last and last["kind"] == "text" and last["from"] + last["durationInFrames"] >= a:
                # Back-to-back lines share one card, the second in orange (as on the Black Flag reel).
                last["text"] += f" *{b['text']}*"
                last["durationInFrames"] = z - last["from"]
                continue
            last = {"src": "", "file": "", "kind": "text", "text": b["text"], "from": a,
                    "durationInFrames": max(1, z - a), "trimStart": 0, "beat": i + 1}
            shots.append(last)
            continue
        if not usable:
            if last:  # an empty beat holds the previous shot
                last["durationInFrames"] = z - last["from"]
            continue
        images = [s for s in usable if files[s["file"]]["kind"] == "image"]
        if full and b.get("layout") in ("compare", "stack") and len(images) >= 2:
            # Two cards at once, e.g. THE LOOK over THE BUILD; or two images stacked, each filling half the frame.
            a1, a2 = images[0], images[1]
            last = {"src": path(a1["file"]), "file": a1["file"], "kind": b["layout"], "from": a,
                    "durationInFrames": max(1, z - a), "trimStart": 0, "beat": i + 1,
                    "label": a1.get("label", ""), "src2": path(a2["file"]), "file2": a2["file"],
                    "label2": a2.get("label", ""), "credit": b.get("credit", "")}
            shots.append(last)
            continue
        usable = usable[:max(1, (z - a) // 30)]  # at least half a second per shot
        step = max(1, (z - a) // len(usable))
        for k, s in enumerate(usable):
            f0 = a + k * step
            dur = (z - f0) if k == len(usable) - 1 else step
            kind = files[s["file"]]["kind"]
            last = {"src": path(s["file"]), "file": s["file"],
                    # stills pop up as cards; a "videocard" beat shows its clip whole inside the card
                    "kind": "card" if full and kind == "image" else
                            b["layout"] if full and kind == "video" and b.get("layout") in ("videocard", "videofill") else kind,
                    "from": f0, "durationInFrames": max(1, dur), "trimStart": round(_num(s.get("in")) * FPS),
                    "beat": i + 1, "label": s.get("label", ""),
                    # a "videofill" clip can carry the beat's credit plate ("Name | Studio | lead")
                    "credit": b.get("credit", "") if b.get("layout") == "videofill" and k == 0 else "",
                    # width / height of a "videofill" clip: a wide one is zoomed in and played a little taller
                    "aspect": _aspect(reel_folder / "footage" / s["file"]) if kind == "video" and b.get("layout") == "videofill" else 0}
            shots.append(last)
    if shots and shots[0]["from"] > 0:  # empty opening beats show the first shot, not black
        shots[0]["durationInFrames"] += shots[0]["from"]
        shots[0]["from"] = 0

    def at_word(word, default):
        n = norm(word)
        for w in words:
            if n and norm(w["text"]) == n:
                return min(w["from"], end_at)
        return default

    headline = [{"at": 0 if k == 0 else at_word(h.get("word"), 0), "text": h["text"]}
                for k, h in enumerate(story.get("headline") or [])]
    flip = story.get("flip") or {}
    flip_out = ({"at": at_word(flip.get("word"), 0), "struck": flip["struck"]}
                if flip.get("struck") else None)
    kw = story.get("keyword") or ""
    bed = _d(story.get("bed"))
    bed_out = ({"src": f"{public_prefix}/{bed['file']}" if public_prefix else bed["file"], "file": bed["file"],
                "trimStart": round(_num(bed.get("in")) * FPS)} if full and bed.get("file") in files else None)
    return {"fps": FPS, "look": "window" if story.get("look") == "window" else "fullframe", "bed": bed_out,
            "durationInFrames": end_at if card == "none" else max(end_at, vo_end) + TAIL, "endAt": end_at,
            "words": [{"text": w["text"], "from": w["from"], "to": w["to"],
                       "anchored": w.get("anchored", True)} for w in words
                      if not any(a <= w["from"] < z for a, z in quiet)],  # text cards speak for themselves
            "shots": shots, "headline": headline, "flip": flip_out,
            "keyword": kw or "", "lead": "Comment" if kw else "Follow",
            "freebie": story.get("freebie") or "Free PDF guide" if kw else "for more breakdowns",
            "endImage": "" if card in ("none", "keyword") else card, "endCard": card,
            # Off by default: the creator doesn't want text graphics over the top of scenes (2026-11-05, his preference).
            "lines": key_lines(words, counts, shots, end_at, beats) if story.get("text_graphics") else [],
            "estimated": not (timing and timing.get("words"))}


# ------------------------------------------------------------- AI helpers ---

def check_script(script, voice_rules, ask, glossary_terms=""):
    """glossary_terms: GLOSSARY.md entries for the terms the script names (glossary.brief of glossary.find)."""
    script = (script or "").strip()
    if len(script.split()) < 8:
        raise ApiError("Write a few sentences first.")
    system = ("You check Instagram Reel scripts for the creator against the creator's own voice rules "
              "(below). You NEVER rewrite the script and never suggest replacement lines: you only point at "
              "problems so the creator fixes them in his own words. Quote the exact words. If it's good, say "
              "so; don't invent problems. Also check facts you're sure are wrong.\n\n" + voice_rules +
              ("\n\nThe creator's game-art and game-dev glossary entries for the terms this script names. Every "
               "technique in the script must match these meanings and production reasons: flag (rule "
               "\"Glossary\") a line that contradicts an entry, uses a term loosely, or names a technique "
               "without saying what it does.\n" + glossary_terms if glossary_terms else "") +
              '\n\nReply with JSON only: {"verdict": "<one line>", "flags": [{"quote": "<exact words>", '
              '"rule": "<rule number or Never>", "note": "<what is wrong, under 15 words>"}]}')
    data = ask(system, "Check this script:\n\n" + script[:6000])
    words = len(script.split())
    return {"verdict": str(data.get("verdict", "")), "words": words, "seconds": round(words / 3.3),
            "flags": [f for f in data.get("flags") or [] if isinstance(f, dict) and f.get("note")][:12]}


def assemble(reel_folder, story, ask):
    """Claude proposes the headline, flip, keyword and fills empty beats from saved footage."""
    beats = story.get("beats") or []
    if not beats:
        raise ApiError("Write the script first: beats come from its sentences.")
    files = footage(reel_folder)
    if not files:
        raise ApiError("Save some footage into this reel first.")
    listing = "\n".join(f"- {f['file']} ({f['kind']}; {f['title'] or 'untitled'}; {f['credit']})" for f in files)
    beat_list = "\n".join(f"{i + 1}. {b['text']}  [has: {', '.join(s['file'] for s in b['shots']) or 'nothing'}]"
                          for i, b in enumerate(beats))
    system = ("You assemble the creator's Instagram reel (vertical, 1080x1920; how it looks comes from their own "
              "parts in src/style and their editing rules). Headline: 1-2 short lines with the key word in "
              "*asterisks*, or empty if their reels carry no headline; line 1 shows from frame 0, line 2 lands on "
              "a word of the script. Flip: a word shown struck through and the script word it lands on, or empty "
              "(leave it empty unless their reels do this). Keyword: one uppercase word only if the script has a "
              "'Comment X' line, else empty. Assign footage only to beats that have nothing, best match first; "
              "a file can be reused. Use exact file names and exact script words.\n"
              'Reply with JSON only: {"headline": [{"text": "", "word": ""}], "flip": {"struck": "", '
              '"word": ""}, "keyword": "", "assign": [{"beat": 1, "files": [""]}]}')
    data = ask(system, f"Script beats:\n{beat_list}\n\nSaved footage:\n{listing}")
    names = {f["file"] for f in files}
    for a in data.get("assign") or []:
        if not isinstance(a, dict):
            continue
        try:
            i = int(a.get("beat")) - 1
        except (TypeError, ValueError):
            continue
        if 0 <= i < len(beats) and not beats[i]["shots"] and isinstance(a.get("files"), list):
            beats[i]["shots"] = [{"file": n, "in": 0, "out": None} for n in a["files"] if n in names][:3]
    if not story.get("headline") and isinstance(data.get("headline"), list):
        story["headline"] = [h for h in data["headline"] if isinstance(h, dict)]
    if not _d(story.get("flip")).get("struck") and isinstance(data.get("flip"), dict):
        story["flip"] = data["flip"]
    if not story.get("keyword"):
        story["keyword"] = str(data.get("keyword") or "")
    return save(reel_folder, story)


def reference_storyboards(repo):
    """Short excerpts of the storyboards already written in the repo, so suggestions
    follow the same visual language and brief style."""
    parts = []
    for rel in ("src/style/README.md", "src/reel-kit/EDITING.md"):  # the creator's own parts and rules
        p = repo / rel
        if p.exists():
            parts.append(f"From {rel}:\n" + p.read_text(encoding="utf-8")[:3500])
    for rel, pattern in ():
        p = repo / rel
        if p.exists():
            m = re.search(pattern, p.read_text(encoding="utf-8"), re.S)
            if m:
                parts.append(f"From {rel}:\n" + m.group(0)[:2500])
    return "\n\n".join(parts)[:7000]


def suggest_shots(repo, reel_folder, story, ask):
    """A storyboard prompt per beat: treatment, shot brief, and the footage search for it."""
    beats = story.get("beats") or []
    if not beats:
        raise ApiError("Write the script first: beats come from its sentences.")
    files = footage(reel_folder)
    system = ("You storyboard the creator's Instagram reels (1080x1920, 60fps) for the creator's Remotion "
              "pipeline. Use ONLY these treatments:\n" + "\n".join(f"- {k}: {v}" for k, v in TREATMENTS.items())
              + "\n\nWrite concrete, shootable briefs (what is on screen, the crop, what moves). Match this creator's "
              "own look and editing rules:\n\n" + reference_storyboards(repo) +
              "\n\nFor each beat also give the footage search that gets the shot: mode aaa (game + feature), "
              "tools (tool + feature), artstation (search words), or record (the creator records it themselves).\n"
              'Reply with JSON only: {"beats": [{"beat": 1, "treatment": "", "prompt": "<the shot brief, '
              'under 30 words>", "mode": "aaa|tools|artstation|record", "game": "", "tool": "", '
              '"search": "<2-6 words>"}]}')
    have = "\n".join(f"- {f['file']} ({f['kind']}; {f['title'] or 'untitled'})" for f in files) or "none yet"
    lines = "\n".join(f"{i + 1}. {b['text']}" for i, b in enumerate(beats))
    data = ask(system, f"Beats:\n{lines}\n\nFootage already saved:\n{have}")
    for s in data.get("beats") or []:
        if not isinstance(s, dict):
            continue
        try:
            i = int(s.get("beat")) - 1
        except (TypeError, ValueError):
            continue
        if 0 <= i < len(beats):
            if s.get("treatment") not in TREATMENTS:
                s["treatment"] = "window"
            if s.get("mode") not in ("aaa", "tools", "artstation", "record"):
                s["mode"] = "record"
            beats[i].update({k: s.get(k, "") for k in BEAT_PROMPT_KEYS})
    return save(reel_folder, story)


def remotion_prompt(reel_folder, story, p):
    """REMOTION_PROMPT.md in the reel folder: the storyboard as a brief for Claude Code, in the
    shape of the repo's other reels, so bespoke graphics can be built on top of the render."""
    secs = lambda f: f"{f / FPS:.2f}s"  # noqa: E731
    name = reel_folder.name
    timing = story.get("timing") or {}
    rows = []
    for i, b in enumerate(story.get("beats") or []):
        shots = [s for s in p["shots"] if s["beat"] == i + 1]
        when = f"f{shots[0]['from']}-{shots[-1]['from'] + shots[-1]['durationInFrames']}" if shots else "holds previous"
        files = ", ".join(s["file"] for s in shots) or "(none yet)"
        rows.append(f"| {i + 1} | {when} | {b['text']} | {b.get('treatment') or 'window'} | "
                    f"{b.get('prompt') or ''} | {files} |")
    head = "; ".join(h["text"] for h in story.get("headline") or []) or "(none)"
    flip = (story.get("flip") or {}).get("struck") or "(none)"
    md = f"""# {name}: Remotion prompt (from Content Studio's Storyboard)

Reel · 1080x1920 · 60fps · {'measured from the VO' if timing.get('words') else 'ESTIMATED timing (no VO measured yet)'}
Script and footage are in `{name}/`. The basic cut already renders through the reusable `Storyboard`
composition (`public/{stage_name(reel_folder)}/storyboard.json`); build the bespoke version from
the creator's parts in `src/style/` (see `src/style/README.md`), keeping every beat pinned to a word with `cue()`.

- Headline: {head}
- Flip (NOT ~~X~~): {flip}
- End card: COMMENT {story.get('keyword') or '(keyword?)'} / {story.get('freebie') or 'Free PDF guide'}

## Beats

| # | Frames | Line | Treatment | Shot brief | Files |
|---|---|---|---|---|---|
""" + "\n".join(rows) + f"""

## Script (verbatim)

{story.get('script', '').strip()}

## Rules
Voice rules: `src/reel-kit/VOICE.md`. Footage rights per file: `{name}/footage/credits.csv` (ASK ARTIST
files need the artist's OK before posting). Master the VO in stereo and check the render's LUFS.
"""
    out = reel_folder / "REMOTION_PROMPT.md"
    out.write_text(md, encoding="utf-8")
    return {"file": str(out)}


# ------------------------------------------------------------------- voice ---

def store_vo(reel_folder, story, name, data):
    ext = Path(name or "vo.mp3").suffix.lower()
    if ext not in AUDIO_EXT:
        raise ApiError("That isn't an audio file (mp3, wav, m4a...).")
    if len(data) > 200 * 1024 * 1024:
        raise ApiError("That audio file is over 200 MB.")
    audio = reel_folder / "audio"
    audio.mkdir(parents=True, exist_ok=True)
    target = audio / f"vo{ext}"
    target.write_bytes(data)
    return update_server_fields(reel_folder, vo=f"audio/{target.name}", vo_placeholder=False, timing=None)


def placeholder_vo(reel_folder, story):
    """Free Windows voice reading the script, to time and preview before the real VO."""
    script = (story.get("script") or "").strip()
    if not script:
        raise ApiError("Write the script first.")
    ff = engine.ffmpeg_path()
    if not ff:
        raise ApiError("This needs ffmpeg: winget install Gyan.FFmpeg")
    audio = reel_folder / "audio"
    audio.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        txt, wav = Path(tmp) / "script.txt", Path(tmp) / "vo.wav"
        txt.write_text(script, encoding="utf-8")
        # Paths go in through the environment, so an apostrophe in a folder name can't break the command.
        ps = ("Add-Type -AssemblyName System.Speech; $s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
              "$s.Rate = 1; $s.SetOutputToWaveFile($env:VFF_WAV); "
              "$s.Speak([IO.File]::ReadAllText($env:VFF_TXT)); $s.Dispose()")
        r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", ps],
                           capture_output=True, timeout=180, creationflags=NO_WINDOW,
                           env={**os.environ, "VFF_WAV": str(wav), "VFF_TXT": str(txt)})
        if not wav.exists():
            raise ApiError("Windows' voice couldn't read the script: "
                           + r.stderr.decode("utf-8", "replace")[-160:])
        out = audio / "vo-placeholder.mp3"
        out.unlink(missing_ok=True)
        r = subprocess.run([ff, "-nostdin", "-v", "error", "-i", str(wav), "-ac", "2", "-ar", "48000",
                            "-b:a", "192k", "-y", str(out)], capture_output=True, timeout=120,
                           creationflags=NO_WINDOW)
        if r.returncode or not out.exists():
            raise ApiError("ffmpeg couldn't save the placeholder voice.")
    return update_server_fields(reel_folder, vo="audio/vo-placeholder.mp3", vo_placeholder=True, timing=None)


# ------------------------------------------------------------ time + render ---

def npm():
    return shutil.which("npm.cmd") or shutil.which("npm") or "npm"


def run_repo(repo, args, say, label, timeout):
    say(label)
    r = subprocess.run(args, cwd=repo, capture_output=True, text=True, encoding="utf-8",
                       errors="replace", timeout=timeout, creationflags=NO_WINDOW)
    if r.returncode:
        tail = (r.stderr.strip() or r.stdout.strip()).splitlines()[-3:]
        raise ApiError(f"{label} failed: " + " / ".join(tail)[:300])
    return r.stdout


def stage_name(reel_folder):
    """public/<name> and src/<name> for this reel. The sb- prefix keeps it clear of every
    hand-built reel (and of projects.mjs entries); the hash keeps two reels whose names
    slug the same apart."""
    h = hashlib.sha1(reel_folder.name.encode()).hexdigest()[:4]
    return f"sb-{slug(reel_folder.name)[:40]}-{h}"


def stage(repo, reel_folder, story, say):
    """Copy the VO (as stereo mp3) and the used footage into public/<name>/, script into src/<name>/."""
    name = stage_name(reel_folder)
    if not re.fullmatch(r"sb-[a-z0-9-]+", name):
        raise ApiError("Bad reel name for staging.")
    pub, src = repo / "public" / name, repo / "src" / name
    pub.mkdir(parents=True, exist_ok=True)
    src.mkdir(parents=True, exist_ok=True)
    (src / ".storyboard").write_text("Made by Content Studio's Storyboard tab.\n", encoding="utf-8")
    (src / "script.txt").write_text(story["script"].strip() + "\n", encoding="utf-8")
    vo = (reel_folder / str(story.get("vo") or "")).resolve()
    if reel_folder.resolve() not in vo.parents or not vo.is_file():
        raise ApiError("The voiceover file is missing. Add it again.")
    say("Preparing the voiceover")
    ff = engine.ffmpeg_path()
    if not ff:
        raise ApiError("This needs ffmpeg: winget install Gyan.FFmpeg")
    # Stereo (Remotion upmixes a mono VO +3 dB) at the house loudness, -14 LUFS.
    master_vo(ff, vo, pub / "vo.mp3")
    used = {s["file"] for b in story["beats"] for s in b["shots"]}
    if _d(story.get("bed")).get("file"):
        used.add(story["bed"]["file"])
    for file in used:
        f = reel_folder / "footage" / Path(file).name
        dst = pub / f.name
        if f.is_file() and (not dst.exists() or dst.stat().st_size != f.stat().st_size
                            or dst.stat().st_mtime < f.stat().st_mtime):
            shutil.copy2(f, dst)  # also refreshes a re-clipped file with the same name
    return name, pub, src


def master_vo(ff, src, dst, target=-14.0):
    """Two-pass loudnorm: measure, then correct with the measured values (one pass lands
    ~1.5 LU short on a 20-60 s VO). Output is stereo 48 kHz mp3."""
    base = f"loudnorm=I={target}:TP=-1.5:LRA=11"
    r = subprocess.run([ff, "-nostdin", "-hide_banner", "-i", str(src), "-vn", "-af",
                        base + ":print_format=json", "-f", "null", "-"], capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=300, creationflags=NO_WINDOW)
    m = re.search(r"\{[^{}]*\"input_i\"[^{}]*\}", r.stderr)
    af = base
    if m:
        s = json.loads(m.group(0))
        af += (f":measured_I={s['input_i']}:measured_TP={s['input_tp']}:measured_LRA={s['input_lra']}"
               f":measured_thresh={s['input_thresh']}:offset={s['target_offset']}:linear=true")
    Path(dst).unlink(missing_ok=True)  # never time or render an old VO by mistake
    r = subprocess.run([ff, "-nostdin", "-v", "error", "-i", str(src), "-vn", "-af", af, "-ac", "2",
                        "-ar", "48000", "-b:a", "192k", "-y", str(dst)], capture_output=True, timeout=300,
                       creationflags=NO_WINDOW)
    if r.returncode or not Path(dst).exists():
        raise ApiError("ffmpeg couldn't read the voiceover file. Try exporting it as mp3 or wav.")


def parse_vo_gen(path):
    text = path.read_text(encoding="utf-8")
    dur = int(re.search(r"durationInFrames:\s*(\d+)", text).group(1))
    words = [{"text": json.loads(f'"{m.group(1)}"'), "from": int(m.group(2)), "to": int(m.group(3)),
              "anchored": m.group(4) == "true"}
             for m in re.finditer(r'\{\s*text:\s*"((?:[^"\\]|\\.)*)",\s*from:\s*(\d+),\s*to:\s*(\d+),'
                                  r'\s*anchored:\s*(true|false)\s*\}', text)]
    return {"durationInFrames": dur, "words": words}


def time_to_vo(repo, reel_folder, say):
    story = load(reel_folder)
    if not story.get("vo"):
        raise ApiError("Add your voiceover first (or the placeholder voice).")
    if not story.get("beats"):
        raise ApiError("Write the script first.")
    name, pub, src = stage(repo, reel_folder, story, say)
    run_repo(repo, [npm(), "run", "transcribe", "--", name], say,
             "Listening to the voiceover (whisper, ~30 s)", 900)
    run_repo(repo, [npm(), "run", "measure", "--", name], say, "Lining words up with the script", 300)
    timing = parse_vo_gen(src / "vo.gen.ts")
    if len(timing["words"]) != len(story["script"].split()):
        raise ApiError("The measured words don't match the script. Did the script change? Try again.")
    if load(reel_folder).get("script") != story["script"]:
        raise ApiError("The script changed while timing. Press Time beats again.")
    update_server_fields(reel_folder, timing={**timing, "for": timing_key(reel_folder, story), "slug": name})
    return name


RENDER_TIMEOUT = 30 * 60


def preview(repo, reel_folder, say):
    """Everything a render does except the render: time the VO if needed, check sources, stage the
    files and write public/<name>/storyboard.json. Content Studio (the Remotion repo's studio/) plays
    the reel live from those files and reloads when they change, so a fix can be seen without rendering."""
    story = load(reel_folder)
    t = story.get("timing") or {}
    if (not t.get("words") or t.get("for") != timing_key(reel_folder, story)
            or t.get("slug") != stage_name(reel_folder)):
        time_to_vo(repo, reel_folder, say)  # missing, or the script/VO changed outside the app
        story = load(reel_folder)
    name = story["timing"]["slug"]
    story, audit = source_audit(reel_folder, story)  # last gate: no bad image reaches the render
    dropped = [a for a in audit if not a["kept"]]
    if dropped:
        say("Source check took off " + ", ".join(f"beat {a['beat']} {a['file']} ({a['why']})" for a in dropped)[:280])
    stage(repo, reel_folder, story, say)  # footage may have changed since timing
    p = plan(reel_folder, story, public_prefix=name)
    if not p["shots"]:
        raise ApiError("No beat has a shot yet. Drag footage onto the beats first.")
    props = {k: p[k] for k in ("look", "durationInFrames", "words", "headline", "flip", "keyword",
                               "freebie", "endAt", "lead", "endImage", "lines")}
    props["shots"] = [{k: s[k] for k in ("src", "kind", "from", "durationInFrames", "trimStart", "text",
                                          "label", "src2", "label2", "credit", "aspect") if k in s} for s in p["shots"]]
    props["bed"] = {"src": p["bed"]["src"], "trimStart": p["bed"]["trimStart"]} if p.get("bed") else None
    props["vo"] = f"{name}/vo.mp3"
    sound = sound_props(repo, reel_folder, name)
    if sound:
        props["sound"] = sound
    (repo / "public" / name / "storyboard.json").write_text(json.dumps(props), encoding="utf-8")
    return name, story


def sound_props(repo, reel_folder, name):
    """Content Studio's Sound panel: <Reel>/footage/sound.json holds the voiceover and pop levels, a music
    bed, sound effects and the clips on the music timeline. Their files live in the Remotion repo's studio/sounds and are staged as
    public/<name>/snd_<file> (the prefix keeps them clear of vo.mp3 and the footage). The studio's
    sound.mjs does the same when a slider moves; keep the two in step."""
    try:
        s = json.loads((reel_folder / "footage" / "sound.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    pub = repo / "public" / name

    def vol(x, default=1.0):
        return round(min(2.0, max(0.0, _num(x))), 3) if isinstance(x, (int, float)) else default

    def staged(file):
        f = repo / "studio" / "sounds" / Path(str(file or "")).name
        if not f.is_file():
            return None
        dst = pub / f"snd_{f.name}"
        if not dst.exists() or dst.stat().st_size != f.stat().st_size or dst.stat().st_mtime < f.stat().st_mtime:
            shutil.copy2(f, dst)
        return f"{name}/{dst.name}"

    m = _d(s.get("music"))
    music = staged(m.get("file"))
    sfx = [(staged(x.get("file")), x) for x in s.get("sfx") or [] if isinstance(x, dict)]
    # Music placed on the studio's timeline (src/reel-kit/StudioMix.tsx plays it): at, len and the fades are
    # reel frames, "in" is seconds into the file.
    clips = [(staged(x.get("file")), x) for x in s.get("clips") or [] if isinstance(x, dict)]

    def frames(x, least=0):
        return max(least, int(round(_num(x))))

    return {
        # the level of the reel's own audio, set beside the music lane (the clips are not touched by it)
        "reel": vol(s.get("reel")),
        "clips": [{"src": src, "at": frames(x.get("at")), "in": round(max(0.0, _num(x.get("in"))), 3),
                   "len": frames(x.get("len"), 1), "volume": vol(x.get("volume"), 0.1),
                   "fadeIn": frames(x.get("fadeIn")), "fadeOut": frames(x.get("fadeOut"))}
                  for src, x in clips if src],
        "vo": vol(s.get("vo")), "pops": vol(s.get("pops")),
        "music": {"src": music, "volume": vol(m.get("volume"), 0.1),
                  "trimStart": int(max(0.0, _num(m.get("in"))) * FPS)} if music else None,
        "sfx": [{"src": src, "at": int(max(0.0, _num(x.get("at")))), "volume": vol(x.get("volume"))}
                for src, x in sfx if src],
    }


def render(repo, reel_folder, say):
    name, story = preview(repo, reel_folder, say)
    out = repo / "out" / f"{name}.mp4"
    say("Rendering 1080x1920 (about 1-3 minutes)")
    cmd = [shutil.which("npx.cmd") or "npx", "remotion", "render", "src/index.ts", "Storyboard", str(out),
           "--codec=h264", "--crf=18", f"--props=public/{name}/storyboard.json"]
    proc = subprocess.Popen(cmd, cwd=repo, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                            encoding="utf-8", errors="replace", creationflags=NO_WINDOW)
    watchdog = threading.Timer(RENDER_TIMEOUT, proc.kill)  # a hung render must not block the reel forever
    watchdog.start()
    tail = []
    try:
        for line in proc.stdout:
            line = line.strip()
            if line:
                tail = (tail + [line])[-6:]
                m = re.search(r"(Rendered|Encoded)\s+(\d+)/(\d+)", line)
                if m:
                    say(f"{m.group(1)} {m.group(2)} of {m.group(3)} frames")
        code = proc.wait()
    finally:
        watchdog.cancel()
    if code or not out.exists():
        raise ApiError("Render failed: " + " / ".join(tail[-3:])[:300])
    final = reel_folder / f"{reel_folder.name}.mp4"
    shutil.copy2(out, final)
    update_server_fields(reel_folder, render={
        "file": final.name, "at": datetime.now().isoformat(timespec="seconds"),
        "placeholder_vo": bool(story.get("vo_placeholder"))})
    return f"Rendered {final.name}"
