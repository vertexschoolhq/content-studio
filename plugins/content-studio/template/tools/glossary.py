"""the creator's game-art glossary (src/reel-kit/GLOSSARY.md in the Remotion repo), looked up by what a text mentions.

The whole glossary is long, so it is never pasted into a Claude call. Instead:
- find(text) returns only the entries whose term or alias appears in the text (a script, a beat, a topic);
- brief(entries, fields) renders those entries compactly for a prompt;
- on_screen(text) gives the "what to show" hint per term, for the editor and the look check.

GLOSSARY.md format, per entry:
    ### Term (Alias, ABBR)
    - **What it is:** ...
    - **Why it is used:** ...
    - **On screen:** ...
"""

import re
from pathlib import Path

_cache = {"path": None, "mtime": None, "entries": []}


def load(path):
    """Parse GLOSSARY.md into [{term, names, fields}], re-read only when the file changes."""
    path = Path(path)
    if not path.exists():
        return []
    mtime = path.stat().st_mtime
    if _cache["path"] == path and _cache["mtime"] == mtime:
        return _cache["entries"]
    entries, cur = [], None
    for line in path.read_text(encoding="utf-8").splitlines():
        h = re.match(r"^###\s+(.+?)\s*$", line)
        if h:
            title = h.group(1)
            m = re.match(r"^(.*?)\s*\((.*)\)\s*$", title)
            term, alias_txt = (m.group(1), m.group(2)) if m else (title, "")
            names = [term] + [a.strip() for a in re.split(r",|/|;|\bor\b|\be\.g\.", alias_txt) if a.strip()]
            # "Depth & Stencil" also matches each half; drop words too generic to match on their own
            for n in list(names):
                if "&" in n:
                    names += [p.strip() for p in n.split("&") if len(p.strip()) > 3]
            cur = {"term": term.strip(), "names": _clean(names), "fields": {}}
            entries.append(cur)
            continue
        f = re.match(r"^\s*-\s+\*\*(.+?):\*\*\s*(.*)$", line)
        if cur and f:
            cur["fields"][f.group(1).strip().lower()] = f.group(2).strip()
        elif cur and line.startswith("## "):
            cur = None
    _cache.update(path=path, mtime=mtime, entries=entries)
    return entries


GENERIC = {"material", "texture", "mesh", "shader", "volume", "channel", "layer", "rig", "editor", "effects", "sfx",
           "vfx", "fog", "uv", "plugin", "import", "export", "collision", "decal", "particle", "depth", "instance",
           "baking", "quad", "topology", "metallic", "booleans"}
# Plain words that only count as the term when said this way (a one-word term in its own entry still matches).


def _clean(names):
    out = []
    for n in names:
        n = re.sub(r"\s+", " ", n).strip(" .\"'")
        if len(n) < 2 or n.lower() in (o.lower() for o in out):
            continue
        out.append(n)
    return out


def _pattern(name):
    if len(name) > 4 and name.lower().endswith("s") and not name.lower().endswith("ss"):
        name = name[:-1]  # "Trim sheets" also matches "trim sheet"
    word = re.escape(name).replace(r"\ ", r"[\s-]+")
    if name.isupper() and len(name) <= 5:  # abbreviations: case-sensitive (VAT, not "vat")
        return re.compile(rf"(?<![A-Za-z]){word}s?(?![A-Za-z])")
    return re.compile(rf"(?<![A-Za-z]){word}(?:s|es)?(?![A-Za-z])", re.I)


def find(entries, text, limit=8):
    """Entries whose term/alias appears in `text`, longest match first, at most `limit`."""
    hits = []
    for e in entries:
        for n in sorted(e["names"], key=len, reverse=True):
            if n.lower() in GENERIC and (n != e["term"] or len(e["names"]) > 1):
                continue  # a generic word matches only as a one-word entry's own name
            if _pattern(n).search(text or ""):
                hits.append((len(n), e))
                break
    hits.sort(key=lambda x: -x[0])
    seen, out = set(), []
    for _, e in hits:
        if e["term"] not in seen:
            seen.add(e["term"])
            out.append(e)
    return out[:limit]


def brief(entries, fields=("what it is", "why it is used", "on screen"), width=260):
    lines = []
    for e in entries:
        parts = [f"{f}: {e['fields'][f][:width]}" for f in fields if e["fields"].get(f)]
        lines.append(f"- {e['term']}: " + " | ".join(parts))
    return "\n".join(lines)


def on_screen(entries, text):
    """'show <term>: <what to show>' for every term in `text`; '' if none."""
    return "; ".join(f"for '{e['term']}' show {e['fields']['on screen'][:200]}"
                     for e in find(entries, text, limit=3) if e["fields"].get("on screen"))
