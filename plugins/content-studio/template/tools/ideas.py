"""Reel ideas: this month's game-tech videos -> Claude pitches ideas in the creator's best format ->
each idea is footage-checked, so only ideas with a video that explains the feature are shown.
the creator's picks and skips are logged and fed back into the next round."""

import concurrent.futures as cf
import json
import re
import urllib.parse
from datetime import date

import engine
import youtube
from engine import ApiError

LOG = engine.ROOT / "ideas-log.jsonl"
THIS_MONTH = "EgIIBA%3D%3D"  # YouTube search filter: uploaded this month

SEED_QUERIES = ["game tech art breakdown", "how this game was built", "GDC 2026 talk art",
                "unreal engine game environment breakdown", "game rendering trick explained",
                "environment artist reacts"]

PROGRAMS = ["Best fit"]  # the creator's own offers, if any, are added by onboarding

# Topics this creator already posted (onboarding writes profile/posted.txt), so ideas don't repeat them.
_POSTED_FILE = engine.ROOT.parent / "profile" / "posted.txt"
POSTED = _POSTED_FILE.read_text(encoding="utf-8") if _POSTED_FILE.exists() else ""

SYSTEM = """You pitch Instagram Reel ideas for the creator.
What works on this account: not learned yet (onboarding writes it from their own reels). Until then, favour short explainers of one specific thing that looks good on screen, told over footage that shows it, ending with one call to action.
Each idea must be: one famous game (or one tool feature) + one specific technique a game artist can learn, with a
production reason (budget, memory, draw calls, team size, deadline). Prefer games people instantly recognise and
techniques that look good on screen. Never repeat a posted topic.
The hook follows the creator's voice: a claim about what's on screen, naming the game in the first 5 words, short spoken
sentence, no "Ever wondered" / "Did you know" / "In today's video", no stacked adjectives.
Reply with JSON only, no prose, no code fences:
{"ideas": [{"title": "<3-6 word working title>", "hook": "<first spoken line, under 14 words>",
"mode": "aaa|tools", "game": "<exact game name, empty for tools>", "tool": "<Unreal Engine|Substance Designer|
Substance Painter|Maya|ZBrush|Blender|Houdini|Marmoset Toolbag, empty for aaa>", "feature": "<2-5 words>",
"also": "<3-5 words an expert would say while explaining it>", "why": "<one line: why it should perform>",
"program": "<exactly one name from the program list>", "keyword": "<one UPPERCASE comment keyword>",
"seed": "<YouTube id from the fresh list this came from, or empty>"}]}"""


def seeds(focus=""):
    """This month's game-tech uploads with real views, newest topics to riff on."""
    queries = ([f"{focus} breakdown"] if focus else []) + SEED_QUERIES

    def one(q):
        url = ("https://www.youtube.com/results?search_query=" + urllib.parse.quote_plus(q)
               + "&sp=" + THIS_MONTH)
        try:
            data = json.loads(youtube.run([url, "--flat-playlist", "--playlist-end", "15", "-J"], 60))
        except (ApiError, json.JSONDecodeError):
            return []
        return [e for e in data.get("entries") or [] if e and e.get("id")]

    with cf.ThreadPoolExecutor(max_workers=4) as pool:
        found = [e for batch in pool.map(one, queries) for e in batch]
    seen, out = set(), []
    for e in sorted(found, key=lambda e: -(e.get("view_count") or 0)):
        if e["id"] in seen or (e.get("view_count") or 0) < 3000:
            continue
        seen.add(e["id"])
        out.append({"id": e["id"], "title": e.get("title") or "", "channel": e.get("channel") or "",
                    "views": e.get("view_count") or 0})
    return out[:45]


def history(n=40):
    if not LOG.exists():
        return [], []
    rows = []
    for line in LOG.read_text(encoding="utf-8").splitlines()[-200:]:
        try:
            rows.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    picked = [r["title"] for r in rows if r.get("action") == "picked"][-n:]
    skipped = [r["title"] for r in rows if r.get("action") == "skipped"][-n:]
    return picked, skipped


def log(action, idea):
    if action not in ("picked", "skipped"):
        raise ApiError("Unknown action.")
    row = {"date": date.today().isoformat(), "action": action,
           **{k: str(idea.get(k, ""))[:200] for k in ("title", "mode", "game", "tool", "feature", "hook")}}
    with LOG.open("a", encoding="utf-8") as f:
        f.write(json.dumps(row) + "\n")
    return {"ok": True}


def pitch(focus, program, fresh, ask):
    picked, skipped = history()
    prompt = [f"Today is {date.today().isoformat()}. Pitch 10 reel ideas."]
    if focus:
        prompt.append(f"Focus on: {focus}")
    if program and program != "Best fit":
        prompt.append(f"Every idea should lead into: {program}")
    else:
        prompt.append("Program list (pick the best fit for each idea, use the name exactly): "
                      + "; ".join(PROGRAMS[1:]))
    prompt.append("Already posted (don't repeat): " + " ".join(POSTED.split()))
    if picked:
        prompt.append("the creator PICKED these before (more like this): " + "; ".join(picked))
    if skipped:
        prompt.append("the creator SKIPPED these (less like this): " + "; ".join(skipped))
    if fresh:
        prompt.append("Fresh game-tech videos uploaded this month (id | views | channel | title). Base at least half"
                      " the ideas on these:\n" + "\n".join(
                          f"{s['id']} | {s['views']} | {s['channel']} | {s['title']}" for s in fresh))
    data = ask(SYSTEM, "\n\n".join(prompt))
    ideas = []
    for i in data.get("ideas") or []:
        if not isinstance(i, dict):
            continue
        i["mode"] = str(i.get("mode", "")).strip().lower()
        if program and program != "Best fit":
            i["program"] = program
        elif i.get("program") not in PROGRAMS[1:]:
            i["program"] = ""  # never show a made-up program name
        if i["mode"] in ("aaa", "tools") and i.get("feature") and (i.get("game") or i.get("tool")):
            ideas.append(i)
    if not ideas:
        raise ApiError("Claude didn't return any usable ideas. Try again.")
    return ideas[:12]


def check_footage(idea, tools_channels, fresh_by_id):
    """Attach the best explaining video + moment, or nothing if no video talks about it."""
    feature, also = idea.get("feature", ""), idea.get("also", "")
    if idea["mode"] == "aaa":
        game = idea.get("game", "")
        vids = youtube.search_many([f"{game} {feature}", f"{game} {feature} breakdown"], 6)
        words = youtube.terms_of(game)
        vids = [v for v in vids if not words or youtube._hits(f"{v['title']} {v['channel']}", words)]
    else:
        tool = idea.get("tool", "")
        chans = tools_channels.get(tool, [tool.lower()])
        vids = youtube.search_many([f"{chans[0]} {feature}", f"{tool} {feature}"], 6)
    seed = idea.get("seed") or ""
    if re.fullmatch(r"[\w-]{11}", seed) and seed not in {v["id"] for v in vids}:
        known = fresh_by_id.get(seed, {})
        vids.insert(0, {"id": seed, "title": known.get("title", ""), "channel": known.get("channel", ""),
                        "duration": 0,
                        "url": f"https://www.youtube.com/watch?v={seed}",
                        "thumb": f"https://i.ytimg.com/vi/{seed}/hqdefault.jpg"})
    res = youtube.with_moments(vids, f"{feature} {also}", limit=7)
    best = next((v for v in res["videos"] if v.get("best", 0) > 0), None)
    if best:
        top = max(best["moments"], key=lambda m: m["score"])
        idea["footage"] = {"video": {k: best.get(k) for k in ("id", "title", "channel", "thumb", "duration")},
                           "moment": top, "terms": res["terms"]}
    return idea


def run(focus, program, ask, tools_channels):
    focus = (focus or "").strip()[:80]
    fresh = seeds(focus)
    ideas = pitch(focus, program, fresh, ask)
    by_id = {s["id"]: s for s in fresh}
    with cf.ThreadPoolExecutor(max_workers=4) as pool:
        checked = list(pool.map(lambda i: _safe_check(i, tools_channels, by_id), ideas))
    good = [i for i in checked if i.get("footage")]
    return {"ideas": good, "hidden": [i.get("title", "") for i in checked if not i.get("footage")],
            "fresh": len(fresh)}


def _safe_check(idea, tools_channels, fresh_by_id):
    try:
        return check_footage(idea, tools_channels, fresh_by_id)
    except ApiError:
        return idea
