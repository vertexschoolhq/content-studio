"""Autopilot: one idea in, a finished reel package out.

research (videos that explain it, official media, a no-commentary gameplay video) -> script (the creator's
VOICE.md rules, facts only from the sources, voice-checked, one fix pass) -> beats + storyboard prompts ->
a footage search per line -> Claude as editor picks the picture for every beat -> the app cuts clips,
grabs stills for pop-up cards and the look-vs-build compare, saves everything with credits -> gameplay bed
under the cards -> placeholder VO -> render -> PRODUCTION.md.

Editing rules come from the creator's own src/reel-kit/EDITING.md, learned from their reels and their notes.
A few fixed rules stay in the editor prompt: show what each line says, never reuse footage, label examples.

Progress and results live in <Reel>/footage/autopilot.json so the page can follow along. Everything it
makes is ordinary Storyboard data: the creator edits any of it in the Storyboard tab and re-renders. The first
draft script is kept (draft_script) so his rewrites can be compared and learned from later.
"""

import concurrent.futures as cf
import hashlib
import json
import re
import shutil
import subprocess
from datetime import datetime
from pathlib import Path

import engine
import glossary
import rejects
import look
import storyboard
import talkscan
import youtube
from engine import ApiError

STEPS = ["Research", "Script", "Voice check", "Approve script", "Storyboard", "Shots", "Look check", "Voice", "Render", "Package"]
WPS = 3.3          # the creator's measured reading speed, words per second
HOOK_WORDS = 33    # roughly the first 10 seconds: moving footage only, never a card
HOOK_NEED = "moving footage that clearly shows what the reel is about"
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

SCRIPT_SYSTEM = """You write Instagram Reel voiceover scripts for the creator,
in the creator's voice. His rules and his best scripts are below; follow them exactly.

{voice}

Facts: use ONLY what the source snippets below support (they are transcripts of real videos about this
topic). Never invent numbers, names, dates or studio claims. If a production number isn't in the sources,
explain the production reason in words instead.
Length, ending, call to action and caption style: follow the creator's rules above. Where they say nothing,
write 100-125 words, one sentence per line of thought, and end with one call to action (if a keyword is given
here, use it exactly: {kw}). Also write the Instagram caption the way the creator's rules describe.
Reply with JSON only, no prose, no code fences:
{"title": "<3-5 word reel name>", "script": "<the voiceover>", "caption": "<instagram caption without hashtags>",
"hashtags": ["#GameArt", "..."]}"""

FIX_SYSTEM = """You revise one Instagram Reel voiceover script to fix the listed problems against the creator's
voice rules (below). Change only what the problems need; keep everything else word for word, keep the facts
limited to the sources, keep the last-line CTA exactly. Reply with JSON only: {"script": "<revised>"}

{voice}"""

EDITOR_SYSTEM = """You are the editor of a vertical Instagram Reel for the creator: full-frame footage, one word of
caption at a time. For every beat choose what is on screen. The picture must SHOW WHAT THAT LINE SAYS: if the
line names a tool, show that tool; if it says "the back of the character", show a back view or a turnaround; if
it talks about the game's camera or how it looks in play, show gameplay. Screen proof after every claim.

Choices ("use"):
- "clip": moving footage from a YouTube moment (ref Y#, B#x = moments found for that exact line, or D# = a
  stretch of the studio's talk where the system is shown running).
  "start" = seconds into that video (default 1 s before the moment).
- "gameplay": no-commentary gameplay with the character in the centre (ref G#).
- "media": an official trailer (ref M# that is a video).
- "card": a still that pops up as a card over the footage, with a 1-2 word "label" chip (the thing it
  shows). ref = an image M#, or a Y#/B#x/G# moment (a still is grabbed from it at "start").
- "compare": two cards at once for a line that contrasts two things (the look vs the build, 2D vs 3D,
  before vs after): "ref" + "label" for the top card, "ref2" + "label2" for the bottom card.
- "text": the line on its own as a text card (only where the creator's rules ask for one).
- "diagram": a Remotion motion graphic over gameplay, for a line about an invisible system (a grid or volume
  around the player, a budget, data moving between parts) when no studio footage shows it. Give "label" (the
  1-2 word term), "title" (under 8 words) and "chips" (up to 3 one-word items, comma-separated). No ref.
- "end": the CTA line (the end card covers it).

Fixed rules (everything else comes from the creator's own editing rules, below):
1. Beat 1 is moving footage, never a still.
2. Lines that explain how something works get the moment where it is shown running.
3. A term the script names is on screen when it is said. If the subject's own footage does not show it, use a
   clear example from elsewhere as a "card" labelled "EXAMPLE: <TERM>" (under 24 characters), never passed off
   as the subject's own. Never AI art.
4. Never reuse footage: every beat is a different moment (same video at least 10 s apart; a trailer at most twice
   and never its first seconds, which are logos). A line naming a player action shows that action in gameplay; a
   line listing things in the world shows the environment reacting (wide gameplay), not an idle character.
Reply with JSON only: {"beats": [{"beat": 1, "use": "...", "ref": "", "start": 0, "label": "",
"ref2": "", "label2": ""}]}"""


def fill(template, **values):
    """str.format would choke on braces inside VOICE.md; plain replacement doesn't."""
    for k, v in values.items():
        template = template.replace("{" + k + "}", v)
    return template


def state_path(home):
    return home / "footage" / "autopilot.json"


def load_state(home):
    p = state_path(home)
    try:
        return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None
    except json.JSONDecodeError:
        return None


class Run:
    """The autopilot.json the page polls: one entry per step, plus results as they arrive."""

    def __init__(self, home, params, state=None):
        self.home = home
        if state:  # resuming after the creator approved the script: keep the steps already done
            self.s = state
            self.s.update(state="working", error="")
            self.write()
            return
        self.s = {"params": params, "started": datetime.now().isoformat(timespec="seconds"),
                  "state": "working", "steps": [{"name": n, "state": "todo", "note": ""} for n in STEPS],
                  "shots": [], "error": ""}
        self.write()

    def write(self):
        p = state_path(self.home)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(self.s, indent=1), encoding="utf-8")

    def step(self, name, state, note=""):
        for st in self.s["steps"]:
            if st["name"] == name:
                st.update(state=state, note=str(note)[:300])
        self.write()

    def set(self, **kw):
        self.s.update(kw)
        self.write()


# ---------------------------------------------------------------- footage pools ---

def candidates(research):
    """Numbered moments (Y#) and official media (M#) from the topic research."""
    ys, ms = [], []
    for v in (research.get("youtube") or {}).get("videos", []):
        if not v.get("best"):
            continue
        for m in v.get("moments", [])[:4]:
            ys.append({"ref": f"Y{len(ys) + 1}", "vid": v["id"], "title": v["title"], "channel": v["channel"],
                       "t": m["t"], "text": m["text"]})
        if len(ys) >= 16:
            break
    for it in research.get("media", []):
        # Store headers, logos and box art are wide banners with text: cropped to 9:16 they read as a
        # broken still (the first Hades run opened on half a logo). Screenshots, trailers, images only.
        if it.get("label") in ("header", "logo", "grid", "hero"):
            continue
        if it.get("media") and not it.get("watch_only") and it.get("kind") in ("image", "video"):
            ms.append({**it, "ref": f"M{len(ms) + 1}"})
        if len(ms) >= 12:
            break
    return ys, ms


def gameplay_source(game):
    """A no-commentary gameplay video (not a trailer or review) and 8 spread-out moments in it."""
    vids = youtube.search_many([f"{game} gameplay no commentary", f"{game} gameplay walkthrough 4K",
                                f"{game} walkthrough no commentary", f"{game} 10 minutes gameplay no commentary"], 8)
    words = youtube.terms_of(game)
    # the creator (God of War Wind v3): ~10 minutes of gameplay is plenty. Prefer videos closest to 10 min (5-20 min);
    # nothing over 20 min (it would have to be downloaded whole).
    vids = sorted(vids, key=lambda v: (not 300 <= (v.get("duration") or 0) <= 1200, abs((v.get("duration") or 0) - 600)))
    # The word right after the game's name must be generic ("God of War Gameplay", "God of War (2018)"); anything
    # else is usually another game in the series ("God of War III", "God of War Ragnarok", "God of War Laufey").
    generic = {"gameplay", "walkthrough", "part", "full", "game", "no", "4k", "pc", "ps4", "ps5", "pro", "remastered",
               "2018", "2022", "ambient", "walk", "map", "boss", "combat", "all", "first", "opening", "intro", "hd",
               "60fps", "1080p", "the", "free", "roam", "exploration", "playthrough", "longplay", "100"}
    after = re.compile(re.escape(game.lower()) + r"[\s\-:|\[\]()]*([a-z0-9']+)") if game else None
    for v in vids:
        title = v["title"].lower()
        m_after = after.search(title) if after else None
        if m_after and m_after.group(1) not in generic:
            continue
        # Only videos the app may download whole (youtube.MAX_FULL_SECS, the creator's 20-minute rule): there's no section
        # cutting, so a longer one crashed the Shots step (Firewatch Fog: "First 20 Minutes of Gameplay" was 0.3 h).
        if (240 <= (v.get("duration") or 0) <= youtube.MAX_FULL_SECS and ("gameplay" in title or "walkthrough" in title)
                and not re.search(r"trailer|review|reaction|explained|tier list", title)
                and (not words or youtube._hits(v["title"], words))):
            d = v["duration"]
            gs = [{"ref": f"G{k + 1}", "vid": v["id"], "title": v["title"], "channel": v["channel"],
                   "t": round(d * (0.06 + 0.07 * k), 1),
                   "text": "no-commentary gameplay, character in the centre"} for k in range(13)]
            return v, gs
    return None, []


def line_moments(subject, beats, research, say):
    """Moments for each line on its own (B<beat><letter>): first in the videos already captioned,
    then a fresh search for that line's storyboard search words."""
    known = [v for v in (research.get("youtube") or {}).get("videos", []) if v.get("best")][:8]

    def one(i_b):
        i, b = i_b
        query = f"{b.get('search') or ''} {b['text']}"
        terms = youtube.terms_of(query)
        found = []
        for v in known:
            for m in youtube.moments(youtube.captions(v["id"]), terms, top=2):
                found.append((m["score"], v, m))
        if b.get("search") and b.get("mode") in ("aaa", "tools"):
            try:
                fresh = youtube.with_moments(youtube.search_many([f"{subject} {b['search']}"], 4), query, limit=4)
                for v in fresh["videos"]:
                    for m in v.get("moments", [])[:2]:
                        found.append((m["score"], v, m))
            except ApiError:
                pass
        found.sort(key=lambda x: -x[0])
        out, seen = [], set()
        for _, v, m in found:
            key = (v["id"], round(m["t"] / 10))
            if key in seen:
                continue
            seen.add(key)
            out.append({"ref": f"B{i + 1}{'abc'[len(out)]}", "vid": v["id"], "title": v["title"],
                        "channel": v["channel"], "t": m["t"], "text": m["text"]})
            if len(out) == 3:
                break
        return out

    say("Searching footage for every line (~40 s)")
    with cf.ThreadPoolExecutor(max_workers=4) as pool:
        per_line = list(pool.map(one, list(enumerate(beats))))
    return [m for line in per_line for m in line]


def ffprobe_path():
    ff = engine.ffmpeg_path()
    side = Path(ff).with_name("ffprobe" + Path(ff).suffix) if ff else None  # ffprobe ships next to ffmpeg
    return str(side) if side and side.exists() else (shutil.which("ffprobe") or "ffprobe")


def duration_of(path):
    probe = ffprobe_path()
    try:
        r = subprocess.run([probe, "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
                           capture_output=True, text=True, timeout=30, creationflags=NO_WINDOW)
        return float(r.stdout.strip() or 0)
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return 0.0


def is_dark(path, limit=28, black=16):
    """Mostly black: the first frame is black (a fade-in, the cut lands on it first) or the average
    brightness (0-255) of frames across the clip is below `limit`."""
    ff, dur = engine.ffmpeg_path(), duration_of(path)
    if not ff or not dur:
        return False
    lum = []
    for at in (0.05, dur * 0.15, dur * 0.5, dur * 0.85):
        r = subprocess.run([ff, "-nostdin", "-ss", f"{at:.2f}", "-i", str(path), "-frames:v", "1",
                            "-vf", "scale=64:-2,signalstats,metadata=print:key=lavfi.signalstats.YAVG",
                            "-f", "null", "-"], capture_output=True, text=True, timeout=60, creationflags=NO_WINDOW)
        m = re.search(r"YAVG=([\d.]+)", r.stderr)
        if m:
            lum.append(float(m.group(1)))
    return bool(lum) and (lum[0] < black or sum(lum) / len(lum) < limit)


def grab_still(vid, t, out, say):
    """A 1280px still from a YouTube moment, for a pop-up card."""
    src = youtube.full_video(vid, say)
    out.unlink(missing_ok=True)
    r = subprocess.run([engine.ffmpeg_path(), "-nostdin", "-v", "error", "-ss", f"{max(0.0, t):.2f}", "-i", str(src),
                        "-frames:v", "1", "-vf", "scale=1280:-2", "-y", str(out)],
                       capture_output=True, timeout=120, creationflags=NO_WINDOW)
    if r.returncode or not out.exists():
        raise ApiError("Couldn't grab a still from that moment.")
    return out


# --------------------------------------------------------------------------- run ---

def resume_path(home):
    return home / "footage" / "autopilot_resume.json"


def run(ctx, home, params, say, approved=None):
    """ctx: callables from app.py (research, claude, save, write_credit, voice_rules, repo)."""
    resume = resume_path(home)
    if approved is None:
        r = Run(home, params)
        rejects.start(home, f"Autopilot: {params.get('game') or params.get('tool') or ''} {params.get('feature') or ''}".strip())
    else:  # the creator approved (and maybe edited) the script: pick up where the run stopped
        r = Run(home, params, load_state(home))
        params = r.s["params"]
        rejects.resume(home)
    current = "Research"
    try:
        if approved is None:
            # 1. Research --------------------------------------------------------------------------
            say("Researching: videos that explain it, official media, gameplay (~40 s)")
            r.step(current, "working")
            mode = params["mode"]
            subject = params["game"] if mode == "aaa" else params["tool"]
            with cf.ThreadPoolExecutor(max_workers=2) as pool:
                fut_r = pool.submit(lambda: ctx.aaa(params["game"], params["feature"],
                                                    talkscan.also_with_demo(params.get("also", "")),
                                                    params.get("talk", ""))
                                    if mode == "aaa" else ctx.tools(params["tool"], params["feature"], params.get("also", "")))
                fut_g = pool.submit(lambda: gameplay_source(params["game"]) if mode == "aaa" else (None, []))
                research, (gvid, gs) = fut_r.result(), fut_g.result()
            ys, ms = candidates(research)
            if not ys:
                raise ApiError("No video explains this feature, so there's nothing reliable to script from. "
                               "Try other words in 'Also listen for', or another idea.")
            r.step(current, "done", f"{len(ys)} explaining moments, {len(ms)} official images/trailers"
                   + (f", gameplay: {gvid['title'][:50]}" if gvid else ", no gameplay video found"))
            r.set(sources=[{k: y[k] for k in ("ref", "vid", "title", "channel", "t")} for y in ys])

            # 2. Script ----------------------------------------------------------------------------
            current = "Script"
            say("Writing the script to your voice rules (~40 s)")
            r.step(current, "working")
            voice = ctx.voice_rules()
            kw = re.sub(r"[^A-Z0-9]", "", (params.get("keyword") or "").upper()) or \
                re.sub(r"[^A-Z0-9]", "", (params.get("feature") or "GUIDE").split()[0].upper())[:12] or "GUIDE"
            sources = "\n".join(f"[{y['ref']}] {y['channel']} - {y['title']} @ {int(y['t'] // 60)}:{int(y['t'] % 60):02d}: "
                                f"{y['text']}" for y in ys)
            terms = glossary.find(ctx.glossary(), " ".join(str(params.get(k) or "") for k in ("feature", "angle", "also"))
                                  + " " + " ".join(y["text"] for y in ys))
            prompt = (f"Topic: {subject}: {params['feature']}. "
                      + (f"Angle: {params['angle']}. " if params.get("angle") else "")
                      + (f"Lead into: {params['program']}. " if params.get("program") not in (None, "", "Best fit") else "")
                      + f"\n\nSource snippets:\n{sources}"
                      + (f"\n\nThe creator's glossary for terms in this topic (use these meanings; name a term, then "
                         f"explain it):\n{glossary.brief(terms, ('what it is', 'why it is used'))}" if terms else ""))
            out = ctx.claude(fill(SCRIPT_SYSTEM, voice=voice, kw=kw), prompt, 180)
            script = str(out.get("script") or "").strip()
            if len(script.split()) < 40:
                raise ApiError("The script came back too short. Run Autopilot again.")
            r.step(current, "done", f"{len(script.split())} words, about {round(len(script.split()) / WPS)} s")
            r.set(title=str(out.get("title") or ""), draft_script=script, caption=str(out.get("caption") or ""),
                  hashtags=[h for h in out.get("hashtags") or [] if isinstance(h, str)][:12], keyword=kw)

            # 3. Voice check (one fix pass) --------------------------------------------------------
            current = "Voice check"
            say("Checking the script against VOICE.md")
            r.step(current, "working")
            used = glossary.brief(glossary.find(ctx.glossary(), script), ("what it is", "why it is used"))
            check = storyboard.check_script(script, voice, lambda s, p: ctx.claude(s, p, 150), used)
            for f in check["flags"]:
                rejects.add("script check", f.get("quote", ""), f.get("note", ""), rule=f.get("rule"))
            if check["flags"]:
                problems = "\n".join(f"- \"{f.get('quote', '')}\": {f.get('note', '')}" for f in check["flags"])
                fixed = str(ctx.claude(fill(FIX_SYSTEM, voice=voice),
                                       f"Problems:\n{problems}\n\nScript:\n{script}\n\nSources:\n{sources}", 150
                                       ).get("script") or "").strip()
                if len(fixed.split()) >= 40:
                    script = fixed
            r.step(current, "done", f"{len(check['flags'])} flag(s) fixed" if check["flags"] else "clean")
            r.set(script=script, check=check)

            # 3b. Stop for the creator's approval: footage is ~70% of a run's tokens, so it waits for a locked script.
            if params.get("approve_script", True):
                resume.write_text(json.dumps({"research": research, "gvid": gvid, "gs": gs, "kw": kw}),
                                  encoding="utf-8")
                r.step("Approve script", "waiting", "Read the script, edit any line, then press Approve")
                r.set(state="waiting_script")
                say("Script ready: approve it to start the footage search")
                return f"Script ready for approval: {home.name}"
        else:
            saved = json.loads(resume.read_text(encoding="utf-8"))
            research, gvid, gs, kw = saved["research"], saved["gvid"], saved["gs"], saved["kw"]
            mode = params["mode"]
            subject = params["game"] if mode == "aaa" else params["tool"]
            ys, ms = candidates(research)
            voice = ctx.voice_rules()
            sources = "\n".join(f"[{y['ref']}] {y['channel']} - {y['title']} @ {int(y['t'] // 60)}:{int(y['t'] % 60):02d}: "
                                f"{y['text']}" for y in ys)
            script = approved.strip()
            if len(script.split()) < 20:
                raise ApiError("The approved script is too short.")
            edited = script != (r.s.get("script") or "")
            r.set(script=script, approved_script=script, script_edited=edited)
            r.step("Approve script", "done", "approved with your edits" if edited else "approved as written")

        # 4. Storyboard ------------------------------------------------------------------------
        current = "Storyboard"
        say("Making beats and storyboard prompts (~30 s)")
        r.step(current, "working")
        story = storyboard.load(home)
        # The end card is the creator's call (Storyboard tab), so Autopilot never adds one.
        story.update(look="fullframe", keyword=kw, headline=[], flip={"struck": "", "word": ""}, end_card="none")
        story = storyboard.resplit(home, story, script)
        story = storyboard.suggest_shots(ctx.repo(), home, story, lambda s, p: ctx.claude(s, p, 180))
        story = storyboard.save(home, storyboard.text_keys(story, lambda s, p: ctx.claude(s, p, 90)))
        r.step(current, "done", f"{len(story['beats'])} beats")

        # 5. Shots -----------------------------------------------------------------------------
        current = "Shots"
        r.step(current, "working")
        bs = line_moments(subject, story["beats"], research, say)
        # The studio's talk, looked at once (cached per talk): the stretches that show the system running.
        ds = talkscan.demo_moments(ctx, ys, f"{subject}: {params['feature']}", say)
        r.set(demo_moments=talkscan.shown(ds))
        say("Choosing the picture for every line (~40 s)")
        fmt = lambda x: f"{x['ref']}: {x['channel']} - {x['title'][:60]} @ {x['t']:.0f}s: {x['text'][:150]}"  # noqa: E731
        listing = (talkscan.listing(ds) + "Topic moments:\n" + "\n".join(fmt(y) for y in ys)
                   + "\n\nMoments found for each line:\n" + "\n".join(fmt(b) for b in bs)
                   + "\n\nGameplay (character centred):\n" + ("\n".join(f"{g['ref']}: gameplay @ {g['t']:.0f}s" for g in gs) or "none")
                   + "\n\nOfficial media:\n" + "\n".join(f"{m['ref']}: {m.get('label') or m['kind']} "
                                                        f"({'video' if m['kind'] == 'video' else 'still'}) - {m.get('title', '')}" for m in ms))
        beats = story["beats"]
        words_before, acc = [], 0
        for b in beats:
            words_before.append(acc)
            acc += len(b["text"].split())
        gl = ctx.glossary()
        shows = {i + 1: glossary.on_screen(gl, b["text"]) for i, b in enumerate(beats)}
        beats_txt = "\n".join(f"{i + 1}. (~{words_before[i] / WPS:.0f}s) {b['text']}  [brief: {b.get('prompt', '')}]"
                              + (f"  [glossary: {shows[i + 1]}]" if shows[i + 1] else "")
                              for i, b in enumerate(beats))
        editor = EDITOR_SYSTEM + "\n\nThe creator's editing rules, learned from his revisions (follow them):\n" \
            + ctx.editing_rules()
        picks = [p for p in ctx.claude(editor, f"Beats:\n{beats_txt}\n\n{listing}", 180).get("beats") or []
                 if isinstance(p, dict)]
        by_ref = {x["ref"]: x for x in ds + ys + bs + gs + ms}
        enforce_hook(picks, beats, words_before, by_ref, gs, ms)
        spread_gameplay(picks, gs, by_ref)

        made = []
        used_g = {str(p.get("ref")) for p in picks if str(p.get("ref") or "").startswith("G")}
        for pk in picks:
            try:
                i = int(pk.get("beat")) - 1
            except (TypeError, ValueError):
                continue
            if not 0 <= i < len(beats):
                continue
            out = place(ctx, home, beats, i, pk, by_ref, say)
            # A clip that's mostly black (a fade-in, a loading screen) is no shot: try again once.
            if out.get("file") and out["use"] in ("gameplay", "clip") and is_dark(home / "footage" / out["file"]):
                say(f"Beat {i + 1}: that moment is dark, trying another")
                if out["use"] == "gameplay":
                    g = next((g["ref"] for g in gs if g["ref"] not in used_g), None)
                    if g:
                        used_g.add(g)
                        pk["ref"] = g
                        out = place(ctx, home, beats, i, pk, by_ref, say)
                else:
                    pk["start"] = out.get("start", 0) + 6
                    out = place(ctx, home, beats, i, pk, by_ref, say)
            made.append(out)
        if gvid:  # gameplay under every card, so a still never sits on a dead frame
            say("Cutting the gameplay bed")
            secs = min(110.0, len(script.split()) / 2.1 + 8)  # the placeholder voice reads ~2.2 words/s
            start = round(gvid["duration"] * 0.3, 1)
            bed = f"bed_gameplay_{hashlib.sha1(gvid['id'].encode()).hexdigest()[:4]}.mp4"
            youtube.cut(gvid["id"], start, start + secs, home / "footage" / bed, say)
            ctx.write_credit(home / "footage", 0, bed, {"source": "youtube", "title": gvid["title"],
                             "creator": gvid["channel"], "page": f"https://www.youtube.com/watch?v={gvid['id']}&t={int(start)}s",
                             "start": f"{start:.1f}", "end": f"{start + secs:.1f}"})
            story["bed"] = {"file": bed, "in": 0}
        story["beats"] = beats
        story["seen"] = sorted({f["file"] for f in storyboard.footage(home)})
        storyboard.save(home, story)
        got = sum(1 for m in made if m.get("file"))
        uses = sorted({m["use"] for m in made})
        r.step(current, "done", f"{got} shots ({', '.join(uses)})" + (" + gameplay bed" if gvid else ""))
        r.set(shots=sorted(made, key=lambda m: m["beat"]))

        # 5b. Look check: Claude looks at every shot, and re-finds the ones that don't show their line.
        current = "Look check"
        r.step(current, "working")
        hook = {i + 1 for i in range(len(beats)) if words_before[i] < HOOK_WORDS}
        again = storyboard.reused_beats(home, {"beats": beats})  # never reuse footage (EDITING.md)
        for n in again:
            rejects.add("picture check", f"beat {n}: {beats[n - 1]['text'][:60]}",
                        "repeats a moment another beat uses, or a trailer's opening logos", beat=n)
        if again:
            say(f"Beats {', '.join(map(str, again))} repeat footage; finding new moments")
        fixed, bad = review(ctx, home, beats, made, say, hook=hook, force=set(again),
                            context=f"This reel is about {subject}." + (
                                " Its source is a talk by one of the game's artists: that talk's footage (the artist's "
                                "own demo sculpts and tool recordings) is the right picture for lines about what the "
                                "artist does, even when it shows no part of the game." if params.get("talk") else ""),
                            needs={n: h for n, h in shows.items() if h},
                            sources={n: line_sources(n, bs, ys) for n in range(1, len(beats) + 1)})
        story["beats"] = beats
        story["seen"] = sorted({f["file"] for f in storyboard.footage(home)})
        storyboard.save(home, story)
        r.set(shots=sorted(made, key=lambda m: m["beat"]))
        r.step(current, "done", look_note(made, fixed, bad))

        # 6. Voice -----------------------------------------------------------------------------
        current = "Voice"
        say("Placeholder voice (you'll record the real one)")
        r.step(current, "working")
        storyboard.placeholder_vo(home, storyboard.load(home))
        r.step(current, "done", "Windows placeholder voice; replace it with your recording in Storyboard")

        # 7. Render ----------------------------------------------------------------------------
        current = "Render"
        r.step(current, "working")
        storyboard.render(ctx.repo(), home, say)
        story = storyboard.load(home)
        r.step(current, "done", (story.get("render") or {}).get("file", ""))
        r.set(render=story.get("render"))

        # 8. Package ---------------------------------------------------------------------------
        current = "Package"
        r.step(current, "working")
        storyboard.remotion_prompt(home, story, storyboard.plan(home, story))
        write_production(home, r.s, story)
        # Autopilot's render is v1, so the first Revise becomes v2 and never overwrites it.
        versions = story.get("versions") or []
        if not versions and (story.get("render") or {}).get("file"):
            shutil.copy2(home / story["render"]["file"], home / f"{home.name} v1.mp4")
            storyboard.update_server_fields(home, versions=[{"n": 1, "file": f"{home.name} v1.mp4",
                                                             "at": datetime.now().isoformat(timespec="seconds"),
                                                             "notes": "Autopilot first draft"}])
        _, n_rej = rejects.report(home)
        r.step(current, "done", f"PRODUCTION.md, REMOTION_PROMPT.md and REJECTED.md ({n_rej} rejections to review) "
                                f"in the reel folder")
        r.set(state="done")
        return f"Autopilot finished: {home.name}"
    except Exception as e:
        r.step(current, "error", str(e))
        r.set(state="error", error=str(e)[:300])
        raise


def enforce_hook(picks, beats, words_before, by_ref, gs, ms):
    """Rule 1 in code, not just in the prompt: the first ~10 s move. Beat 1 = trailer if the editor
    chose something still; later hook beats that got a card become gameplay."""
    trailer = next((m for m in ms if m["kind"] == "video"), None)
    spare = iter(g["ref"] for g in gs)
    for p in picks:
        try:
            i = int(p.get("beat")) - 1
        except (TypeError, ValueError):
            continue
        if not 0 <= i < len(beats) or words_before[i] >= HOOK_WORDS:
            continue
        ref = by_ref.get(str(p.get("ref") or ""))
        still = p.get("use") in ("card", "compare") or (p.get("use") == "media" and ref and ref.get("kind") != "video")
        if not still:
            continue
        if i == 0 and trailer:
            p.update(use="media", ref=trailer["ref"])
        elif ref and "vid" in ref and not ref["ref"].startswith("G"):
            p.update(use="clip")  # the supporting moment itself, moving: better than generic gameplay
        else:
            g = next(spare, None)
            if g:
                p.update(use="gameplay", ref=g)


def spread_gameplay(picks, gs, by_ref=None):
    """No identical visuals: each gameplay moment once, and a topic/line moment
    that repeats one already used (same video within 20 s) becomes unused gameplay instead."""
    used, pool = set(), [g["ref"] for g in gs]
    seen_moments = []
    for p in sorted((p for p in picks if p.get("use") == "clip"), key=lambda p: str(p.get("beat")).zfill(3)):
        x = (by_ref or {}).get(str(p.get("ref") or ""))
        if not x or "vid" not in x or x["ref"].startswith("G"):
            continue
        if any(v == x["vid"] and abs(t - x["t"]) < 20 for v, t in seen_moments):
            p.update(use="gameplay", ref=next((g for g in pool if g not in used), p["ref"]))
            used.add(p["ref"])
        else:
            seen_moments.append((x["vid"], x["t"]))

    def order(p):
        try:
            return int(p.get("beat"))
        except (TypeError, ValueError):
            return 999

    for p in sorted(picks, key=order):
        for key in ("ref", "ref2"):
            ref = str(p.get(key) or "")
            if not ref.startswith("G"):
                continue
            if ref in used:
                ref = next((g for g in pool if g not in used), ref)
                p[key] = ref
            used.add(ref)


def place(ctx, home, beats, i, pk, by_ref, say):
    """Make the files for one beat's pick and put them on the beat."""
    b = beats[i]
    use = pk.get("use")
    ref = by_ref.get(str(pk.get("ref") or ""))
    base = {"beat": i + 1, "use": use, "line": b["text"]}
    if use == "text":
        b.update(shots=[], treatment="title", layout="")
        return {**base, "use": "text card"}
    if use == "diagram":  # drawn in Remotion over the gameplay bed (Storyboard.tsx DiagramShot)
        spec = " | ".join(str(pk.get(k) or "").replace("|", "/").strip()[:60] for k in ("label", "title", "chips"))
        b.update(shots=[], treatment="drawn-diagram", prompt=spec, layout="")
        return {**base, "use": "diagram"}
    if use == "end" or not ref:
        b.update(shots=[], layout="")
        return {**base, "use": "end card" if use == "end" else "holds previous"}
    secs = min(12.0, max(3.0, len(b["text"].split()) / WPS + 1.5))

    def start_of(x, key="start"):
        """The editor's start, unless it's missing or 0 (its default): then the moment itself.
        Gameplay always uses its own spread-out time, or every gameplay shot opens on 0:00."""
        if "t" not in x:  # official media (M#) has no timeline
            return 0.0
        if x["ref"].startswith("G"):
            return x["t"]
        try:
            s = float(pk.get(key))
        except (TypeError, ValueError):
            s = 0.0
        return s if s > 0 else max(0.0, x["t"] - 1)

    def credit(name, x, start, end=None):
        ctx.write_credit(home / "footage", i + 1, name, {
            "source": "youtube", "title": x["title"], "creator": x["channel"],
            "page": f"https://www.youtube.com/watch?v={x['vid']}&t={int(start)}s",
            "start": f"{start:.1f}", "end": f"{end:.1f}" if end else ""})

    def still(x, start, tag):
        """A card image: an official still (M#) or a frame grabbed from a moment."""
        if "vid" in x:
            name = f"beat{i + 1}_still_{hashlib.sha1((x['vid'] + str(start) + tag).encode()).hexdigest()[:4]}.png"
            say(f"Beat {i + 1}: grabbing a still from {x['ref']}")
            grab_still(x["vid"], start + 1, home / "footage" / name, say)
            credit(name, x, start + 1)
            return name, f"{x['channel']}: {x['title']}", f"https://www.youtube.com/watch?v={x['vid']}&t={int(start)}s"
        item = {k: v for k, v in x.items() if k != "ref"}
        return ctx.save({"reel": home.name, "beat": i + 1, "item": item})["file"], \
            f"{item.get('site', '')}: {item.get('title', '')}", item.get("page", "")

    try:
        if use in ("card", "compare") and (ref.get("kind") == "image" or "vid" in ref):
            name, src, link = still(ref, start_of(ref), "a")
            shots = [{"file": name, "in": 0, "out": None, "label": str(pk.get("label") or "")[:24]}]
            out = {**base, "file": name, "source": src, "link": link, "rights": "CHECK RIGHTS"}
            ref2 = by_ref.get(str(pk.get("ref2") or ""))
            if use == "compare" and ref2 and (ref2.get("kind") == "image" or "vid" in ref2):
                name2, src2, _ = still(ref2, start_of(ref2, "start2"), "b")
                shots.append({"file": name2, "in": 0, "out": None, "label": str(pk.get("label2") or "")[:24]})
                out["source"] += f" / {src2}"
                b["layout"] = "compare"
            else:
                b["layout"] = ""
                out["use"] = "card"
            b["shots"] = shots
            return out
        b["layout"] = ""
        if "vid" in ref:  # moving footage: a topic/line moment or gameplay
            start = start_of(ref)
            name = f"beat{i + 1}_{'gameplay' if ref['ref'].startswith('G') else 'youtube'}_" \
                   f"{hashlib.sha1((ref['vid'] + str(start)).encode()).hexdigest()[:4]}.mp4"
            # A live tool recording from the talk scan (a D# with "speed") plays as a timelapse: more source, sped up.
            speed = float(ref.get("speed") or 1.0)
            end = start + min(secs * speed, 175.0)
            say(f"Beat {i + 1}: cutting {ref['ref']}" + (f" as a {speed:.0f}x timelapse" if speed > 1 else ""))
            youtube.cut(ref["vid"], start, end, home / "footage" / name, say, speed=speed)
            credit(name, ref, start, end)
            b["shots"] = [{"file": name, "in": 0, "out": None, "label": ""}]
            return {**base, **({"speed": speed} if speed > 1 else {}),
                    "use": "gameplay" if ref["ref"].startswith("G") else "clip", "file": name,
                    "start": start, "source": f"{ref['channel']}: {ref['title']}",
                    "link": f"https://www.youtube.com/watch?v={ref['vid']}&t={int(start)}s",
                    "at": f"{int(start // 60)}:{int(start % 60):02d}", "rights": "CHECK RIGHTS"}
        # Official media: a trailer (moving) or a still that becomes a card.
        say(f"Beat {i + 1}: saving {ref.get('label') or ref['kind']} (trailers take ~30 s)")
        item = {k: v for k, v in ref.items() if k != "ref"}
        name = ctx.save({"reel": home.name, "beat": i + 1, "item": item})["file"]
        # Trailers open on publisher/ratings logos and title art: start 20% in (at least 6 s).
        skip = max(6.0, round(0.2 * duration_of(home / "footage" / name), 1)) if ref.get("kind") == "video" else 0
        b["shots"] = [{"file": name, "in": skip, "out": None, "label": str(pk.get("label") or "")[:24]}]
        return {**base, "use": "trailer" if ref.get("kind") == "video" else "card", "file": name,
                "source": f"{item.get('site', '')}: {item.get('title', '')}", "link": item.get("page", ""),
                "rights": "CHECK RIGHTS"}
    except ApiError as e:
        return {**base, "use": "failed", "error": str(e)[:160]}


def beat_secs(b):
    """How long the beat is on screen: measured from the voiceover when the reel is timed (b["_secs"], set by
    set_timed_secs; never saved), else estimated from the words."""
    return b.get("_secs") or min(12.0, max(3.0, len(b["text"].split()) / WPS + 1.5))


def set_timed_secs(story, fps=60):
    """Put each beat's measured on-screen seconds on it, from the VO timing (word i of the script = timing
    word i). Re-cuts and speed-ups then fit the real beat, not a guess from the word count."""
    t = story.get("timing") or {}
    words, beats = t.get("words") or [], story.get("beats") or []
    starts, k = [], 0
    for b in beats:
        starts.append(k)
        k += len(b["text"].split())
    if k != len(words):
        return
    for i, b in enumerate(beats):
        if starts[i] >= len(words):
            continue
        end = words[starts[i + 1]]["from"] if i + 1 < len(beats) and starts[i + 1] < len(words) else t["durationInFrames"]
        b["_secs"] = round(max(1.0, (end - words[starts[i]]["from"]) / fps), 2)


def look_note(made, fixed, bad):
    checked = sum(1 for m in made if m.get("look"))
    return (f"looked at {checked} shots: {fixed} re-found" + (f", {bad} still off (marked below)" if bad else "")
            if checked else "nothing to check")


def review(ctx, home, beats, made, say, hook=(), only=None, needs=None, alts=None, sources=None, force=(),
           context=""):
    """fixed rule 1 checked by eye. Captions say what a video talks about, not what's on screen,
    so Claude looks at every placed shot (video frames cropped as the reel shows them; each card image
    with its label). A failing video is re-found by scanning its source, then the line's other candidate
    videos; a failing card image is swapped for another candidate image, or dropped from a compare.
    `needs` = {beat: what the creator's note says it must show}; `alts` = {beat: [image items]};
    `sources` = {beat: [{vid, title, channel}]} other videos to scan; `force` = beats to re-find even if
    they pass ("it's good, but follow it through"); `context` = what the reel is about.
    Sets m["look"] = {ok, shows, why, fixed}; returns (fixed, still_bad)."""
    needs, alts, sources = needs or {}, alts or {}, sources or {}
    todo = [m for m in made if m.get("file") and m.get("use") in ("clip", "gameplay", "trailer", "card", "compare")
            and (only is None or m["beat"] in only) and beats[m["beat"] - 1].get("shots")]

    def need_of(n):
        note = needs.get(n, "")
        if note:  # the creator's note wins over the generic hook requirement; the hook still has to move
            return note + ("; moving footage, not a still" if n in hook else "")
        return HOOK_NEED if n in hook else ""

    def card_need(b, k, need):
        """Several cards on one beat: each is judged by its own label; the note is context, since it may be
        about the other card ("there's no wireframe" is about the wireframe card, not the runtime one)."""
        if len(b["shots"]) < 2:
            return need
        labels = " / ".join(f"'{s.get('label') or 'no label'}'" for s in b["shots"])
        return (f"This is card {k + 1} of {len(b['shots'])} on this line ({labels}). Judge only this card: does it show "
                f"its own label, and does it support the line?" + (f" The creator's note on this line, which may be "
                                                                  f"about the other card: {need}" if need else ""))

    def need_for(m, k):
        need = need_of(m["beat"])
        return card_need(beats[m["beat"] - 1], k, need) if m["use"] in ("card", "compare") else need

    jobs = []  # (index in todo, shot index)
    for j, m in enumerate(todo):
        shots = beats[m["beat"] - 1]["shots"]
        jobs += [(j, k) for k in range(len(shots) if m["use"] in ("card", "compare") else 1)]

    def one(job):
        j, k = job
        b = beats[todo[j]["beat"] - 1]
        shot = b["shots"][k]
        return look.check(ctx, home / "footage" / shot["file"], b["text"], float(shot.get("in") or 0),
                          beat_secs(b), need_for(todo[j], k), shot.get("label", ""), context)

    if not jobs:
        return 0, 0
    say(f"Looking at {len(jobs)} shots to check each one shows its line")
    with cf.ThreadPoolExecutor(max_workers=4) as pool:
        verdicts = dict(zip(jobs, pool.map(one, jobs)))
    used = {}
    for m in made:
        v = look.vid_of(m.get("link"))
        if v and "start" in m:
            used.setdefault(v, []).append(m["start"])
    tried = set()
    fixed = bad = 0
    for j, m in enumerate(todo):
        n = m["beat"]
        b = beats[n - 1]
        results = {k: v for (jj, k), v in verdicts.items() if jj == j}
        m["look"] = dict(results[0], fixed=False)
        failing = [k for k, v in results.items() if not v["ok"]]
        if results[0].get("slide") and m["use"] in ("clip", "gameplay", "trailer"):
            vid = look.vid_of(m.get("link"))
            slide_card(home, beats, m, float(m.get("start") or 0) + beat_secs(b) / 2 if vid else beat_secs(b) / 2,
                       say, vid=vid)
            continue
        if not failing and n not in force:
            continue
        for k in failing:
            say(f"Beat {n}: shows {results[k]['shows'] or 'something else'}; looking for the right picture")
        if m["use"] in ("card", "compare"):
            still = []
            for k in failing:
                if swap_image(ctx, home, b, k, n, card_need(b, k, need_of(n)), alts.get(n, []), tried, say, context):
                    continue
                if k == 0 and refind(ctx, home, beats, m, need_of(n), used, say, sources.get(n, []), context):
                    continue
                still.append(k)
            # "find footage that supports it or take it out": drop what nothing supports, as long as a card is left
            ok = not still
            dropped = [b["shots"][k].get("label") or "a card" for k in still] if len(still) < len(b["shots"]) else []
            if dropped:
                for k in sorted(still, reverse=True):
                    say(f"Beat {n}: nothing shows '{b['shots'][k].get('label') or 'that'}', taking that card out")
                    b["shots"].pop(k)
                b["layout"] = "compare" if len(b["shots"]) > 1 else ""
                m["use"] = "compare" if len(b["shots"]) > 1 else "card"
                m["file"] = b["shots"][0]["file"]
                ok = True
            if failing:
                m["look"] = {"ok": ok, "fixed": ok, "shows": m["look"]["shows"] if not ok else "",
                             "why": (f"took out the card nothing supports: {', '.join(dropped)}" if dropped else
                                     "every card now shows its label and the line") if ok else m["look"]["why"]}
        else:
            if not failing:
                say(f"Beat {n}: re-finding it as the note asks")
            refind(ctx, home, beats, m, need_of(n), used, say, sources.get(n, []), context)
            if not m["look"].get("ok") and results[0].get("frozen") and results[0].get("content_ok")                     and m["use"] in ("clip", "gameplay", "trailer"):
                # No moving footage shows it: the still right picture becomes a card over gameplay, never a dead frame.
                vid = look.vid_of(m.get("link"))
                if slide_card(home, beats, m, float(m.get("start") or 0) + 1 if vid else 1.0, say, vid=vid):
                    m["look"] = {"ok": True, "fixed": True, "shows": m["look"].get("shows", ""),
                                 "why": "a still: shown whole as a card over gameplay"}
        if m["look"].get("ok"):
            fixed += 1 if (failing or m["look"].get("fixed")) else 0
        else:
            bad += 1
    return fixed, bad


def swap_image(ctx, home, b, k, n, need, cands, tried, say, context=""):
    """Try the line's other candidate images for card k; keep the first whose look check passes."""
    shot = b["shots"][k]
    for it in cands:
        key = it.get("media")
        if not key or key in tried:
            continue
        tried.add(key)
        try:
            name = ctx.save({"reel": home.name, "beat": n, "item": {x: y for x, y in it.items() if x != "ref"}})["file"]
        except ApiError:
            continue
        v = look.check(ctx, home / "footage" / name, b["text"], 0, beat_secs(b), need, shot.get("label", ""), context)
        if v["ok"]:
            say(f"Beat {n}: card now shows {v['shows']}")
            b["shots"][k] = dict(shot, file=name)
            return True
    return False


def slide_card(home, beats, m, at, say, vid=None):
    """A slide/diagram/screen recording is shown whole as a pop-up card over gameplay, never centre-cropped
    (EDITING.md, God of War Wind v2: the wind-grid slide was cut off). Grabs the frame at `at` seconds."""
    i = m["beat"] - 1
    b = beats[i]
    key = f"{vid or m.get('file')}{at}"
    name = f"beat{i + 1}_still_{hashlib.sha1(key.encode()).hexdigest()[:4]}.png"
    if vid:
        grab_still(vid, at, home / "footage" / name, say)
    else:  # a local clip (trailer): take the frame from the file itself
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", f"{at:.2f}", "-i", str(home / "footage" / m["file"]),
                        "-frames:v", "1", str(home / "footage" / name)], creationflags=NO_WINDOW)
    if not (home / "footage" / name).exists():
        return False
    old = b["shots"][0] if b.get("shots") else {}
    b["shots"] = [{"file": name, "in": 0, "out": None, "label": old.get("label") or "FROM THE TALK"}]
    b["layout"] = ""
    m.update(file=name, use="card")
    say(f"Beat {i + 1}: a slide, so it's shown whole as a card instead of cropped")
    return True


def refind(ctx, home, beats, m, need, used, say, sources=(), context=""):
    """Scan for the stretch that shows the line: the shot's own source first, then the line's other candidate
    videos (up to 3 videos). Re-cut there if Claude's check agrees. The shot plays to its natural end (the
    next hard cut) when that's within reach, sped up to fit the line (up to 2.5x), so a pan or turnaround
    finishes instead of stopping mid-move."""
    i = m["beat"] - 1
    b = beats[i]
    secs = beat_secs(b)
    shot = b["shots"][0]
    try:
        if m["use"] == "trailer":  # official trailer saved locally: move the in-point
            path = home / "footage" / shot["file"]
            for t, _ in look.scan(ctx, path, b["text"], need, avoid=[float(shot.get("in") or 0)], say=say):
                v = look.check(ctx, path, b["text"], t, secs, need, "", context)
                if v["ok"]:
                    shot["in"] = t
                    m["look"] = dict(v, fixed=True)
                    return True
            return False
        own = look.vid_of(m.get("link"))
        creator, _, title = (m.get("source") or "").partition(": ")  # source is "channel: title"
        srcs = ([{"vid": own, "title": title, "channel": creator}] if own else []) + list(sources)
        seen = set()
        srcs = [s for s in srcs if s.get("vid") and not (s["vid"] in seen or seen.add(s["vid"]))][:3]
        for src_info in srcs:
            vid = src_info["vid"]
            if vid != own:
                say(f"Beat {i + 1}: trying another video: {src_info.get('title', '')[:60]}")
            src = youtube.full_video(vid, say)
            avoid = [t for t in used.get(vid, []) if t != m.get("start")] + ([m.get("start", -99)] if vid == own else [])
            for t, t_end in look.scan(ctx, src, b["text"], need, avoid=avoid, say=say):
                speed, end = 1.0, None
                if m["use"] in ("card", "compare"):
                    name = f"beat{i + 1}_still_{hashlib.sha1(f'{vid}{t}'.encode()).hexdigest()[:4]}.png"
                    grab_still(vid, t, home / "footage" / name, say)
                else:
                    art = re.search(r"turnaround|concept art|portrait|sculpt|\bpan\b|back of", f"{b['text']} {need}", re.I)
                    top = 2.5 if art else 1.25  # EDITING.md: gameplay plays at normal speed so viewers can follow it
                    natural = look.scene_end(src, t, secs * top + 0.5)
                    if natural and natural > t_end:
                        t_end = natural
                    t_end = min(t_end, t + secs * top)
                    if float(m.get("speed") or 1) >= look.TIMELAPSE:  # a tool timelapse stays a timelapse
                        speed = float(m["speed"])
                    elif t_end - t > secs * 1.15:
                        speed = min(top, (t_end - t) / secs)
                        say(f"Beat {i + 1}: playing {min(t_end - t, secs * speed):.0f} s of it at {speed:.1f}x so the move finishes")
                    end = t + secs * speed
                    name = f"beat{i + 1}_{'gameplay' if m['use'] == 'gameplay' else 'youtube'}_" \
                           f"{hashlib.sha1(f'{vid}{t}{end}'.encode()).hexdigest()[:4]}.mp4"
                    youtube.cut(vid, t, end, home / "footage" / name, say, speed=speed)
                    if is_dark(home / "footage" / name):
                        continue
                v = look.check(ctx, home / "footage" / name, b["text"], 0, secs, need, shot.get("label", ""), context)
                if not v["ok"]:
                    continue
                if v.get("slide") and m["use"] not in ("card", "compare"):
                    ctx.write_credit(home / "footage", i + 1, name, {
                        "source": "youtube", "title": src_info.get("title", ""), "creator": src_info.get("channel", ""),
                        "page": f"https://www.youtube.com/watch?v={vid}&t={int(t)}s", "start": f"{t:.1f}", "end": ""})
                    m.update(file=name, start=t, link=f"https://www.youtube.com/watch?v={vid}&t={int(t)}s")
                    if slide_card(home, beats, m, t + secs / 2, say, vid=vid):
                        b2 = beats[i]["shots"][0]["file"]
                        ctx.write_credit(home / "footage", i + 1, b2, {
                            "source": "youtube", "title": src_info.get("title", ""), "creator": src_info.get("channel", ""),
                            "page": f"https://www.youtube.com/watch?v={vid}&t={int(t + secs / 2)}s",
                            "start": f"{t + secs / 2:.1f}", "end": ""})
                        m["look"] = dict(v, fixed=True)
                        return True
                ctx.write_credit(home / "footage", i + 1, name, {
                    "source": "youtube", "title": src_info.get("title", ""), "creator": src_info.get("channel", ""),
                    "page": f"https://www.youtube.com/watch?v={vid}&t={int(t)}s",
                    "start": f"{t:.1f}", "end": f"{end:.1f}" if end else ""})
                b["shots"][0] = dict(shot, file=name, **({"in": 0} if end else {}))
                m.update(file=name, start=t, at=f"{int(t // 60)}:{int(t % 60):02d}",
                         link=f"https://www.youtube.com/watch?v={vid}&t={int(t)}s", look=dict(v, fixed=True),
                         source=f"{src_info.get('channel', '')}: {src_info.get('title', '')}",
                         **({"speed": round(speed, 2)} if speed > 1 else {}))
                used.setdefault(vid, []).append(t)
                return True
    except ApiError as e:
        m["look"]["why"] += f" (re-find failed: {str(e)[:80]})"
    return False


def line_sources(n, line_refs, ys):
    """Other videos worth scanning for beat n: its own line moments first, then the topic's best videos."""
    out = [x for x in line_refs if str(x.get("ref", "")).startswith(f"B{n}") and x["ref"][len(f'B{n}'):].isalpha()]
    out += list(ys)
    return [{"vid": x["vid"], "title": x.get("title", ""), "channel": x.get("channel", "")} for x in out if x.get("vid")]


def write_production(home, s, story):
    p = s.get("params", {})
    rows = "\n".join(
        f"| {m['beat']} | {m['line']} | {m['use']} | {m.get('file', '')} | "
        f"{m.get('source', '') or m.get('error', '')} {('[' + m['at'] + '](' + m['link'] + ')') if m.get('at') else ''} | "
        f"{m.get('rights', '')} |" for m in s.get("shots", []))
    src = "\n".join(f"- {x['ref']}: {x['channel']}, *{x['title']}* at {int(x['t'] // 60)}:{int(x['t'] % 60):02d} "
                    f"(https://www.youtube.com/watch?v={x['vid']}&t={int(x['t'])}s)" for x in s.get("sources", []))
    bed = (story.get("bed") or {}).get("file")
    md = f"""# {home.name}: production package (Content Studio Autopilot)

Idea: {p.get('game') or p.get('tool')}: {p.get('feature')}{(' · lead into ' + p['program']) if p.get('program') not in (None, '', 'Best fit') else ''}
Made {s.get('started', '')}. Render: `{(s.get('render') or {}).get('file', '(none)')}` (placeholder voice: record yours,
add it in the Storyboard tab, Render again).{(' Gameplay bed under the cards: `' + bed + '`.') if bed else ''}

## Script ({len(s.get('script', '').split())} words, about {round(len(s.get('script', '').split()) / WPS)} s)

{s.get('script', '')}

Voice check: {(s.get('check') or {}).get('verdict', '')}

## Instagram caption

{s.get('caption', '')}

{' '.join(s.get('hashtags', []))}

## Shots

| Beat | Line | Shot | File | Source | Rights |
|---|---|---|---|---|---|
{rows}

## Sources the script is based on

{src}

## Before posting
- Check every fact in the script against the sources above.
- Call to action{(' (keyword **' + s['keyword'] + '**)') if s.get('keyword') else ''}: make sure what it offers is ready.
- Footage marked CHECK RIGHTS is used as commentary with credit. Put the creators in the caption credits.
"""
    (home / "PRODUCTION.md").write_text(md, encoding="utf-8")
