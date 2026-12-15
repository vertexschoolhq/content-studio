"""Look: Claude looks at the picture, not just the captions.

Footage is picked from what a video's captions SAY, but the screen can show something else (the speaker talks
about the back of a sculpt while the screen shows its front). So after a shot is chosen:
- check():  frames from the shot, cropped to what the vertical reel shows, go to Claude with the line;
            it says whether the picture shows what the line names.
- scan():   when it doesn't, numbered frame sheets of the whole source video go to Claude, which picks the
            moment that does show it. The caller re-cuts there and checks again.
Sheets live in a temp folder; Claude may only Read those pictures (app.claude_json with images).
"""

import re
import subprocess
import tempfile
from pathlib import Path

import engine
import rejects

NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
FONT = Path(r"C:\Windows\Fonts\arialbd.ttf")
CROP = "crop='min(iw,ih*9/16)':ih"   # the reel is full-frame 9:16: only the centre slice of a 16:9 frame shows
# Sheets for Claude go out as JPG: a 1.7 MB PNG sheet cost ~257K input tokens, the same sheet as JPG ~3K
# (Street Fighter 6 Folds, 2026-11-09). talkscan.py already writes JPG.
JPG = ("-q:v", "4")

CHECK_SYSTEM = """You check the picture of a vertical Instagram Reel against its voiceover. You get numbered frames
from one shot (cropped exactly as the reel shows them) and the line spoken over it.
ok is false when the line names something specific to see (a side or angle of a character, a camera view, a
tool, a technique, a person, an artwork, a feature) and the frames do not show it, or show the wrong one (a
front view is not a back view), or when the frames are unusable (black, loading screen, logo, menu, mostly
empty). A general line over relevant footage of the right game or tool is ok.
A card label is a claim: if the shot has a label, the picture must show what the label says (a label
"wireframe" over a smooth model fails; "concept art" over a photo of a person fails). The label is drawn on the
card by the editor, so its text will not appear in the picture; judge whether the picture backs it up
("Runtime: just an image" over a screenshot of the game running passes).
When a line names an artist as an influence, only that artist's own work passes, not a photo of someone else
or another person drawing.
Every frame counts: if any frame shows something that contradicts the line (a 3D model under "hand-drawn", a
front view under "the back"), it fails.
When the reel is about a specific game, footage for a line about that game must come from that game or its
studio; another game, a generic tutorial or an unrelated app fails. A line that names something else (an
artist's own work, a tool) is shown with that thing.
Exception, because most studios never show their art process: when the line explains a general game-art or
game-dev term (sprite, subdiv, wireframe, toon shader, baking, LOD...) and the card label starts with "EXAMPLE",
a tutorial, documentation, explainer video or another game that clearly demonstrates that term passes. It must
still plainly show the term, and it must not pretend to be the reel's game.
Footage of AI image generators or AI-generated art always fails: this is an art school's channel.
A line that names a player action ("throw the axe") fails unless that action happens on screen, at a speed a viewer
can follow. A line that lists things in the world ("hair, leaves, fur and particles") needs the main character
walking or moving calmly through an environment where those things visibly move, centred in frame, in a steady
shot; combat, fast cuts, sudden pauses or an idle character fail. A studio logo, title card or loading screen
always fails.
Also check any extra requirement you are given.
Also say whether the frames are a presentation slide, diagram, chart or screen recording ("slide": true) rather
than gameplay, trailer or filmed footage.
Reply with JSON only: {"ok": true, "shows": "<what is on screen, under 15 words>", "why": "<under 20 words>", "slide": false}"""

SCAN_SYSTEM = """You find the moment in a video that shows what a voiceover line names, for a vertical Instagram
Reel. You get sheets of numbered frames taken from the whole video at a fixed interval, each cropped exactly as
the reel will show it. Pick the stretches that best show the line, best first, as [first cell, last cell]:
the run of consecutive cells that all show it. When the thing is revealed by a pan, a turnaround or a build-up,
the run covers the whole move to its end (it will be sped up to fit the line). Never include black, loading,
logo or menu frames.
Reply with JSON only: {"runs": [[12, 15], [40, 41]], "why": "<under 20 words>"}  (an empty list if nothing shows it)"""


def _ff(args, timeout=120):
    r = subprocess.run([engine.ffmpeg_path(), "-nostdin", "-v", "error", *args], capture_output=True,
                       text=True, timeout=timeout, creationflags=NO_WINDOW)
    return r.returncode == 0


def _label(expr):
    """drawtext with a number in the corner, or nothing if the font is missing."""
    if not FONT.exists():
        return ""
    font = str(FONT).replace("\\", "/").replace(":", "\\:")
    return (f",drawtext=fontfile='{font}':text='{expr}':x=6:y=6:fontsize=30:fontcolor=yellow"
            ":box=1:boxcolor=black@0.7:boxborderw=4")


def duration(path):
    ff = engine.ffmpeg_path()
    probe = Path(ff).with_name("ffprobe" + Path(ff).suffix)
    try:
        r = subprocess.run([str(probe), "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0",
                            str(path)], capture_output=True, text=True, timeout=30, creationflags=NO_WINDOW)
        return float(r.stdout.strip() or 0)
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return 0.0


def shot_sheet(path, out, start=0.0, secs=4.0, n=5):
    """One row of n frames across a shot (from `start` for `secs`), cropped to the reel, numbered 1..n.
    A still image is shown whole (cards show the whole picture)."""
    path, out = Path(path), Path(out)
    if path.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp"):
        return out if _ff(["-i", str(path), "-vf", "scale='min(900,iw)':-2", "-frames:v", "1", *JPG, "-y", str(out)]) else None
    dur = duration(path)
    span = max(0.5, min(secs, (dur or start + secs) - start))
    tmp = out.with_suffix("")
    tmp.mkdir(exist_ok=True)
    for k in range(n):
        at = start + span * (0.1 + 0.8 * k / max(1, n - 1))
        _ff(["-ss", f"{at:.2f}", "-i", str(path), "-frames:v", "1",
             "-vf", f"{CROP},scale=270:-2{_label(str(k + 1))}", "-y", str(tmp / f"{k + 1:02d}.png")])
    ok = _ff(["-start_number", "1", "-i", str(tmp / "%02d.png"),
              "-filter_complex", f"tile={n}x1:padding=4:color=white", "-frames:v", "1", *JPG, "-y", str(out)])
    return out if ok and out.exists() else None


FROZEN_NOISE = 0.003   # freezedetect noise tolerance: calibrated on Firewatch Fog v2 (gameplay 0%, talk stills 75-100%)
FROZEN_MAX = 0.6       # a clip frozen for more than this share of its length is a still, not moving footage
TIMELAPSE = 8.0        # a live tool recording (sculpting, painting) played this fast reads as moving footage


def frozen_share(path, start=0.0, secs=None, speed=1.0):
    """How much of a video stretch is frozen (0..1), measured by ffmpeg: no tokens. Images count as 0 (they
    are cards, judged on their own). Firewatch Fog v2: a 3.9 s talk "clip" for "the game moves through day,
    sunset and night" was one held screenshot; the picture check passed it because it judges content.
    speed > 1 measures the stretch as it would play sped up: live sculpting changes a few pixels per frame and
    reads as frozen at 1x (Marcin Klicki's ZBrush talk: 85-99%), but moves as a timelapse."""
    path = Path(path)
    if path.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp"):
        return 0.0
    secs = secs or max(0.5, duration(path) - start)
    fast = f"setpts=PTS/{speed:.3f}," if speed > 1.01 else ""
    try:
        r = subprocess.run([engine.ffmpeg_path(), "-nostdin", "-ss", f"{start:.2f}", "-t", f"{secs:.2f}", "-i", str(path),
                            "-vf", fast + f"freezedetect=n={FROZEN_NOISE}:d=0.5", "-map", "0:v", "-f", "null", "-"],
                           capture_output=True, text=True, timeout=180, creationflags=NO_WINDOW)
    except (OSError, subprocess.TimeoutExpired):
        return 0.0
    played = secs / speed if fast else secs  # freezedetect reports times in the sped-up clip
    starts = [float(x) for x in re.findall(r"freeze_start: ([\d.]+)", r.stderr)]
    ends = [float(x) for x in re.findall(r"freeze_end: ([\d.]+)", r.stderr)]
    total = sum((ends[i] if i < len(ends) else played) - s for i, s in enumerate(starts))
    return round(min(1.0, total / played), 2) if played else 0.0


def first_motion(path, start, secs):
    """The first second in [start, start + secs] where the picture moves (start itself if it already moves).
    A talk's demo often opens on a held frame before its video plays (Firewatch Fog: 10:32 was still, the
    colour-change video plays a few seconds later)."""
    try:
        r = subprocess.run([engine.ffmpeg_path(), "-nostdin", "-ss", f"{start:.2f}", "-t", f"{secs:.2f}", "-i", str(path),
                            "-vf", f"freezedetect=n={FROZEN_NOISE}:d=0.5", "-map", "0:v", "-f", "null", "-"],
                           capture_output=True, text=True, timeout=180, creationflags=NO_WINDOW)
    except (OSError, subprocess.TimeoutExpired):
        return start
    starts = [float(x) for x in re.findall(r"freeze_start: ([\d.]+)", r.stderr)]
    ends = [float(x) for x in re.findall(r"freeze_end: ([\d.]+)", r.stderr)]
    if not starts or starts[0] >= 0.3:
        return start
    # Held frames come as back-to-back freezes (a tiny flicker splits them): walk the run to its real end.
    end = ends[0] if ends else secs
    for k in range(1, len(starts)):
        if starts[k] - end > 0.3:
            break
        end = ends[k] if k < len(ends) else secs
    return round(start + end, 1)


def check(ctx, path, line, start=0.0, secs=4.0, need="", label="", context=""):
    """Does this shot show what the line says (and its card label, if any)? -> {"ok", "shows", "why"}.
    `context` is what the reel is about ("This reel is about the game Hades").
    A check that can't run counts as ok (it never blocks a reel), with why saying so."""
    with tempfile.TemporaryDirectory() as d:
        sheet = shot_sheet(path, Path(d) / "shot.jpg", start, secs)
        if not sheet:
            return {"ok": True, "shows": "", "why": "couldn't grab frames to check"}
        prompt = (context + "\n" if context else "") + f'The line spoken over this shot: "{line}"'
        if label:
            prompt += f'\nThe card is labelled "{label}".'
        if need:
            prompt += f"\nIt must also show: {need}"
        try:
            v = ctx.look(CHECK_SYSTEM, prompt, [sheet], 120)
        except Exception as e:  # noqa: BLE001 - a failed look never stops a reel
            return {"ok": True, "shows": "", "why": f"look check failed: {str(e)[:80]}"}
    out = {"ok": v.get("ok") is not False, "shows": str(v.get("shows", ""))[:120], "why": str(v.get("why", ""))[:160],
           "slide": v.get("slide") is True}
    # Moving footage must move: a held screenshot passes on content but reads as a dead still on screen.
    frozen = frozen_share(path, start, secs)
    if frozen > FROZEN_MAX:
        # content_ok: the picture is right, only the motion is missing (then it may become a card, nothing else may)
        out.update(content_ok=out["ok"], ok=False, frozen=frozen,
                   why=f"{int(frozen * 100)}% frozen: a still, not moving footage")
    if not out["ok"]:
        m = re.match(r"beat(\d+)_", Path(path).name)
        rejects.add("picture check", f"{Path(path).name} at {start:.1f}s for \"{line}\"", out["why"],
                    beat=m.group(1) if m else "", shows=out["shows"], label=label)
    return out


def scan(ctx, path, line, need="", avoid=(), say=lambda m: None, max_frames=120):
    """Frames across the whole video -> Claude picks the stretches that show the line.
    Returns (start, end) seconds best first, skipping starts within 3 s of `avoid`."""
    dur = duration(path)
    if not dur:
        return []
    step = max(2.0, dur / max_frames)
    say(f"Looking through the whole video for it ({int(dur // 60)}:{int(dur % 60):02d}, a frame every {step:.0f} s)")
    with tempfile.TemporaryDirectory() as d:
        ok = _ff(["-i", str(path), "-vf", f"fps=1/{step:.3f},{CROP},scale=150:-2{_label(r'%{eif\:n+1\:d}')},"
                  "tile=10x4:padding=3:color=white", *JPG, "-y", str(Path(d) / "sheet_%02d.jpg")], timeout=600)
        sheets = sorted(Path(d).glob("sheet_*.jpg"))
        if not ok or not sheets:
            return []
        prompt = (f'Voiceover line: "{line}"\n' + (f"It must show: {need}\n" if need else "")
                  + f"Cells are numbered across all sheets in order; cell n is at about {step:.1f} x (n - 1) seconds. "
                  f"The shot lasts about {max(3, int(len(line.split()) / 3.3 + 1.5))} seconds.")
        try:
            v = ctx.look(SCAN_SYSTEM, prompt, sheets, 240)
        except Exception:  # noqa: BLE001
            return []
    runs = []
    for r in v.get("runs") or v.get("cells") or []:
        try:
            a, b = (int(r[0]), int(r[-1])) if isinstance(r, list) else (int(r), int(r))
        except (TypeError, ValueError, IndexError):
            continue
        t0, t1 = round((a - 1) * step, 1), round(min(dur, b * step), 1)  # through the last cell's interval
        if 0 <= t0 < dur and all(abs(t0 - x) > 3 for x in list(avoid) + [s for s, _ in runs]):
            runs.append((t0, max(t1, t0 + 1)))
    return runs[:3]


def scene_end(path, start, limit):
    """The next hard cut after `start` (within `limit` s): where the shot that starts there naturally ends.
    A pan or turnaround plays through to it instead of stopping mid-move. None if no cut is found."""
    r = subprocess.run([engine.ffmpeg_path(), "-nostdin", "-ss", f"{start:.2f}", "-t", f"{limit:.2f}", "-i", str(path),
                        "-vf", "scale=160:-2,select='gt(scene,0.35)',showinfo", "-f", "null", "-"],
                       capture_output=True, text=True, timeout=180, creationflags=NO_WINDOW)
    cuts = [float(t) for t in re.findall(r"pts_time:([\d.]+)", r.stderr)]
    cuts = [t for t in cuts if t > 0.6]
    return round(start + cuts[0] - 0.1, 2) if cuts else None


def vid_of(link):
    m = re.search(r"[?&]v=([\w-]{11})", link or "")
    return m.group(1) if m else None
