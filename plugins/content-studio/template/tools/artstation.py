"""ArtStation: find projects, pull every image/video from one, and keep the artist credit.

ArtStation blocks plain requests (Cloudflare), so its JSON goes through Firecrawl.
Each project or artist load costs 1 Firecrawl credit; discovery uses Brave instead.
"""

import html
import json
import re
import urllib.parse

import engine
from engine import ApiError

YT_ID = re.compile(r"(?:youtube(?:-nocookie)?\.com/(?:embed/|watch\?v=)|youtu\.be/)([\w-]{11})")


def fetch_json(url):
    k = engine.key("FIRECRAWL_API_KEY")
    if not k:
        raise ApiError("ArtStation needs FIRECRAWL_API_KEY in .env (it blocks plain requests).")
    res = engine.http_json("https://api.firecrawl.dev/v1/scrape", {"Authorization": f"Bearer {k}"},
                           {"url": url, "formats": ["rawHtml"]}, timeout=60)
    raw = (res.get("data") or {}).get("rawHtml") or ""
    pre = re.search(r"<pre[^>]*>(.*?)</pre>", raw, re.S)  # Firecrawl wraps JSON in an escaped <pre>
    raw = html.unescape(pre.group(1)) if pre else raw
    m = re.search(r"[\[{].*[\]}]", raw, re.S)
    try:
        return json.loads(m.group(0)) if m else {}
    except json.JSONDecodeError:
        raise ApiError("ArtStation sent a page instead of data. Try again in a minute.")


def parse_link(link):
    """('project', hash) / ('user', username) / (None, None) from anything pasted."""
    link = (link or "").strip()
    m = re.search(r"artstation\.com/(?:artwork|projects)/([\w-]+)", link)
    if m:
        return "project", m.group(1)
    m = re.match(r"https?://([\w-]+)\.artstation\.com", link)
    if m and m.group(1) not in ("www", "cdna", "cdnb", "cdn"):
        return "user", m.group(1)
    m = re.search(r"artstation\.com/([\w-]+)/?(?:$|\?|albums|likes)", link)
    if m and m.group(1) not in ("artwork", "search", "learning", "marketplace", "jobs", "prints"):
        return "user", m.group(1)
    if re.fullmatch(r"[\w-]{2,40}", link):
        return "user", link
    return None, None


def project(hash_id):
    if not re.fullmatch(r"[\w-]{3,20}", hash_id or ""):
        raise ApiError("That isn't an ArtStation project id.")
    p = fetch_json(f"https://www.artstation.com/projects/{hash_id}.json")
    if not p.get("assets"):
        raise ApiError("That ArtStation project has no images (or it's private).")
    user = p.get("user") or {}
    artist = {"name": user.get("full_name") or user.get("username") or "",
              "username": user.get("username") or "",
              "headline": user.get("headline") or "",
              "url": user.get("permalink") or f"https://www.artstation.com/{user.get('username', '')}"}
    page = p.get("permalink") or f"https://www.artstation.com/artwork/{hash_id}"
    base = {"source": "artstation", "free": False, "site": "ArtStation", "page": page,
            "creator": artist["name"], "username": artist["username"], "rights": "artist"}
    assets = []
    for i, a in enumerate(p["assets"], 1):
        kind = a.get("asset_type") or ""
        embed = a.get("player_embedded") or ""
        yt = YT_ID.search(embed)
        if yt:
            assets.append({**base, "kind": "youtube", "yt": yt.group(1), "title": f"{p.get('title', '')} - video {i}",
                           "thumb": f"https://i.ytimg.com/vi/{yt.group(1)}/hqdefault.jpg"})
        elif a.get("has_embedded_player") or kind in ("video", "video_clip", "marmoset", "pano", "model3d"):
            assets.append({**base, "kind": "video", "watch_only": True, "label": kind.replace("_", " "),
                           "title": f"{p.get('title', '')} - {kind.replace('_', ' ')} {i}",
                           "thumb": a.get("image_url") or "", "media": None})
        elif a.get("image_url"):
            url = a["image_url"]
            assets.append({**base, "kind": "image", "title": f"{p.get('title', '')} - image {i}",
                           "thumb": url, "media": url.replace("/large/", "/4k/"), "fallback": url,
                           "w": a.get("width"), "h": a.get("height")})
    return {"title": p.get("title") or "", "page": page, "artist": artist,
            "software": [s.get("name") for s in p.get("software_items") or [] if s.get("name")],
            "assets": assets}


def user_projects(username):
    data = fetch_json(f"https://www.artstation.com/users/{urllib.parse.quote(username)}/projects.json?page=1")
    rows = data.get("data") if isinstance(data, dict) else data
    if not rows:
        raise ApiError(f"No public projects for '{username}'.")
    return {"username": username, "projects": [{
        "hash": r.get("hash_id") if re.fullmatch(r"[\w-]{3,20}", str(r.get("hash_id"))) else "", "title": r.get("title") or "",
        "thumb": (r.get("cover") or {}).get("small_square_url") or (r.get("cover") or {}).get("thumb_url") or "",
        "page": r.get("permalink") or ""} for r in rows if r.get("hash_id")]}


def discover(q):
    """ArtStation projects for a topic, found through Brave web search (no Firecrawl credits)."""
    q = (q or "").strip()
    if not q:
        raise ApiError("Type what you're looking for, e.g. 'stylized brick wall substance designer'.")
    res = engine.brave_get("web", f"site:artstation.com/artwork {q}")
    out, seen = [], set()
    for r in (res.get("web") or {}).get("results") or []:
        kind, h = parse_link(r.get("url", ""))
        if kind != "project" or h in seen:
            continue
        seen.add(h)
        out.append({"hash": h, "title": re.sub(r"^ArtStation - ", "", r.get("title") or ""),
                    "desc": re.sub(r"<[^>]+>", "", r.get("description") or ""), "page": r.get("url"),
                    "thumb": (r.get("thumbnail") or {}).get("src") or ""})
    return {"q": q, "projects": out}
