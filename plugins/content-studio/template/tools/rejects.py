"""Everything a run turned down, and why, so the creator can confirm or correct it (that is how the checks learn).

Autopilot and Revise call start(home, run) at the beginning and report(home) at the end. In between, the
checks call add(...) when they reject something:
- sources.keep        an image-search result (AI tool, stock, repost, fan art, unknown site)
- look.check          a shot that doesn't show its line (every failed try, re-finds included)
- autopilot           a script line the voice/glossary check flagged
- storyboard.render   an image the pre-render source check took off its beat
Nothing is logged outside a run. The log is footage/rejects.jsonl; the report is <Reel>/REJECTED.md.
"""
import json
import threading
from datetime import datetime
from pathlib import Path

_lock = threading.Lock()
_active = {"path": None, "run": ""}

STAGES = {
    "image source": ("Image search results turned down by the source check (sources.py)",
                     "Wrongly rejected? Tell Claude the site; it goes on the right list in sources.py and into "
                     "test_sources.py. A bad one that got through goes on the reject list the same way."),
    "picture check": ("Shots that failed the picture check (look.py) and were re-found or dropped",
                      "Wrong verdict? Say which beat and why; the rule goes into EDITING.md (and look.py's "
                      "instructions if it's about how pictures are judged)."),
    "script check": ("Script lines the voice and glossary check flagged (fixed before you saw the script)",
                     "Wrong flag? Say so; the rule in VOICE.md gets clarified. A term used wrongly means its "
                     "GLOSSARY.md entry needs fixing."),
    "pre-render source check": ("Images taken off a beat right before the render (storyboard.source_audit)",
                                "Same as image source: correct the lists in sources.py, add a test case."),
}


def start(home, run):
    path = Path(home) / "footage" / "rejects.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    with _lock:
        path.write_text("", encoding="utf-8")
        _active.update(path=path, run=run)


def resume(home):
    """Keep logging into the run's existing log (Autopilot resuming after the script approval)."""
    with _lock:
        _active.update(path=Path(home) / "footage" / "rejects.jsonl", run=_active["run"] or "Autopilot")


def add(stage, what, why, **extra):
    with _lock:
        path = _active["path"]
        if not path:
            return
        row = {"stage": stage, "what": str(what)[:200], "why": str(why)[:300],
               "at": datetime.now().isoformat(timespec="seconds"),
               **{k: str(v)[:200] for k, v in extra.items() if v not in (None, "")}}
        with path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")


def rows(home):
    path = Path(home) / "footage" / "rejects.jsonl"
    if not path.exists():
        return []
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]


def report(home):
    """Write <Reel>/REJECTED.md from this run's log and stop logging. Returns (path, count)."""
    with _lock:
        run = _active["run"]
        _active.update(path=None, run="")
    rs = rows(home)
    home = Path(home)
    md = [f"# {home.name}: what this run rejected", "",
          f"{run}, {datetime.now():%Y-%m-%d %H:%M}. {len(rs)} rejections. Each one is a judgement a check made; "
          "go through them and tell Claude which were wrong (and anything bad that got through). Every "
          "correction becomes a rule or a test case, so the next reel doesn't repeat it.", ""]
    if not rs:
        md += ["Nothing was rejected this run.", ""]
    for stage, (title, how) in STAGES.items():
        group = [r for r in rs if r["stage"] == stage]
        if not group:
            continue
        md += [f"## {title} ({len(group)})", "", f"*{how}*", "", "| # | Beat | What | Why | Details |", "|---|---|---|---|---|"]
        for i, r in enumerate(group, 1):
            details = "; ".join(f"{k}: {v}" for k, v in r.items() if k not in ("stage", "what", "why", "at", "beat"))
            cell = lambda s: str(s).replace("|", "/").replace("\n", " ")
            md.append(f"| {i} | {cell(r.get('beat', ''))} | {cell(r['what'])} | {cell(r['why'])} | {cell(details)} |")
        md.append("")
    out = home / "REJECTED.md"
    out.write_text("\n".join(md), encoding="utf-8")
    return out, len(rs)
