"""Revise: the creator's notes on a reel -> change only the beats they point at -> next version.

Autopilot makes the first version; every change after that is a revision (rule 9 in EDITING.md).
1. Claude maps each note to beats (by the timestamps, measured from the VO, or by the words quoted),
   as KEEP (praise) or CHANGE (with what the picture must show), and pulls out general rules.
2. Footage is searched for the changed lines only; Claude as editor picks a shot for those beats only.
   Beats the notes don't flag are never touched (enforced here, not just asked for).
3. Render -> "<Reel> vN.mp4" (versions are never deleted) -> the rules the notes teach are appended to
   src/reel-kit/EDITING.md, which Autopilot and every later revision read. That's the training loop.
Progress lives in <Reel>/footage/revise.json; every set of notes is logged in revisions.jsonl.
"""

import json
import shutil
from datetime import date, datetime

import autopilot
import engine
import glossary
import rejects
import sources
import storyboard
import talkscan
from engine import ApiError

STEPS = ["Read notes", "Find footage", "Apply changes", "Look check", "Render", "Learn"]

MAP_SYSTEM = """You turn a video creator's revision notes on his Instagram Reel into precise edits. Below are the
reel's beats: the time each is on screen (seconds, measured from the voiceover), the words, and what is on
screen now. For every note decide which beats it refers to (by its timestamps or the words it quotes) and
whether it says to KEEP them (praise: "perfect", "really good", "fine") or CHANGE them. For a change, say
concretely what the picture must show, faithful to the note: keep the creator's own words for what he wants
(e.g. "follow through all the way" stays that, not "hold the back view"), and add nothing he didn't ask for.
Give the search words to find that footage (name the game, unless
the picture needed is something else, e.g. an artist's own work: then name that artist and the work). A note about the whole
reel (e.g. "stills need motion graphics") applies to every beat with that problem. Only beats a note
points at may change; everything else is approved.
Also write the general editing rules these notes teach for FUTURE reels: short imperatives, not about this
reel's facts, and only ones not already in the creator's rules below.

The creator's rules so far:
{rules}

Reply with JSON only:
{"edits": [{"note": "<the note, short>", "beats": [3, 4], "keep": false, "need": "<what must be on screen>",
"search": "<2-6 words>"}], "keep_beats": [5, 6], "rules": ["<new general rule>"]}"""


def state_path(home):
    return home / "footage" / "revise.json"


def load_state(home):
    p = state_path(home)
    try:
        return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None
    except json.JSONDecodeError:
        return None


def describe(home, story, plan):
    """Per beat: seconds on screen, the words, and what's on screen now."""
    credits = {f["file"]: f for f in storyboard.footage(home)}
    rows = []
    for i, b in enumerate(story["beats"]):
        shots = [s for s in plan["shots"] if s["beat"] == i + 1]
        if shots:
            a, z = shots[0]["from"] / 60, (shots[-1]["from"] + shots[-1]["durationInFrames"]) / 60
            what = "; ".join(
                f"{s['kind']}{' [' + s['label'] + ']' if s.get('label') else ''}: "
                f"{credits.get(s.get('file'), {}).get('title') or s.get('text') or s.get('file')}" for s in shots)
        else:
            a = z = None
            what = "end card" if i == len(story["beats"]) - 1 else "(holds the previous shot)"
        when = f"{a:.1f}-{z:.1f}s" if a is not None else "-"
        rows.append(f"{i + 1}. [{when}] \"{b['text']}\" | on screen: {what}")
    return "\n".join(rows)


def run(ctx, home, notes, say):
    notes = (notes or "").strip()
    if len(notes) < 10:
        raise ApiError("Write what you want changed (timestamps help).")
    s = {"notes": notes, "started": datetime.now().isoformat(timespec="seconds"), "state": "working",
         "steps": [{"name": n, "state": "todo", "note": ""} for n in STEPS], "edits": [], "changes": [],
         "rules": [], "error": ""}

    def write():
        state_path(home).write_text(json.dumps(s, indent=1), encoding="utf-8")

    def step(name, state, note=""):
        for st in s["steps"]:
            if st["name"] == name:
                st.update(state=state, note=str(note)[:300])
        write()

    write()
    rejects.start(home, "Revise: " + " ".join(notes[:80].split()))
    current = "Read notes"
    try:
        # 1. Read the notes --------------------------------------------------------------------
        step(current, "working")
        story = storyboard.load(home)
        if not story.get("beats"):
            raise ApiError("This reel has no storyboard yet. Make it with Autopilot or Storyboard first.")
        t = story.get("timing") or {}
        if not t.get("words") or t.get("for") != storyboard.timing_key(home, story):
            say("Timing the voiceover so your timestamps line up (~1 min)")
            storyboard.time_to_vo(ctx.repo(), home, say)
            story = storyboard.load(home)
        plan = storyboard.plan(home, story)
        rules = ctx.editing_rules()
        say("Reading your notes")
        mapped = ctx.claude(autopilot.fill(MAP_SYSTEM, rules=rules),
                            f"Beats:\n{describe(home, story, plan)}\n\nThe creator's notes:\n{notes}", 150)
        n = len(story["beats"])
        keep = {int(b) for b in mapped.get("keep_beats") or [] if str(b).isdigit()}
        edits = [e for e in mapped.get("edits") or [] if isinstance(e, dict)]
        flagged = {}
        for e in edits:
            if e.get("keep"):
                keep |= {int(b) for b in e.get("beats") or [] if str(b).isdigit()}
                continue
            for b in e.get("beats") or []:
                if str(b).isdigit() and 1 <= int(b) <= n:
                    flagged.setdefault(int(b), []).append(e)
        flagged = {b: es for b, es in flagged.items() if b not in keep and b != n}  # the CTA beat is the end card
        s.update(edits=edits, keep=sorted(keep), rules=[r for r in mapped.get("rules") or [] if isinstance(r, str)][:6])
        if not flagged:
            raise ApiError("None of the notes asked for a change I could place on a beat. Try adding timestamps.")
        step(current, "done", f"changing beats {', '.join(map(str, sorted(flagged)))}; keeping "
                              f"{', '.join(map(str, sorted(keep))) or 'everything else'}")

        # 2. Footage for the changed lines only -----------------------------------------------
        current = "Find footage"
        step(current, "working")
        params = (autopilot.load_state(home) or {}).get("params") or {}
        mode = params.get("mode", "aaa")
        subject = params.get("game") if mode == "aaa" else params.get("tool")
        if not subject:
            raise ApiError("I don't know the game or tool for this reel (no Autopilot run). Start it with Autopilot.")
        say("Researching footage for the changed lines (~40 s)")
        research = (ctx.aaa(subject, params.get("feature", ""), talkscan.also_with_demo(params.get("also", "")))
                    if mode == "aaa"
                    else ctx.tools(subject, params.get("feature", ""), params.get("also", "")))
        ys, ms = autopilot.candidates(research)
        ds = talkscan.demo_moments(ctx, ys, f"{subject}: {params.get('feature', '')}", say)  # cached per talk
        gvid, gs = autopilot.gameplay_source(subject) if mode == "aaa" else (None, [])
        beats = story["beats"]
        autopilot.set_timed_secs(story)  # re-cuts fit the measured beat lengths
        targets = [dict(beats[b - 1], search=" ".join(e.get("search") or "" for e in es) or beats[b - 1].get("search", ""),
                        mode=beats[b - 1].get("mode") or "aaa") for b, es in sorted(flagged.items())]
        line = autopilot.line_moments(subject, targets, research, say)
        # line_moments numbers by position in `targets`; rename to the real beat numbers.
        for m in line:
            k = int(''.join(ch for ch in m["ref"][1:] if ch.isdigit())) - 1
            m["ref"] = f"B{sorted(flagged)[k]}{m['ref'][-1]}"
        # Stills for the changed lines too (an artist's own work, concept art, a sprite sheet): Brave images
        # per note search. The editor may use them as cards; the look check uses them as backups.
        images = {}
        for b, es in sorted(flagged.items()):
            q = " ".join(e.get("search") or "" for e in es).strip()
            if not q:
                continue
            try:
                found = sources.keep([it for it in engine.brave_images(q) if it.get("media")], subject,
                                     game=mode == "aaa")[:5]  # source check (sources.py)
            except ApiError:
                found = []
            images[b] = [dict(it, ref=f"I{b}{'abcde'[k]}") for k, it in enumerate(found)]
        imgs = [it for v in images.values() for it in v]
        n_img = len(imgs)
        step(current, "done", f"{len(line)} moments and {n_img} images for the changed lines, {len(gs)} gameplay moments")

        # 3. Pick and apply, changed beats only ------------------------------------------------
        current = "Apply changes"
        step(current, "working")
        fmt = lambda x: f"{x['ref']}: {x['channel']} - {x['title'][:60]} @ {x['t']:.0f}s: {x['text'][:150]}"  # noqa: E731
        listing = (talkscan.listing(ds) + "Topic moments:\n" + "\n".join(fmt(y) for y in ys)
                   + "\n\nMoments found for the changed lines:\n" + "\n".join(fmt(b) for b in line)
                   + "\n\nGameplay (character centred):\n" + ("\n".join(f"{g['ref']}: gameplay @ {g['t']:.0f}s" for g in gs) or "none")
                   + "\n\nOfficial media:\n" + "\n".join(f"{m['ref']}: {m.get('label') or m['kind']} "
                                                        f"({'video' if m['kind'] == 'video' else 'still'}) - {m.get('title', '')}" for m in ms)
                   + "\n\nImages found for the changed lines (stills: use as card or compare):\n"
                   + ("\n".join(f"{it['ref']}: {it.get('title', '')[:80]} ({it.get('site', '')})" for it in imgs) or "none"))
        todo ="\n".join(f"{b}. \"{beats[b - 1]['text']}\" MUST SHOW: " + "; ".join(e.get("need", "") for e in es)
                         for b, es in sorted(flagged.items()))
        context = describe(home, story, plan)
        picks = [p for p in ctx.claude(
            autopilot.EDITOR_SYSTEM + "\n\nThe creator's editing rules (follow them):\n" + rules
            + "\n\nOnly pick for the beats listed under CHANGE; the others are approved and stay.",
            f"Whole reel for context:\n{context}\n\nCHANGE these beats:\n{todo}\n\n{listing}", 180).get("beats") or []
            if isinstance(p, dict) and str(p.get("beat")).isdigit() and int(p["beat"]) in flagged]
        by_ref = {x["ref"]: x for x in ds + ys + line + gs + ms + imgs}
        # fixed rule 2 in code: changed beats in the first ~10 s become moving footage, not cards.
        words_before, acc = [], 0
        for b in beats:
            words_before.append(acc)
            acc += len(b["text"].split())
        autopilot.enforce_hook(picks, beats, words_before, by_ref, gs, ms)
        autopilot.spread_gameplay(picks, gs, by_ref)
        for p in picks:
            i = int(p["beat"]) - 1
            say(f"Beat {i + 1}: {p.get('use')} {p.get('ref', '')}")
            out = autopilot.place(ctx, home, beats, i, p, by_ref, say)
            if out.get("file") and out["use"] in ("gameplay", "clip") and autopilot.is_dark(home / "footage" / out["file"]):
                spare = next((g["ref"] for g in gs if g["ref"] not in {q.get("ref") for q in picks}), None)
                if spare:
                    p.update(use="gameplay", ref=spare)
                    out = autopilot.place(ctx, home, beats, i, p, by_ref, say)
            s["changes"].append(out)
            write()
        # Stills now pop up over gameplay: make sure the reel has the gameplay bed.
        if gvid and not (story.get("bed") or {}).get("file"):
            say("Cutting the gameplay bed for the pop-up cards")
            secs = min(110.0, len(story["script"].split()) / 2.1 + 8)
            start = round(gvid["duration"] * 0.3, 1)
            bed = f"bed_gameplay_{gvid['id'][:4]}.mp4"
            autopilot.youtube.cut(gvid["id"], start, start + secs, home / "footage" / bed, say)
            ctx.write_credit(home / "footage", 0, bed, {"source": "youtube", "title": gvid["title"], "creator": gvid["channel"],
                             "page": f"https://www.youtube.com/watch?v={gvid['id']}&t={int(start)}s",
                             "start": f"{start:.1f}", "end": f"{start + secs:.1f}"})
            story["bed"] = {"file": bed, "in": 0}
        story["beats"] = beats
        story["seen"] = sorted({f["file"] for f in storyboard.footage(home)})
        storyboard.save(home, story)
        step(current, "done", f"{sum(1 for c in s['changes'] if c.get('file') or c.get('use') == 'text card')} beats changed")

        # 3b. Look check: Claude looks at each changed shot against the line and the note's "must show";
        # a shot that doesn't show it is re-found in its source video (the v3 back-of-Nyx miss).
        current = "Look check"
        step(current, "working")
        hook = {i + 1 for i in range(len(beats)) if words_before[i] < autopilot.HOOK_WORDS}
        gl = ctx.glossary()
        needs = {b: "; ".join([e.get("need", "") for e in es if e.get("need")]
                              + [h for h in [glossary.on_screen(gl, beats[b - 1]["text"])] if h])
                 for b, es in flagged.items()}
        again = set(storyboard.reused_beats(home, {"beats": beats})) & set(flagged)  # never reuse footage
        fixed, bad = autopilot.review(ctx, home, beats, s["changes"], say, hook=hook, only=set(flagged), needs=needs,
                                      force=again,
                                      alts=images, sources={b: autopilot.line_sources(b, line, ys) for b in flagged},
                                      context=f"This reel is about {subject}.")
        story["beats"] = beats
        story["seen"] = sorted({f["file"] for f in storyboard.footage(home)})
        storyboard.save(home, story)
        s["looks"] = [{"beat": c["beat"], **c["look"]} for c in s["changes"] if c.get("look")]
        write()
        step(current, "done", autopilot.look_note(s["changes"], fixed, bad))

        # 4. Render the next version -----------------------------------------------------------
        current = "Render"
        step(current, "working")
        story = storyboard.load(home)
        if any(not b.get("keys") for b in story.get("beats") or []):
            storyboard.save(home, storyboard.text_keys(story, lambda s, p: ctx.claude(s, p, 90)))
        storyboard.render(ctx.repo(), home, say)
        story = storyboard.load(home)
        versions = story.get("versions") or []
        nv = max([v.get("n", 0) for v in versions] + [0]) + 1
        while (home / f"{home.name} v{nv}.mp4").exists():  # never overwrite a kept version
            nv += 1
        vfile = f"{home.name} v{nv}.mp4"
        shutil.copy2(home / story["render"]["file"], home / vfile)
        summary = "; ".join(f"beat {c['beat']}: {c['use']}" for c in s["changes"])
        versions.append({"n": nv, "file": vfile, "at": datetime.now().isoformat(timespec="seconds"),
                         "notes": notes[:2000], "summary": summary})
        storyboard.update_server_fields(home, versions=versions)
        s["version"] = {"n": nv, "file": vfile}
        step(current, "done", vfile)

        # 5. Learn -----------------------------------------------------------------------------
        current = "Learn"
        step(current, "working")
        learned = ctx.learn_rules(s["rules"], home.name)
        with (home / "footage" / "revisions.jsonl").open("a", encoding="utf-8") as f:
            f.write(json.dumps({"date": date.today().isoformat(), "version": nv, "notes": notes,
                                "edits": edits, "changed": sorted(flagged), "rules": s["rules"]}) + "\n")
        step(current, "done", f"{learned} new rule(s) added to EDITING.md" if learned else "no new rules")
        _, n_rej = rejects.report(home)
        s["state"] = "done"
        write()
        return f"Revision done: {vfile} (REJECTED.md: {n_rej} rejections to review)"
    except Exception as e:
        step(current, "error", str(e))
        s.update(state="error", error=str(e)[:300])
        write()
        raise
