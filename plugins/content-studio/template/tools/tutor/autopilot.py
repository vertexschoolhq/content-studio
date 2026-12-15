"""Tutorial Autopilot: one reel folder in, a rendered tutorial reel out.

    python tutor/autopilot.py tutor/reels/<reel>              run every stage that is out of date
    python tutor/autopilot.py tutor/reels/<reel> --status     what is done, what is stale, what it waits on
    python tutor/autopilot.py tutor/reels/<reel> --approve    the creator approved script.txt as it is now
    python tutor/autopilot.py tutor/reels/<reel> --go         also record the take (moves the real mouse)
    python tutor/autopilot.py tutor/reels/<reel> --only render check
    python tutor/autopilot.py tutor/reels/<reel> --from renders
    python tutor/autopilot.py tutor/reels/<reel> --deliver    copy the render to "<Reel>/<Reel> vN.mp4"
    python tutor/autopilot.py tutor/reels/<reel> --adopt      mark work that already exists as done

The reel folder holds what Claude writes for one tutorial (reel.json, script.txt, a prep script, a take plan,
a render script); the Remotion edit lives in the Remotion repo under src/<id>/. Stages, in order:

    script    mechanical checks on script.txt (70-220 words, ends on "!"). the creator approves it: --approve.
    vo        ElevenLabs -> tighten-vo -> stereo -14 LUFS. Only for an approved script (it costs credits).
              A recording saved as vo/vo-raw.wav (or .mp3/.m4a) is used instead, with no ElevenLabs call.
    timing    vo.mp3 + script.txt into the Remotion repo, whisper transcribe, measure -> src/<id>/vo.gen.ts
    footage   clips cut from YouTube ("video": id) or from the creator's own files ("file": path)
              -> public/<id>/ + "<Reel>/footage" + credits.csv
    renders   clean 1080x1920 shots of the scene (Sequencer + Movie Render Queue, no mouse) -> public/<id>/
    take      prep script (no mouse), dry run, then the screen take with the real cursor. Needs --go.
              (renders, take and take_ts only run for a reel whose reel.json names a render script / take plan.)
    take_ts   the take's click log -> src/<id>/take.gen.ts, take.mp4 -> public/<id>/
    render    npm run render:reel -- <Composition> -> out/<Composition>.mp4
    check     contact sheets of the render + its loudness -> <reel>/check/ (Claude looks at the sheets)

A stage runs when its inputs changed since it last ran, when a stage it depends on ran, or when it is forced
with --only / --from. Nothing is regenerated otherwise: a note on one line of the edit re-runs render and
check, not the voiceover or the take. State is <reel>/autopilot.json. The run stops at the first stage that
fails or waits (script approval; hands off the mouse for the take), so everything that does not need the creator
is already done by then.
"""
import argparse
import csv
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

TUTOR = Path(__file__).resolve().parent
FINDER = TUTOR.parent


def _first(*paths):
    """The first of these paths that exists (None entries skipped); the last one if none do."""
    real = [Path(p) for p in paths if p]
    return next((p for p in real if p.exists()), real[-1])


# The pipeline sits inside the Remotion project (<repo>/pipeline, or <workspace>/tools in a creator's workspace)
# and carries its own copies of the two voiceover tools in tutor/tools.
REMOTION = _first(os.environ.get("REEL_ROOT") or os.environ.get("CONTENT_STUDIO_ROOT"),
                  FINDER.parent if (FINDER.parent / "src" / "reel-kit").exists() else None,
                  FINDER.parent)
ELEVEN = _first(TUTOR / "tools" / "eleven_vo.py", Path.home() / ".claude" / "skills" / "content-studio" / "eleven_vo.py")
TIGHTEN = _first(os.environ.get("CONTENT_STUDIO_TIGHTEN"), TUTOR / "tools" / "tighten_vo.py",
                 TUTOR / "tools" / "tighten_vo.py")
OWN_VO = (".wav", ".mp3", ".m4a", ".aac", ".flac", ".mp4", ".mov")
TIGHTEN_ARGS = ["--split", "0.35", "--long", "0.5", "--short", "0.28", "--tempo", "1.05"]  # ElevenLabs takes
LUFS = -14.0


def voice_bonus():
    """The creator switched on the AI voice (/content-studio:bonus-voice): profile.json says "voiceover": "elevenlabs"."""
    try:
        profile = json.loads((REMOTION / "profile" / "profile.json").read_text(encoding="utf-8"))
        return profile.get("voiceover") == "elevenlabs"
    except (OSError, ValueError, AttributeError):
        return False
WPS = 3.3  # words per second; a common reading speed

ORDER = ["script", "vo", "timing", "footage", "renders", "take", "take_ts", "render", "check"]
NEEDS = {"vo": ["script"], "timing": ["vo"], "take_ts": ["take"],
         "render": ["timing", "footage", "renders", "take_ts"], "check": ["render"]}
# Stages only a reel that drives an app needs: skipped unless reel.json names their file.
OPTIONAL = {"renders": "renders", "take": "take", "take_ts": "take"}


class Waiting(Exception):
    """The stage cannot go on without the creator."""


class Failed(Exception):
    pass


def sh(cmd, cwd=None, shell=False, tail=12, env=None):
    """Run a command, echo the end of its output, raise Failed on a non-zero exit. Returns the full output."""
    p = subprocess.run(cmd, cwd=cwd, shell=shell, capture_output=True, text=True, encoding="utf-8",
                       errors="replace", env={**os.environ, "PYTHONIOENCODING": "utf-8", **(env or {})})
    out = (p.stdout or "") + (p.stderr or "")
    for line in out.strip().splitlines()[-tail:]:
        # a Windows console that is not UTF-8 cannot print npm's progress symbols: never let printing stop a stage
        print(("    " + line[:220]).encode(sys.stdout.encoding or "utf-8", "replace").decode(sys.stdout.encoding or "utf-8"))
    if p.returncode != 0:
        raise Failed(f"exit {p.returncode}: {cmd if isinstance(cmd, str) else ' '.join(map(str, cmd[:4]))}")
    return out


def py(*args, **kw):
    return sh([sys.executable, *map(str, args)], **kw)


def npm(*args, **kw):
    return sh("npm run " + " ".join(args), cwd=REMOTION, shell=True, **kw)


def loudness(path):
    out = subprocess.run(["ffmpeg", "-hide_banner", "-i", str(path), "-af", "ebur128", "-f", "null", "-"],
                         capture_output=True, text=True, encoding="utf-8", errors="replace").stderr
    found = re.findall(r"^\s+I:\s+(-?[\d.]+) LUFS", out, re.M)
    if not found:
        raise Failed(f"no loudness reading for {path}")
    return float(found[-1])


def probe(path, entries):
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", entries, "-of", "csv=p=0", str(path)],
                         capture_output=True, text=True).stdout
    return out.strip().replace("\n", ",")


class Reel:
    def __init__(self, folder, args):
        self.dir = Path(folder).resolve()
        self.args = args
        self.cfg = json.loads((self.dir / "reel.json").read_text(encoding="utf-8"))
        self.id = self.cfg["id"]
        self.comp = self.cfg["composition"]
        self.public = REMOTION / "public" / self.id
        self.src = REMOTION / "src" / self.id
        # finished versions and kept footage: a named folder of the Remotion project, or the reel folder itself
        self.deliver_dir = REMOTION / self.cfg["deliver"] if self.cfg.get("deliver") else self.dir
        self.out_mp4 = REMOTION / "out" / f"{self.comp}.mp4"
        self.state_path = self.dir / "autopilot.json"
        self.state = json.loads(self.state_path.read_text(encoding="utf-8")) if self.state_path.exists() else {}
        self.state.setdefault("stages", {})

    def file(self, key):
        return self.dir / self.cfg.get(key, f"(no {key} in reel.json)")

    def uses(self, stage):
        return stage not in OPTIONAL or OPTIONAL[stage] in self.cfg

    def own_vo(self):
        """The creator's own recording, vo/vo-raw.<wav|mp3|m4a|...>, if there is one."""
        return next((p for p in sorted((self.dir / "vo").glob("vo-raw.*")) if p.suffix.lower() in OWN_VO), None)

    def save(self):
        self.state_path.write_text(json.dumps(self.state, indent=1), encoding="utf-8")

    # ---- what each stage reads and writes ---------------------------------------------------------------
    def inputs(self, stage):
        c = self.cfg
        return {
            "script": [self.dir / "script.txt"],
            "vo": [self.own_vo() or self.dir / "script.txt", json.dumps(c.get("tighten", TIGHTEN_ARGS))],
            "timing": [self.dir / "vo" / "vo.mp3", self.dir / "script.txt"],
            "footage": [json.dumps(c.get("footage", []), sort_keys=True)],
            "renders": [self.file("renders"), *[TUTOR / s for s in c.get("scene", [])]],
            "take": [self.file("take"), self.file("prep")],
            "take_ts": [self.dir / "take" / "events.json", TUTOR / "take_to_ts.py"],
            "render": [*sorted(self.src.glob("*.ts*")), *sorted((REMOTION / "src" / "reel-kit" / "tutorial").glob("*.tsx"))],
            "check": [self.out_mp4],
        }[stage]

    def outputs(self, stage):
        clips = [cut["name"] for src in self.cfg.get("footage", []) for cut in src["cuts"]]
        return {
            "script": [],
            "vo": [self.dir / "vo" / "vo.mp3"],
            "timing": [self.public / "vo.mp3", self.src / "vo.gen.ts"],
            "footage": [self.public / f"{n}.mp4" for n in clips],
            "renders": [self.public / f"{n}.mp4" for n in self.cfg.get("shots", [])],
            "take": [self.dir / "take" / "take.mp4", self.dir / "take" / "events.json"],
            "take_ts": [self.src / "take.gen.ts", self.public / "take.mp4"],
            "render": [self.out_mp4],
            "check": [self.dir / "check" / "report.json"],
        }[stage]

    def digest(self, stage):
        h = hashlib.sha1()
        for item in self.inputs(stage):
            if isinstance(item, Path):
                h.update(item.name.encode())
                if not item.exists():
                    h.update(b"<missing>")
                elif item.stat().st_size > 20_000_000:  # big media: size + mtime is enough
                    h.update(f"{item.stat().st_size}:{int(item.stat().st_mtime)}".encode())
                else:
                    h.update(item.read_bytes())
            else:
                h.update(str(item).encode())
        return h.hexdigest()[:16]

    def why_stale(self, stage, ran):
        if not self.uses(stage):
            return None
        done = self.state["stages"].get(stage, {})
        if done.get("status") != "done":
            return done.get("status") or "never ran"
        missing = [p.name for p in self.outputs(stage) if not p.exists()]
        if missing:
            return "missing " + ", ".join(missing[:3])
        if done.get("hash") != self.digest(stage):
            return "inputs changed"
        after = [n for n in NEEDS.get(stage, []) if n in ran]
        return f"{after[0]} re-ran" if after else None

    def mark(self, stage, status, note=""):
        self.state["stages"][stage] = {"status": status, "hash": self.digest(stage), "note": note,
                                       "at": datetime.now().isoformat(timespec="seconds")}
        self.save()

    def script_sha(self):
        return hashlib.sha1((self.dir / "script.txt").read_bytes()).hexdigest()[:16]

    # ---- stages --------------------------------------------------------------------------------------------
    def script(self):
        text = (self.dir / "script.txt").read_text(encoding="utf-8").strip()
        lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
        words = len(text.split())
        problems = []
        rules = {"min_words": 70, "max_words": 220, "end": "!", **self.cfg.get("script_rules", {})}
        if not rules["min_words"] <= words <= rules["max_words"]:
            problems.append(f"{words} words (wanted {rules['min_words']}-{rules['max_words']})")
        if rules["end"] and not lines[-1].endswith(rules["end"]):
            problems.append(f'the last line is the one CTA and ends on "{rules["end"]}"')
        if "\u2014" in text:
            problems.append("an em dash (he doesn't say those)")
        for i, ln in enumerate(lines, 1):
            print(f"    {i:>2}  {ln}")
        print(f"    {words} words, {len(lines)} lines, about {words / WPS:.0f} s read")
        if problems:
            raise Failed("script.txt: " + "; ".join(problems))
        ok = self.state.get("approved_script") == self.script_sha()
        return f"{words} words, {len(lines)} lines" + ("; approved" if ok else "; NOT yet approved by the creator")

    def vo(self):
        d = self.dir / "vo"
        d.mkdir(exist_ok=True)
        own = self.own_vo()
        if own:  # their own recording: no credits spent, so no approval gate; tighten-vo's defaults suit a raw take
            raw, args = own, self.cfg.get("tighten", [])
        else:
            if self.state.get("approved_script") != self.script_sha():
                raise Waiting("the creator has not approved this script.txt. Show it to him; when he says yes, run "
                              "--approve. (Or record the voiceover yourself and save it as vo/vo-raw.wav.)")
            if not voice_bonus():
                raise Waiting("There is no voice recording for this reel yet. Ask them to record the script and save "
                              "it as vo/vo-raw.wav (.mp3 and .m4a work too). The AI voice is a bonus they switch on "
                              "with /content-studio:bonus-voice.")
            raw, args = d / "vo-eleven.mp3", self.cfg.get("tighten", TIGHTEN_ARGS)
            py(ELEVEN, self.dir / "script.txt", raw, tail=3)
        if args is False:  # "tighten": false in reel.json keeps the pauses exactly as recorded
            sh(["ffmpeg", "-y", "-loglevel", "error", "-i", str(raw), "-vn", str(d / "vo-tight.mp3")])
        else:
            py(TIGHTEN, raw, d / "vo-tight.mp3", *args, tail=4)
        gain = LUFS - loudness(d / "vo-tight.mp3")
        for _ in range(4):  # the limiter takes some loudness back on a peaky recording: correct and re-encode
            # stereo master: Remotion upmixes a mono file 3 dB hot
            sh(["ffmpeg", "-y", "-loglevel", "error", "-i", str(d / "vo-tight.mp3"), "-ac", "2", "-af",
                f"volume={gain:.2f}dB,alimiter=limit=0.89", "-ar", "44100", "-b:a", "192k", str(d / "vo.mp3")])
            lufs = loudness(d / "vo.mp3")
            if abs(lufs - LUFS) <= 0.3:
                break
            gain += LUFS - lufs
        shape = probe(d / "vo.mp3", "format=duration:stream=channels")
        if abs(lufs - LUFS) > 0.6:
            raise Failed(f"vo.mp3 is {lufs} LUFS, wanted {LUFS}")
        return f"vo.mp3 {lufs} LUFS, channels/duration {shape}"

    def timing(self):
        self.public.mkdir(parents=True, exist_ok=True)
        self.src.mkdir(parents=True, exist_ok=True)
        shutil.copy2(self.dir / "vo" / "vo.mp3", self.public / "vo.mp3")
        shutil.copy2(self.dir / "script.txt", self.src / "script.txt")
        npm("transcribe", "--", self.id, tail=3)
        out = npm("measure", "--", self.id, tail=10)
        frames = re.search(r"durationInFrames:\s*(\d+)", (self.src / "vo.gen.ts").read_text(encoding="utf-8"))
        warn = "; CHECK the measure output above" if re.search(r"warn|unmatched|zero", out, re.I) else ""
        return f"vo.gen.ts, {frames.group(1) if frames else '?'} frames{warn}"

    def footage(self):
        self.public.mkdir(parents=True, exist_ok=True)
        keep = self.deliver_dir / "footage"
        keep.mkdir(parents=True, exist_ok=True)
        rows = []
        for src in self.cfg.get("footage", []):
            own = bool(src.get("file"))
            if own:  # a file of the creator's own (library path, or relative to the reel folder)
                video = Path(src["file"]) if Path(src["file"]).is_absolute() else self.dir / src["file"]
                if not video.exists():
                    raise Failed(f"footage file not found: {video}")
            else:
                sys.path.insert(0, str(FINDER))
                import youtube  # the app's downloader: cached, capped at 20 minutes a video
                video = youtube.full_video(src["video"], say=lambda m: print("    " + m))
            for cut in src["cuts"]:
                out = self.public / f"{cut['name']}.mp4"
                sh(["ffmpeg", "-y", "-loglevel", "error", "-ss", str(cut["start"]), "-t", str(cut["secs"]), "-i",
                    str(video), "-an", "-c:v", "libx264", "-crf", "16", "-preset", "slow", "-pix_fmt", "yuv420p",
                    "-r", "60", str(out)])
                kept = f"{self.cfg.get('footage_prefix', self.id)}-{cut['name']}.mp4"
                shutil.copy2(out, keep / kept)
                rows.append([datetime.now().isoformat(timespec="seconds"), cut.get("line", ""), kept,
                             "own" if own else "youtube",
                             "OWN FOOTAGE" if own else "CHECK RIGHTS - commentary use, credit on screen",
                             src.get("title", video.name if own else ""), src.get("creator", ""),
                             "" if own else f"Footage: {src.get('creator', '')}",
                             "" if own else f"https://www.youtube.com/watch?v={src['video']}&t={int(cut['start'])}s",
                             str(video) if own else "", cut["start"], round(cut["start"] + cut["secs"], 2)])
        with open(keep / "credits.csv", "w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            w.writerow("saved_at,beat,file,source,rights,title,creator,credit_line,page_url,media_url,start,end".split(","))
            w.writerows(rows)
        return f"{len(rows)} clips"

    def app_up(self):
        sys.path.insert(0, str(TUTOR))
        from ue_mcp import UnrealMCP
        try:
            UnrealMCP(timeout=20).connect()
        except Exception as ex:  # noqa: BLE001
            raise Waiting(f"Unreal's MCP server is not answering ({type(ex).__name__}). Open the project "
                          f"({self.cfg.get('project', 'YourProject')}) in Unreal and run this again.")

    def renders(self):
        self.app_up()
        py(self.file("renders"), *(self.args.shots or []), tail=10)
        self.public.mkdir(parents=True, exist_ok=True)
        names = self.args.shots or self.cfg.get("shots", [])
        for n in names:
            shutil.copy2(self.dir / "shots" / f"{n}.mp4", self.public / f"{n}.mp4")
        return f"{len(names)} shots"

    def take(self):
        self.app_up()
        py(self.file("prep"), tail=6)
        dry = py(TUTOR / "driver.py", self.file("take"), "--dry", "--out", self.dir / "take", tail=3)
        if "ABORTED" in dry:
            raise Failed("the dry run could not find every target; fix the take plan")
        if not self.args.go:
            raise Waiting("Dry run OK. The take moves the real mouse and keyboard for about a minute: ask the creator "
                          "for a go and hands off (mouse into a screen corner aborts), then run with --go.")
        take = self.dir / "take"
        if (take / "take.mp4").exists():  # keep the last good take until the new one is checked
            prev = take / "prev"
            prev.mkdir(exist_ok=True)
            for n in ("take.mp4", "events.json"):
                if (take / n).exists():
                    shutil.copy2(take / n, prev / n)
        py(self.file("prep"), tail=2)  # the dry run brought Unreal forward; start from the clean state again
        py(TUTOR / "driver.py", self.file("take"), "--go", "--out", take, tail=6)
        meta = json.loads((take / "events.json").read_text(encoding="utf-8"))
        if meta.get("aborted"):
            raise Failed(f"take aborted: {meta.get('error')}")
        return f"{len(meta['events'])} steps, {probe(take / 'take.mp4', 'format=duration')} s"

    def take_ts(self):
        self.src.mkdir(parents=True, exist_ok=True)
        self.public.mkdir(parents=True, exist_ok=True)
        py(TUTOR / "take_to_ts.py", self.dir / "take", self.file("take"), self.src / "take.gen.ts", tail=3)
        shutil.copy2(self.dir / "take" / "take.mp4", self.public / "take.mp4")
        return "take.gen.ts"

    def render(self):
        if not (self.src / "Reel.tsx").exists():
            raise Waiting(f"No edit yet: write {self.src / 'Reel.tsx'} (beats.ts pins shots to VO words and take "
                          f"clicks; src/style has your parts) and register <{self.comp} /> in Root.tsx.")
        if not self.args.no_typecheck:  # only this reel's files: the repo has older projects with their own errors
            p = subprocess.run("npx tsc --noEmit", cwd=REMOTION, shell=True, capture_output=True, text=True,
                               encoding="utf-8", errors="replace")
            mine = [ln for ln in p.stdout.splitlines() if f"src/{self.id}/" in ln or "reel-kit/tutorial/" in ln]
            if mine:
                for ln in mine[:12]:
                    print("    " + ln[:220])
                raise Failed(f"{len(mine)} type errors in the edit")
        npm("render:reel", "--", self.comp, tail=2)
        return f"{self.out_mp4.name}, {probe(self.out_mp4, 'format=duration')} s"

    def check(self, per_sheet=12, sheets=3, width=256):
        from PIL import Image, ImageDraw
        out = self.dir / "check"
        out.mkdir(exist_ok=True)
        secs = float(probe(self.out_mp4, "format=duration"))
        n = per_sheet * sheets
        times = [secs * (i + 0.5) / n for i in range(n)]
        tiles = []
        for i, t in enumerate(times):
            tile = out / f"_{i}.jpg"
            sh(["ffmpeg", "-y", "-loglevel", "error", "-ss", f"{t:.3f}", "-i", str(self.out_mp4), "-frames:v", "1",
                "-vf", f"scale={width}:-2", "-q:v", "3", str(tile)], tail=0)
            im = Image.open(tile).convert("RGB")
            label = f"{t:.1f}s f{round(t * 60)}"
            draw = ImageDraw.Draw(im)
            draw.rectangle((0, 0, 8 + 7 * len(label), 14), fill="black")
            draw.text((3, 1), label, fill="yellow")
            tiles.append(im)
            tile.unlink()
        paths = []
        for s in range(sheets):
            part = tiles[s * per_sheet:(s + 1) * per_sheet]
            cols = 6
            sheet = Image.new("RGB", (cols * width, ((len(part) + cols - 1) // cols) * part[0].height), "black")
            for i, im in enumerate(part):
                sheet.paste(im, ((i % cols) * width, (i // cols) * im.height))
            paths.append(out / f"sheet_{s + 1}.jpg")
            sheet.save(paths[-1], quality=82)
        lufs = loudness(self.out_mp4)
        report = {"render": str(self.out_mp4), "secs": round(secs, 2), "lufs": lufs,
                  "size": probe(self.out_mp4, "stream=width,height,r_frame_rate"), "sheets": [str(p) for p in paths]}
        (out / "report.json").write_text(json.dumps(report, indent=1), encoding="utf-8")
        for p in paths:
            print(f"    look at {p}")
        if abs(lufs - LUFS) > 1.0:
            raise Failed(f"the render is {lufs} LUFS, wanted {LUFS} (is the VO stereo? are the sfx too loud?)")
        return f"{secs:.1f} s, {lufs} LUFS, {sheets} sheets in check/"

    def deliver(self):
        self.deliver_dir.mkdir(parents=True, exist_ok=True)
        name = self.deliver_dir.name
        taken = [int(m.group(1)) for p in self.deliver_dir.glob(f"{name} v*.mp4")
                 if (m := re.fullmatch(rf"{re.escape(name)} v(\d+)\.mp4", p.name))]
        dest = self.deliver_dir / f"{name} v{max(taken, default=0) + 1}.mp4"
        shutil.copy2(self.out_mp4, dest)
        self.state["delivered"] = str(dest)
        self.save()
        return dest


def status(reel):
    ran = set()
    for stage in ORDER:
        if not reel.uses(stage):
            print(f"  {stage:<8} {'not used by this reel':<26}")
            continue
        why = reel.why_stale(stage, ran)
        done = reel.state["stages"].get(stage, {})
        if why:
            ran.add(stage)
        print(f"  {stage:<8} {'STALE: ' + why if why else 'ok':<26} {done.get('note', '')[:120]}")
    ok = reel.state.get("approved_script") == reel.script_sha()
    print(f"  script approved by the creator: {'yes' if ok else 'NO'}")
    if reel.state.get("delivered"):
        print(f"  last delivered: {reel.state['delivered']}")


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("reel", help="the reel folder (holds reel.json)")
    ap.add_argument("--status", action="store_true")
    ap.add_argument("--approve", action="store_true", help="the creator approved script.txt as it is now")
    ap.add_argument("--adopt", action="store_true", help="mark stages whose outputs already exist as done")
    ap.add_argument("--go", action="store_true", help="record the take for real (moves the mouse)")
    ap.add_argument("--only", nargs="+", choices=ORDER, help="run exactly these stages")
    ap.add_argument("--from", dest="start", choices=ORDER, help="force this stage, then whatever follows from it")
    ap.add_argument("--to", choices=ORDER, help="stop after this stage")
    ap.add_argument("--shots", nargs="+", help="with the renders stage: only these shots")
    ap.add_argument("--no-typecheck", action="store_true", help="skip tsc before the render")
    ap.add_argument("--deliver", action="store_true", help='copy the render to "<Reel>/<Reel> vN.mp4"')
    a = ap.parse_args()
    reel = Reel(a.reel, a)

    if a.approve:
        reel.state["approved_script"] = reel.script_sha()
        reel.state["approved_at"] = datetime.now().isoformat(timespec="seconds")
        reel.save()
        print("script.txt marked approved")
    if a.adopt:
        for stage in ORDER:
            if (reel.uses(stage) and all(p.exists() for p in reel.outputs(stage))
                    and reel.state["stages"].get(stage, {}).get("status") != "done"):
                reel.mark(stage, "done", "adopted: made by hand before the Autopilot existed")
                print(f"  adopted {stage}")
    if a.status or a.adopt or (a.approve and not (a.only or a.start)):
        status(reel)
        if not (a.only or a.start or a.deliver) or a.status:
            return

    ran, stop = set(), None
    for stage in ORDER:
        if a.only and stage not in a.only:
            continue
        if a.start and ORDER.index(stage) < ORDER.index(a.start):
            continue
        if not reel.uses(stage):
            continue
        forced = bool(a.only) or stage == a.start
        why = "forced" if forced else reel.why_stale(stage, ran)
        if not why:
            print(f"[{stage}] ok")
        else:
            print(f"[{stage}] running ({why})")
            try:
                note = getattr(reel, stage)()
            except Waiting as ex:
                reel.mark(stage, "waiting", str(ex))
                stop = f"[{stage}] WAITING: {ex}"
            except Failed as ex:
                reel.mark(stage, "failed", str(ex))
                stop = f"[{stage}] FAILED: {ex}"
            else:
                reel.mark(stage, "done", note or "")
                ran.add(stage)
                print(f"[{stage}] done: {note}")
        if stop or stage == a.to:
            break
    if stop:
        print(stop)
        sys.exit(2)
    if a.deliver:
        print(f"delivered: {reel.deliver()}")


if __name__ == "__main__":
    main()
