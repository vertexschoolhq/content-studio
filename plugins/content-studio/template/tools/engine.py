"""Footage Finder - local visuals search for Shorts.

Shot list in -> Brave images/videos + Pixabay images/videos, grouped by shot.
Grab page pulls every image from a wiki / Reddit / news page.
Save downloads into library/<project>/ and logs credits.csv.

Standard library only. Python 3.10+. Run: python app.py  ->  http://localhost:8787
"""

import concurrent.futures as cf
import csv
import hashlib
import json
import mimetypes
import os
import re
import shutil
import subprocess
import tempfile
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from datetime import datetime
from html.parser import HTMLParser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent
LIBRARY = ROOT / "library"
PORT = int(os.environ.get("FOOTAGE_FINDER_PORT", "8787"))
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/128.0 Safari/537.36")
MAX_DOWNLOAD = 300 * 1024 * 1024  # 300 MB cap per file
PER_SOURCE = 12                   # results per source per shot


# ---------------------------------------------------------------- config ---

def load_env():
    """Read .env (KEY=VALUE). Also catches Notepad's '.env.txt' mistake."""
    env, warning = {}, None
    path = ROOT / ".env"
    if not path.exists() and (ROOT / ".env.txt").exists():
        path = ROOT / ".env.txt"
        warning = ("Your keys file is named '.env.txt'. It still works, but rename it "
                   "to '.env' (Save As -> 'All files').")
    if path.exists():
        for line in path.read_text(encoding="utf-8-sig").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            env[k.strip()] = v.strip().strip('"').strip("'")
    return env, warning


def key(name):
    return load_env()[0].get(name, "").strip()


# ------------------------------------------------------------------ http ---

def ua_for(url):
    """archive.org rate-limits browser-looking clients; it prefers an honest name."""
    return "FootageFinder/1.0 (personal research tool)" if "archive.org" in url[:40] else UA


class ApiError(Exception):
    pass


def http_get(url, headers=None, timeout=20):
    req = urllib.request.Request(url, headers={"User-Agent": ua_for(url), **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.read(), r.headers.get("Content-Type", "")
    except urllib.error.HTTPError as e:
        raise ApiError(f"HTTP {e.code}: {friendly_http(e.code)} {error_text(e)}".strip())
    except urllib.error.URLError as e:
        raise ApiError(f"Network error: {e.reason}")
    except TimeoutError:
        raise ApiError("Timed out")


def http_json(url, headers=None, data=None, timeout=25):
    hdrs = {"User-Agent": ua_for(url), "Accept": "application/json", **(headers or {})}
    body = None
    if data is not None:
        body = json.dumps(data).encode()
        hdrs["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=body, headers=hdrs)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8", "replace"))
    except urllib.error.HTTPError as e:
        raise ApiError(f"HTTP {e.code}: {friendly_http(e.code)} {error_text(e)}".strip())
    except urllib.error.URLError as e:
        raise ApiError(f"Network error: {e.reason}")
    except TimeoutError:
        raise ApiError("Timed out")
    except json.JSONDecodeError:
        raise ApiError("Got a non-JSON reply")


def error_text(e):
    """Short reason from an error reply - skip it when it's a whole HTML page."""
    text = e.read()[:2000].decode("utf-8", "replace").strip()
    if text.startswith("<"):
        return ""
    try:
        j = json.loads(text)
        err = j.get("error") if isinstance(j, dict) else None
        detail = (err.get("detail") or err.get("message")) if isinstance(err, dict) else err
        return str(detail or j.get("message") or text)[:200]
    except (json.JSONDecodeError, AttributeError):
        return text[:200]


def friendly_http(code):
    return {
        400: "bad request.",
        401: "key rejected - check it in .env.",
        403: "access denied - key wrong or plan doesn't include this.",
        404: "not found.",
        422: "invalid request.",
        429: "rate limited - slow down or wait a minute.",
    }.get(code, "")


# --------------------------------------------------------------- sources ---

_brave_lock = threading.Lock()
_brave_last = [0.0]


def brave_get(endpoint, q):
    """Brave's free plan allows ~1 request/sec, so calls are serialized."""
    k = key("BRAVE_API_KEY")
    if not k:
        raise ApiError("No BRAVE_API_KEY in .env")
    rps = float(key("BRAVE_RPS") or 1)
    gap = 1.0 / max(rps, 0.1) + 0.05
    url = (f"https://api.search.brave.com/res/v1/{endpoint}/search?"
           + urllib.parse.urlencode({"q": q, "count": 20, "safesearch": "strict"
                                     if endpoint == "images" else "moderate"}))
    for attempt in range(2):
        with _brave_lock:
            wait = _brave_last[0] + gap - time.time()
            if wait > 0:
                time.sleep(wait)
            _brave_last[0] = time.time()
        try:
            return http_json(url, {"X-Subscription-Token": k})
        except ApiError as e:
            if "HTTP 429" in str(e) and attempt == 0:
                time.sleep(1.5)
                continue
            raise


def brave_images(q):
    out = []
    for r in brave_get("images", q).get("results", [])[:PER_SOURCE]:
        props = r.get("properties") or {}
        thumb = (r.get("thumbnail") or {}).get("src")
        full = props.get("url") or thumb
        if not full:
            continue
        out.append({
            "kind": "image", "source": "brave", "free": False,
            "title": r.get("title") or "", "thumb": thumb or full,
            "media": full, "page": r.get("url") or "",
            "site": r.get("source") or host(r.get("url", "")),
            "w": props.get("width"), "h": props.get("height"),
        })
    return out


def brave_videos(q):
    out = []
    for r in brave_get("videos", q).get("results", [])[:PER_SOURCE]:
        v = r.get("video") or {}
        out.append({
            "kind": "video", "source": "brave", "free": False, "watch_only": True,
            "title": r.get("title") or "", "thumb": (r.get("thumbnail") or {}).get("src", ""),
            "media": None, "page": r.get("url") or "",
            "site": v.get("publisher") or host(r.get("url", "")),
            "duration": v.get("duration") or "", "creator": v.get("creator") or "",
        })
    return out


def pixabay(endpoint, q):
    k = key("PIXABAY_API_KEY")
    if not k:
        raise ApiError("No PIXABAY_API_KEY in .env")
    base = "https://pixabay.com/api/" + ("videos/" if endpoint == "videos" else "")
    url = base + "?" + urllib.parse.urlencode({
        "key": k, "q": q[:100], "per_page": max(PER_SOURCE, 3), "safesearch": "true"})
    return http_json(url).get("hits", [])


def pixabay_images(q):
    return [{
        "kind": "image", "source": "pixabay", "free": True,
        "title": h.get("tags", ""), "thumb": h.get("webformatURL") or h.get("previewURL"),
        "media": h.get("largeImageURL") or h.get("webformatURL"),
        "page": h.get("pageURL", ""), "site": "pixabay.com",
        "creator": h.get("user", ""), "w": h.get("imageWidth"), "h": h.get("imageHeight"),
    } for h in pixabay("images", q)[:PER_SOURCE]]


def pixabay_videos(q):
    out = []
    for h in pixabay("videos", q)[:PER_SOURCE]:
        vids = h.get("videos") or {}
        best = next((vids[s] for s in ("large", "medium", "small", "tiny")
                     if vids.get(s, {}).get("url")), None)
        if not best:
            continue
        thumb = next((vids[s].get("thumbnail") for s in ("medium", "small", "tiny", "large")
                      if vids.get(s, {}).get("thumbnail")), "")
        out.append({
            "kind": "video", "source": "pixabay", "free": True,
            "title": h.get("tags", ""), "thumb": thumb,
            "preview": (vids.get("tiny") or {}).get("url") or best["url"],
            "media": best["url"], "page": h.get("pageURL", ""), "site": "pixabay.com",
            "creator": h.get("user", ""), "w": best.get("width"), "h": best.get("height"),
            "duration": f"{h.get('duration', 0)}s",
        })
    return out


SOURCES = {
    "brave_images": brave_images,
    "brave_videos": brave_videos,
    "pixabay_images": pixabay_images,
    "pixabay_videos": pixabay_videos,
}


def search(shots, sources):
    shots = [s.strip() for s in shots if s.strip()][:20]
    sources = [s for s in sources if s in SOURCES] or list(SOURCES)
    groups = [{"shot": i + 1, "query": q, "results": [], "errors": {}}
              for i, q in enumerate(shots)]
    with cf.ThreadPoolExecutor(max_workers=8) as pool:
        futures = {pool.submit(SOURCES[src], g["query"]): (g, src)
                   for g in groups for src in sources}
        for fut in cf.as_completed(futures):
            g, src = futures[fut]
            try:
                g.setdefault("by_source", {})[src] = fut.result()
            except Exception as e:  # noqa: BLE001 - show any failure in the UI
                g["errors"][src] = str(e)
    for g in groups:  # Brave images first: they're the on-topic game shots
        by = g.pop("by_source", {})
        for src in ("brave_images", "pixabay_images", "pixabay_videos", "brave_videos"):
            g["results"].extend(by.get(src, []))
    return groups


# ------------------------------------------------------------- grab page ---

IMG_EXT = re.compile(r"\.(jpe?g|png|webp|gif|avif|bmp)(\?|#|$)", re.I)
JUNK = re.compile(r"(sprite|favicon|logo|icon|avatar|emoji|badge|pixel|spacer|blank|"
                  r"tracking|1x1|placeholder|loader|button|banner-ad|/ads?/)", re.I)


class ImgParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.found = []  # (url, alt)
        self.title = ""
        self._in_title = False

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "title":
            self._in_title = True
        elif tag == "img":
            alt = a.get("alt") or ""
            for attr in ("data-src", "data-original", "data-lazy-src", "data-image", "src"):
                if a.get(attr) and not a[attr].startswith("data:"):
                    self.found.append((a[attr], alt))
                    break
            for attr in ("srcset", "data-srcset"):
                if a.get(attr):
                    best = biggest_from_srcset(a[attr])
                    if best:
                        self.found.append((best, alt))
        elif tag == "source" and a.get("srcset"):
            best = biggest_from_srcset(a["srcset"])
            if best:
                self.found.append((best, ""))
        elif tag == "meta" and (a.get("property") or a.get("name") or "").lower() in (
                "og:image", "og:image:url", "twitter:image", "twitter:image:src"):
            if a.get("content"):
                self.found.append((a["content"], "page preview image"))
        elif tag == "a" and a.get("href") and IMG_EXT.search(a["href"]):
            self.found.append((a["href"], a.get("title") or ""))

    def handle_endtag(self, tag):
        if tag == "title":
            self._in_title = False

    def handle_data(self, data):
        if self._in_title:
            self.title += data


def biggest_from_srcset(srcset):
    best, best_w = None, -1
    for part in srcset.split(","):
        bits = part.strip().split()
        if not bits:
            continue
        w = 1
        if len(bits) > 1:
            m = re.match(r"([\d.]+)[wx]", bits[1])
            w = float(m.group(1)) if m else 1
        if w > best_w:
            best, best_w = bits[0], w
    return best


def upgrade(url):
    """Turn known thumbnail URLs into the full-size original."""
    # Fandom: .../revision/latest/scale-to-width-down/250?cb=... -> .../revision/latest?cb=...
    if "static.wikia.nocookie.net" in url:
        url = re.sub(r"/revision/latest/(scale-to-width-down|scale-to-width|"
                     r"thumbnail-down|smart|top-crop|zoom-crop|window-crop)[^?]*",
                     "/revision/latest", url)
    # Wikipedia / Wikimedia: /thumb/a/ab/File.jpg/220px-File.jpg -> /a/ab/File.jpg
    if "wikimedia.org" in url:
        url = re.sub(r"[?&]utm_[^&]*", "", url).rstrip("?&")
        m = re.match(r"https?://(?:upload|thumb)\.wikimedia\.org(/.+?)/thumb/(.+?)/[^/]+$", url)
        if m:
            url = f"https://upload.wikimedia.org{m.group(1)}/{m.group(2)}"
        url = url.replace("://thumb.wikimedia.org", "://upload.wikimedia.org")
    # Reddit previews -> original on i.redd.it
    m = re.match(r"https?://preview\.redd\.it/([^?]+)", url)
    if m:
        name = m.group(1)
        if "-" in name and re.search(r"-[a-z0-9]{10,}\.\w+$", name):
            name = name.rsplit("-", 1)[1]  # "some-title-abc123.jpg" -> "abc123.jpg"
        url = f"https://i.redd.it/{name}"
    url = url.replace("&amp;", "&")
    return url


COPY_TIP = ("Open the page in your browser, right-click the image -> 'Copy image address', "
            "and paste that link here instead.")


def fandom_images(page_url):
    """Fandom pages sit behind a bot check, but the wiki's own API doesn't."""
    u = urllib.parse.urlsplit(page_url)
    m = re.match(r"(/[a-z-]+)?/wiki/(.+)", u.path)
    if not m:
        raise ApiError("That doesn't look like a Fandom article link.")
    title = urllib.parse.unquote(m.group(2))
    api = f"{u.scheme}://{u.netloc}{m.group(1) or ''}/api.php?" + urllib.parse.urlencode({
        "action": "query", "generator": "images", "titles": title, "gimlimit": "200",
        "prop": "imageinfo", "iiprop": "url|size", "format": "json", "redirects": "1"})
    pages = (http_json(api).get("query") or {}).get("pages") or {}
    found = []
    for p in pages.values():
        info = (p.get("imageinfo") or [{}])[0]
        if info.get("url") and min(info.get("width", 0), info.get("height", 0)) >= 150:
            found.append((info["url"], p.get("title", "").removeprefix("File:")))
    return found, title.replace("_", " ")


def direct_image(page_url):
    """A pasted link that is itself an image file."""
    req = urllib.request.Request(page_url, method="HEAD", headers={"User-Agent": ua_for(page_url)})
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            return r.headers.get("Content-Type", "").startswith("image/")
    except (urllib.error.URLError, TimeoutError, ValueError):
        return bool(IMG_EXT.search(page_url))


def fetch_html(page_url):
    fk = key("FIRECRAWL_API_KEY")
    if fk:
        try:
            r = http_json("https://api.firecrawl.dev/v1/scrape",
                          {"Authorization": f"Bearer {fk}"},
                          {"url": page_url, "formats": ["rawHtml"]}, timeout=60)
            html = (r.get("data") or {}).get("rawHtml") or (r.get("data") or {}).get("html")
            if html:
                return html, "firecrawl"
        except ApiError:
            pass  # fall back to direct fetch
    for attempt in range(3):
        try:
            raw, ctype = http_get(page_url, {"Accept": "text/html,*/*"})
            break
        except ApiError as e:
            if "HTTP 429" not in str(e) or attempt == 2:
                raise
            time.sleep(3 * (attempt + 1))  # archive.org asks clients to back off
    charset = "utf-8"
    m = re.search(r"charset=([\w-]+)", ctype or "")
    if m:
        charset = m.group(1)
    return raw.decode(charset, "replace"), "direct"


def grab(page_url):
    if not re.match(r"https?://", page_url):
        raise ApiError("Paste a full link starting with http:// or https://")
    site = host(page_url).lower()
    if re.search(r"(^|\.)(reddit\.com|redd\.it)$", site) and not IMG_EXT.search(page_url):
        raise ApiError("Reddit blocks tools that aren't logged in. " + COPY_TIP)
    via, title, found = "direct", "", []
    if IMG_EXT.search(urllib.parse.urlsplit(page_url).path) or direct_image(page_url):
        found, title, via = [(page_url, "")], "Direct image link", "image link"
    elif site.endswith(".fandom.com"):
        found, title = fandom_images(page_url)
        via = "fandom api"
    else:
        try:
            html, via = fetch_html(page_url)
        except ApiError as e:
            if re.search(r"HTTP (401|403|429|503)", str(e)):
                raise ApiError("This site blocked the request (bot check). "
                               + ("" if key("FIRECRAWL_API_KEY") else
                                  "A Firecrawl key in .env usually gets past this. Or: ")
                               + COPY_TIP)
            raise
        p = ImgParser()
        p.feed(html)
        found, title = p.found, p.title.strip()

    seen, out = set(), []
    for src, alt in found:
        raw = urllib.parse.urljoin(page_url, src.strip())
        if (re.search(r"/thumb/.+\.svg/", raw) or re.search(r"/wiki/(File|Image):", raw)
                or re.search(r"archive\.org/(_static|static/|images/)", raw)):
            continue  # svg icons rendered as png, and wiki file-description pages
        full = upgrade(raw)
        if not full.startswith("http") or full.lower().split("?")[0].endswith(".svg"):
            continue
        parts = urllib.parse.urlsplit(full)
        if (JUNK.search(parts.path.rsplit("/", 1)[-1] + "?" + parts.query)
                or JUNK.search(alt or "zz") or "/Special:" in parts.path):
            continue
        k = full.split("?")[0] if "wikia" not in full else full
        if k in seen:
            continue
        seen.add(k)
        out.append({"kind": "image", "source": short_site(site),
                    "free": False, "title": alt or "", "thumb": full, "media": full,
                    "page": page_url, "site": host(page_url)})
    return {"title": title, "via": via, "results": out[:150]}


# ------------------------------------------------------------------ news ---

def brave_news(q):
    """News articles about the story: proof shots and image pages. 1 Brave request per search."""
    q = (q or "").strip()
    if not q:
        raise ApiError("Type the story, e.g. corrupted blood world of warcraft")
    out = []
    for r in brave_get("news", q).get("results", [])[:20]:
        meta = r.get("meta_url") or {}
        out.append({"title": r.get("title", ""), "url": r.get("url", ""), "desc": r.get("description", ""),
                    "age": r.get("age") or r.get("page_age") or "", "site": meta.get("hostname", host(r.get("url", ""))).replace("www.", ""),
                    "thumb": (r.get("thumbnail") or {}).get("src", "")})
    return {"q": q, "articles": out}


# ----------------------------------------------------------------- giphy ---

def giphy_search(kind, q):
    """GIFs come back as MP4 (CapCut-friendly); stickers as GIFs so transparency survives."""
    k = key("GIPHY_API_KEY")
    if not k:
        raise ApiError("No GIPHY_API_KEY in .env")
    j = http_json(f"https://api.giphy.com/v1/{kind}/search?" + urllib.parse.urlencode(
        {"api_key": k, "q": q[:50], "limit": 50, "rating": "pg-13", "lang": "en"}))
    out = []
    for g in j.get("data", []):
        im = g.get("images") or {}
        orig, small = im.get("original") or {}, im.get("fixed_width") or {}
        user = (g.get("user") or {}).get("display_name") or g.get("username") or ""
        base = {"source": "giphy", "free": False, "site": "GIPHY", "page": g.get("url", ""),
                "title": g.get("title") or q, "creator": user, "w": orig.get("width"), "h": orig.get("height")}
        if kind == "stickers":
            if orig.get("url"):
                out.append({**base, "kind": "image", "label": "sticker", "fit": "contain",
                            "thumb": small.get("url") or orig["url"], "media": orig["url"]})
        elif orig.get("mp4"):
            out.append({**base, "kind": "video", "label": "gif", "thumb": small.get("webp") or small.get("url", ""),
                        "media": orig["mp4"], "preview": small.get("mp4") or orig["mp4"]})
    return out


def memes(q, kinds):
    q = (q or "").strip()
    if not q:
        raise ApiError("Type what you're looking for, e.g. wasted, you died, facepalm.")
    kinds = ["gifs"]  # stickers removed 2026-10-13 at the creator's request
    groups = []
    for kind in kinds:
        try:
            groups.append({"kind": kind, "results": giphy_search(kind, q), "error": None})
        except ApiError as e:
            groups.append({"kind": kind, "results": [], "error": str(e)})
    return {"q": q, "groups": groups}


# -------------------------------------------------------------- game art ---

def steam_game(game):
    """Official screenshots + trailers from the game's Steam store page."""
    hits = http_json("https://store.steampowered.com/api/storesearch/?" + urllib.parse.urlencode(
        {"term": game, "cc": "us", "l": "en"})).get("items", [])
    if not hits:
        raise ApiError(f"'{game}' isn't on Steam (Blizzard and Riot games usually aren't).")
    want = game.lower().strip()
    hit = next((h for h in hits if h.get("name", "").lower() == want), hits[0])
    app_id = hit["id"]
    data = (http_json(f"https://store.steampowered.com/api/appdetails?appids={app_id}&l=en")
            .get(str(app_id)) or {}).get("data") or {}
    name, page = data.get("name") or hit.get("name", game), f"https://store.steampowered.com/app/{app_id}/"
    base = {"source": "steam", "free": False, "site": "Steam", "page": page, "creator": name}
    out = []
    if data.get("header_image"):
        out.append({**base, "kind": "image", "label": "header", "title": f"{name} - store header",
                    "thumb": data["header_image"], "media": data["header_image"]})
    for i, sc in enumerate(data.get("screenshots", [])[:16]):
        out.append({**base, "kind": "image", "label": "screenshot", "title": f"{name} - screenshot {i + 1}",
                    "thumb": sc.get("path_thumbnail") or sc.get("path_full"), "media": sc.get("path_full")})
    for mv in data.get("movies", [])[:8]:
        stream = mv.get("hls_h264")
        mp4 = (mv.get("mp4") or {}).get("max") or (mv.get("mp4") or {}).get("480")
        if not (stream or mp4):
            continue
        out.append({**base, "kind": "video", "label": "trailer", "title": f"{name} - {mv.get('name', 'trailer')}",
                    "thumb": mv.get("thumbnail", ""), "media": mp4 or stream, "stream": not mp4,
                    "preview": mp4 or None})
    # Developer/publisher names let the source check (sources.py) recognise the studio's own site.
    return {"name": name, "results": out, "owners": (data.get("developers") or []) + (data.get("publishers") or [])}


def sgdb_get(path):
    k = key("STEAMGRIDDB_API_KEY")
    if not k:
        raise ApiError("No STEAMGRIDDB_API_KEY in .env")
    j = http_json("https://www.steamgriddb.com/api/v2/" + path, {"Authorization": f"Bearer {k}"})
    if not j.get("success", True):
        raise ApiError("; ".join(j.get("errors") or ["SteamGridDB said no"]))
    return j.get("data") or []


def sgdb_game(game):
    """Logos, heroes (wide banners) and grids (covers) from SteamGridDB."""
    hits = sgdb_get("search/autocomplete/" + urllib.parse.quote(game))
    if not hits:
        raise ApiError(f"SteamGridDB has nothing for '{game}'.")
    gid, name = hits[0]["id"], hits[0].get("name", game)
    out = []
    for kind, path, n in (("logo", f"logos/game/{gid}?types=static", 8),
                          ("hero", f"heroes/game/{gid}?types=static", 8),
                          ("grid", f"grids/game/{gid}?types=static&dimensions=600x900,920x430,460x215", 10)):
        try:
            rows = sgdb_get(path)
        except ApiError:
            continue
        for r in rows[:n]:
            if not r.get("url"):
                continue
            out.append({"kind": "image", "label": kind, "source": "steamgriddb", "free": False,
                        "site": "SteamGridDB", "title": f"{name} - {kind}",
                        "thumb": r.get("thumb") or r["url"], "media": r["url"],
                        "page": f"https://www.steamgriddb.com/{kind}/{r.get('id')}",
                        "creator": (r.get("author") or {}).get("name", ""),
                        "w": r.get("width"), "h": r.get("height"), "fit": "contain" if kind == "logo" else ""})
    return {"name": name, "results": out}


def game_art(game):
    game = (game or "").strip()
    if not game:
        raise ApiError("Type the game's name first.")
    res, errors, names, by = [], {}, [], {}
    with cf.ThreadPoolExecutor(max_workers=2) as pool:
        futs = {pool.submit(steam_game, game): "steam", pool.submit(sgdb_game, game): "steamgriddb"}
        for f in cf.as_completed(futs):
            try:
                by[futs[f]] = f.result()
            except Exception as e:  # noqa: BLE001
                errors[futs[f]] = str(e)
    for src in ("steam", "steamgriddb"):
        if src in by:
            res.extend(by[src]["results"])
            names.append(by[src]["name"])
    return {"game": names[0] if names else game, "results": res, "errors": errors}


# --------------------------------------------------------------- wayback ---

def wayback_list(site, year):
    """Saved copies of a site's pages from one year, via the Wayback CDX API."""
    site = re.sub(r"^https?://", "", (site or "").strip()).strip("/")
    if not site or "." not in site:
        raise ApiError("Type a site, like worldofwarcraft.com/news")
    year = int(year or 2005)
    q = urllib.parse.urlencode({"url": site, "matchType": "prefix", "from": year, "to": year,
                                "output": "json", "filter": ["statuscode:200", "mimetype:text/html"],
                                "collapse": "urlkey", "limit": 400}, doseq=True)
    rows = http_json("https://web.archive.org/cdx/search/cdx?" + q, timeout=60)
    out = []
    for r in rows[1:]:
        ts, orig = r[1], r[2]
        path = re.sub(r"^https?://[^/]+", "", orig).split(";jsessionid")[0] or "/"
        out.append({"ts": ts, "date": f"{ts[:4]}-{ts[4:6]}-{ts[6:8]}", "original": orig, "path": path,
                    "url": f"https://web.archive.org/web/{ts}/{orig}"})
    out.sort(key=lambda r: r["ts"])
    return {"site": site, "year": year, "snapshots": out}


def wayback_screenshot(item):
    """PNG of a page as proof: a Wayback snapshot (toolbar stripped) or any live article."""
    url = item.get("url", "")
    m = re.match(r"https?://web\.archive\.org/web/(\d+)[a-z_]*/(.+)", url)
    if not m:
        if not re.match(r"https?://", url):
            raise ApiError("That isn't a page link.")
        return page_screenshot(item)
    ts, orig = m.groups()
    exe = find_app_browser()
    if not exe:
        raise ApiError("Page screenshots need Microsoft Edge or Chrome installed.")
    folder = LIBRARY / safe_name(item.get("project"))
    folder.mkdir(parents=True, exist_ok=True)
    shot = int(item.get("shot") or 0)
    name = f"shot{shot}_wayback_{ts[:8]}_{hashlib.sha1(orig.encode()).hexdigest()[:4]}.png"
    clean = f"https://web.archive.org/web/{ts}if_/{orig}"  # if_ = page without the Wayback toolbar
    with tempfile.TemporaryDirectory() as prof:
        try:
            subprocess.run([str(exe), "--headless=new", "--disable-gpu", "--hide-scrollbars",
                            f"--user-data-dir={prof}", "--window-size=1280,1600",
                            "--virtual-time-budget=10000", f"--screenshot={folder / name}", clean],
                           capture_output=True, timeout=90,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except subprocess.TimeoutExpired:
            raise ApiError("The old page took too long to load. Try another snapshot.")
    if not (folder / name).exists():
        raise ApiError("Edge couldn't take the screenshot. Try another snapshot.")
    write_credit(folder, shot, name, "wayback", False, item.get("title") or orig,
                 f"archived {ts[:4]}-{ts[4:6]}-{ts[6:8]}", item.get("url"), clean)
    return {"file": name, "folder": str(folder)}


def page_screenshot(item):
    url = item["url"]
    exe = find_app_browser()
    if not exe:
        raise ApiError("Page screenshots need Microsoft Edge or Chrome installed.")
    folder = LIBRARY / safe_name(item.get("project"))
    folder.mkdir(parents=True, exist_ok=True)
    shot = int(item.get("shot") or 0)
    name = f"shot{shot}_news_{safe_name(short_site(host(url)), 'page')[:16]}_{hashlib.sha1(url.encode()).hexdigest()[:4]}.png"
    with tempfile.TemporaryDirectory() as prof:
        try:
            subprocess.run([str(exe), "--headless=new", "--disable-gpu", "--hide-scrollbars",
                            f"--user-data-dir={prof}", "--window-size=1280,1600", "--virtual-time-budget=10000",
                            f"--screenshot={folder / name}", url],
                           capture_output=True, timeout=90, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except subprocess.TimeoutExpired:
            raise ApiError("The page took too long to load.")
    if not (folder / name).exists():
        raise ApiError("Edge couldn't take the screenshot.")
    write_credit(folder, shot, name, "news", False, item.get("title") or url, host(url), url, url)
    return {"file": name, "folder": str(folder)}


# ------------------------------------------------------------- save help ---

def ffmpeg_path():
    found = shutil.which("ffmpeg")
    if found:
        return found
    winget = Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft" / "WinGet" / "Packages"
    hits = sorted(winget.glob("*FFmpeg*/**/bin/ffmpeg.exe")) if winget.exists() else []
    return str(hits[-1]) if hits else None


def write_credit(folder, shot, name, source, free, title, creator, page, media):
    credits = folder / "credits.csv"
    new = not credits.exists()
    with credits.open("a", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        if new:
            w.writerow(["saved_at", "shot", "file", "source", "rights", "title",
                        "creator", "page_url", "media_url"])
        w.writerow([datetime.now().isoformat(timespec="seconds"), shot, name, source,
                    "Pixabay license (free)" if free else "CHECK RIGHTS - screenshot/brief use only",
                    title or "", creator or "", page or "", media])


def save_stream(item, folder, name):
    """Steam trailers are HLS streams; ffmpeg joins them into one MP4."""
    exe = ffmpeg_path()
    if not exe:
        raise ApiError("Saving trailers needs ffmpeg. Install it with: winget install Gyan.FFmpeg")
    try:
        r = subprocess.run([exe, "-y", "-loglevel", "error", "-i", item["media"], "-c", "copy",
                            "-bsf:a", "aac_adtstoasc", str(folder / name)], capture_output=True,
                           timeout=300, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except subprocess.TimeoutExpired:
        raise ApiError("The trailer took over 5 minutes to download - skipped.")
    if r.returncode or not (folder / name).exists():
        raise ApiError("ffmpeg couldn't save that trailer: " + r.stderr.decode("utf-8", "replace")[-160:])
    return (folder / name).stat().st_size


# ------------------------------------------------------------- ask claude ---

ASK_SYSTEM = """You write shot lists for Player One Files, a YouTube Shorts channel of true gaming stories
(a real person + a famous game + an absurd fail or punishment). Each Short is 30-37 seconds; a top picture
window changes about every 6 seconds, so a Short needs about 5 visuals, in story order.
For each visual write a Footage Finder search line: the game name plus the specific thing, 2-5 words,
in the words fans use (e.g. "world of warcraft hunter pet", not "pet"). Pick the best tab for each shot:
"Shot list" (real in-game screenshots), "Game art" (official screenshots, trailers, logos),
"News" (a headline as proof), "Wayback" (the original announcement from when it happened),
"Memes" (one punchline reaction, max one per Short). Never suggest TV or movie clips.
Reply with JSON only, no prose, no code fences:
{"game": "<exact game name for Steam/SteamGridDB>", "shots": [{"search": "...", "tab": "...", "beat": "<the script moment it covers, under 10 words>"}]}"""


def claude_exe():
    found = shutil.which("claude")
    if found:
        return found
    local = Path.home() / ".local" / "bin" / ("claude.exe" if sys.platform.startswith("win") else "claude")
    return str(local) if local.exists() else None


def ask_claude(text):
    """Turns a script or story idea into 5 search lines, via Claude Code on the creator's subscription."""
    text = (text or "").strip()
    if len(text) < 8:
        raise ApiError("Paste a script, or describe the story in a sentence.")
    exe = claude_exe()
    if not exe:
        raise ApiError("Claude Code isn't installed on this PC, so Ask Claude can't run.")
    prompt = "Write the shot list (about 5 shots) for this Short:\n\n" + text[:6000]
    with tempfile.TemporaryDirectory() as cwd:  # empty folder: nothing local for it to read
        try:
            r = subprocess.run([exe, "-p", "--model", "sonnet", "--output-format", "json",
                                "--system-prompt", ASK_SYSTEM, "--tools", "", "--setting-sources", ""],
                               input=prompt, capture_output=True, text=True, encoding="utf-8",
                               timeout=120, cwd=cwd, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except subprocess.TimeoutExpired:
            raise ApiError("Claude took over 2 minutes. Try again.")
    try:
        outer = json.loads(r.stdout)
    except json.JSONDecodeError:
        raise ApiError("Claude didn't answer: " + (r.stderr or r.stdout).strip()[-200:])
    if outer.get("is_error"):
        raise ApiError("Claude said: " + str(outer.get("result", ""))[:200] + " (is Claude Code logged in?)")
    reply = str(outer.get("result", ""))
    m = re.search(r"\{.*\}", reply, re.S)
    try:
        data = json.loads(m.group(0)) if m else {}
    except json.JSONDecodeError:
        data = {}
    shots = [s for s in data.get("shots", []) if isinstance(s, dict) and s.get("search")][:10]
    if not shots:
        raise ApiError("Claude's answer didn't contain a shot list. Try adding more detail.")
    return {"game": str(data.get("game", "")).strip(), "shots": shots}


# ----------------------------------------------------------- quick search ---

QUICK_SOURCES = {
    "brave_images": ("Brave images", brave_images),
    "brave_videos": ("Brave videos", brave_videos),
    "pixabay_images": ("Pixabay images", pixabay_images),
    "pixabay_videos": ("Pixabay videos", pixabay_videos),
    "steam": ("Steam", lambda q: steam_game(q)["results"]),
    "steamgriddb": ("SteamGridDB", lambda q: sgdb_game(q)["results"]),
    "giphy_gifs": ("GIPHY GIFs", lambda q: giphy_search("gifs", q)),
}


def quick_search(q, sources):
    """One search box, any mix of sources, results grouped by source."""
    q = (q or "").strip()
    if not q:
        raise ApiError("Type something to search for.")
    picked = [s for s in (sources or []) if s in QUICK_SOURCES] or ["brave_images", "pixabay_images"]
    groups = {s: {"source": s, "label": QUICK_SOURCES[s][0], "results": [], "error": None} for s in picked}
    with cf.ThreadPoolExecutor(max_workers=6) as pool:
        futs = {pool.submit(QUICK_SOURCES[s][1], q): s for s in picked}
        for f in cf.as_completed(futs):
            try:
                groups[futs[f]]["results"] = f.result()
            except Exception as e:  # noqa: BLE001
                groups[futs[f]]["error"] = str(e)
    return {"q": q, "groups": [groups[s] for s in picked]}


# ------------------------------------------------------------------ save ---

def safe_name(s, fallback="project"):
    s = re.sub(r"[^\w\- ]+", "", s or "").strip().replace(" ", "-")
    return s[:60] or fallback


def ext_for(url, ctype):
    ctype = (ctype or "").split(";")[0].strip().lower()
    by_type = {"image/jpeg": ".jpg", "image/jpg": ".jpg", "image/png": ".png",
               "image/webp": ".webp", "image/gif": ".gif", "image/avif": ".avif",
               "video/mp4": ".mp4", "video/webm": ".webm", "video/quicktime": ".mov"}
    if ctype in by_type:
        return by_type[ctype]
    m = re.search(r"\.(jpe?g|png|webp|gif|avif|mp4|webm|mov)(\?|#|$)", url, re.I)
    if m:
        return "." + m.group(1).lower().replace("jpeg", "jpg")
    return mimetypes.guess_extension(ctype) or ".bin"


def save(item):
    url = item.get("media")
    if not url or not url.startswith("http"):
        raise ApiError("This result can't be downloaded (watch-only).")
    project = safe_name(item.get("project"))
    shot = int(item.get("shot") or 0)
    source = safe_name(item.get("source"), "web")[:20]
    folder = LIBRARY / project
    folder.mkdir(parents=True, exist_ok=True)
    tag = hashlib.sha1(url.encode()).hexdigest()[:4]

    if item.get("stream") or ".m3u8" in url:
        name = f"shot{shot}_{source}_{tag}.mp4"
        size = save_stream(item, folder, name)
        write_credit(folder, shot, name, source, False, item.get("title"), item.get("creator"),
                     item.get("page"), url)
        return {"file": name, "folder": str(folder), "bytes": size}

    req = urllib.request.Request(url, headers={"User-Agent": ua_for(url),
                                               "Referer": item.get("page") or url})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            ctype = r.headers.get("Content-Type", "")
            if "text/html" in ctype:
                raise ApiError("That link is a web page, not a file. Open it and grab the image instead.")
            data = bytearray()
            while chunk := r.read(1 << 16):
                data += chunk
                if len(data) > MAX_DOWNLOAD:
                    raise ApiError("File is over 300 MB - skipped.")
    except urllib.error.HTTPError as e:
        raise ApiError(f"The site refused the download (HTTP {e.code}). Try the Page link "
                       "and save it from your browser.")
    except urllib.error.URLError as e:
        raise ApiError(f"Download failed: {e.reason}")

    name = f"shot{shot}_{source}_{tag}{ext_for(url, ctype)}"
    (folder / name).write_bytes(data)
    write_credit(folder, shot, name, source, item.get("free"), item.get("title"),
                 item.get("creator"), item.get("page"), url)
    return {"file": name, "folder": str(folder), "bytes": len(data)}


# ---------------------------------------------------------------- status ---

def check_status(live):
    env, warning = load_env()
    st = {"warning": warning, "keys": {}}
    tests = {
        "brave": ("BRAVE_API_KEY", lambda: brave_images("test")),
        "pixabay": ("PIXABAY_API_KEY", lambda: pixabay_images("cat")),
        "steamgriddb": ("STEAMGRIDDB_API_KEY", lambda: sgdb_get("search/autocomplete/portal")),
        "giphy": ("GIPHY_API_KEY", lambda: giphy_search("gifs", "test")),
        "firecrawl": ("FIRECRAWL_API_KEY", lambda: http_json(  # free call, uses no credits
            "https://api.firecrawl.dev/v1/team/credit-usage",
            {"Authorization": f"Bearer {key('FIRECRAWL_API_KEY')}"})),
    }
    for name, (env_key, test) in tests.items():
        if not env.get(env_key):
            st["keys"][name] = {"state": "missing"}
        elif not live or test is None:
            st["keys"][name] = {"state": "set"}
        else:
            try:
                test()
                st["keys"][name] = {"state": "ok"}
            except Exception as e:  # noqa: BLE001
                st["keys"][name] = {"state": "error", "msg": str(e)}
    return st


def short_site(netloc):
    """en.wikipedia.org -> wikipedia, wowpedia.fandom.com -> wowpedia."""
    labels = [p for p in netloc.split(":")[0].split(".") if p not in ("www", "m", "en")]
    if len(labels) > 1 and labels[-2] == "fandom":
        return labels[0]
    return labels[-2] if len(labels) > 1 else (labels[0] if labels else "web")


def host(url):
    try:
        return urllib.parse.urlsplit(url).netloc
    except ValueError:
        return ""


# ---------------------------------------------------------------- server ---

class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        pass  # keep the console quiet

    def send_json(self, obj, code=200):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        path = urllib.parse.urlsplit(self.path)
        if path.path in ("/", "/index.html"):
            body = (ROOT / "index.html").read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        elif path.path == "/api/status":
            live = "live=1" in (path.query or "")
            self.send_json(check_status(live))
        elif path.path == "/api/library":
            q = urllib.parse.parse_qs(path.query or "")
            self.send_json({"items": library_items(q.get("project", [""])[0])})
        elif path.path == "/api/projects":
            dirs = sorted((p for p in LIBRARY.iterdir() if p.is_dir()),
                          key=lambda p: p.stat().st_mtime, reverse=True) if LIBRARY.exists() else []
            self.send_json({"projects": [p.name for p in dirs]})
        elif path.path.startswith("/library/"):
            self.send_library_file(urllib.parse.unquote(path.path[len("/library/"):]))
        else:
            self.send_json({"error": "not found"}, 404)

    def send_library_file(self, rel):
        target = (LIBRARY / rel).resolve()
        if LIBRARY.resolve() not in target.parents or not target.is_file():
            return self.send_json({"error": "not found"}, 404)
        data = target.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", mimetypes.guess_type(target.name)[0]
                         or "application/octet-stream")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "max-age=3600")
        self.end_headers()
        self.wfile.write(data)

    def do_POST(self):
        if not self._local_origin():
            return self.send_json({"error": "blocked"}, 403)
        try:
            n = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(n) or b"{}")
        except (ValueError, json.JSONDecodeError):
            return self.send_json({"error": "bad request"}, 400)
        try:
            if self.path == "/api/search":
                self.send_json({"groups": search(body.get("shots", []), body.get("sources", []))})
            elif self.path == "/api/grab":
                self.send_json(grab(body.get("url", "").strip()))
            elif self.path == "/api/save":
                self.send_json(save(body))
            elif self.path == "/api/ask":
                self.send_json(ask_claude(body.get("text", "")))
            elif self.path == "/api/quick":
                self.send_json(quick_search(body.get("q", ""), body.get("sources")))
            elif self.path == "/api/news":
                self.send_json(brave_news(body.get("q", "")))
            elif self.path == "/api/memes":
                self.send_json(memes(body.get("q", ""), body.get("kinds")))
            elif self.path == "/api/game":
                self.send_json(game_art(body.get("game", "")))
            elif self.path == "/api/wayback":
                self.send_json(wayback_list(body.get("site", ""), body.get("year")))
            elif self.path == "/api/wayback/shot":
                self.send_json(wayback_screenshot(body))
            elif self.path == "/api/ping":
                PRESENCE.ping(body.get("client", ""))
                self.send_json({"ok": True})
            elif self.path == "/api/bye":
                PRESENCE.bye(body.get("client", ""))
                self.send_json({"ok": True})
            elif self.path == "/api/quit":
                self.send_json({"ok": True})
                threading.Thread(target=SERVER[0].shutdown, daemon=True).start()
            elif self.path == "/api/open":
                folder = LIBRARY / safe_name(body.get("project"))
                folder.mkdir(parents=True, exist_ok=True)
                open_folder(folder)
                self.send_json({"ok": True, "folder": str(folder)})
            else:
                self.send_json({"error": "not found"}, 404)
        except ApiError as e:
            self.send_json({"error": str(e)}, 400)
        except Exception as e:  # noqa: BLE001
            self.send_json({"error": f"{type(e).__name__}: {e}"}, 500)

    def _local_origin(self):
        """Only this app's own page may call the POST endpoints."""
        origin = self.headers.get("Origin")
        return origin is None or re.match(r"https?://(localhost|127\.0\.0\.1)(:\d+)?$", origin)


def open_folder(folder):
    if sys.platform.startswith("win"):
        os.startfile(folder)  # noqa: S606
    elif sys.platform == "darwin":
        os.system(f'open "{folder}"')
    else:
        os.system(f'xdg-open "{folder}"')


def library_items(project):
    """Everything saved so far for a project, newest first, from credits.csv."""
    credits = LIBRARY / safe_name(project) / "credits.csv"
    if not credits.exists():
        return []
    with credits.open(encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    folder = safe_name(project)
    return [{**r, "url": f"/library/{urllib.parse.quote(folder)}/{urllib.parse.quote(r['file'])}"}
            for r in reversed(rows) if (LIBRARY / folder / r.get("file", "")).exists()]


class Presence:
    """Stops the server a few seconds after the last app window closes."""
    GRACE = 6          # seconds after a window closes (covers page reloads)
    STALE = 240        # a window that stopped pinging this long ago is gone

    def __init__(self):
        self.clients, self.lock, self.seen_any = {}, threading.Lock(), False

    def ping(self, cid):
        with self.lock:
            self.clients[cid or "anon"] = time.time()
            self.seen_any = True

    def bye(self, cid):
        with self.lock:
            self.clients.pop(cid or "anon", None)

    def watch(self, server):
        empty_since = None
        while True:
            time.sleep(2)
            now = time.time()
            with self.lock:
                for cid, t in list(self.clients.items()):
                    if now - t > self.STALE:
                        del self.clients[cid]
                alive = bool(self.clients) or not self.seen_any
            if alive:
                empty_since = None
            elif empty_since is None:
                empty_since = now
            elif now - empty_since > self.GRACE:
                server.shutdown()
                return


PRESENCE = Presence()
SERVER = [None]


def find_app_browser():
    """Edge or Chrome, so the app opens in its own window without tabs."""
    if not sys.platform.startswith("win"):
        return None
    roots = [os.environ.get(k, "") for k in ("PROGRAMFILES(X86)", "PROGRAMFILES", "LOCALAPPDATA")]
    names = [r"Microsoft\Edge\Application\msedge.exe", r"Google\Chrome\Application\chrome.exe"]
    for name in names:
        for root in roots:
            exe = Path(root) / name
            if root and exe.exists():
                return exe
    return None


def open_app_window(url):
    exe = find_app_browser()
    if exe and "--tab" not in sys.argv:
        import subprocess
        subprocess.Popen([str(exe), f"--app={url}", "--window-size=1440,920",
                          "--new-window"], close_fds=True)
    else:
        webbrowser.open(url)


def already_running(url):
    try:
        with urllib.request.urlopen(url + "/api/status", timeout=2) as r:
            return r.status == 200
    except (urllib.error.URLError, TimeoutError, ConnectionError):
        return False


def say(msg):
    if sys.stdout:  # pythonw has no console
        print(msg)


def main():
    if sys.version_info < (3, 10):
        sys.exit("Footage Finder needs Python 3.10 or newer.")
    LIBRARY.mkdir(exist_ok=True)
    url = f"http://localhost:{PORT}"
    show = "--no-browser" not in sys.argv
    if already_running(url):
        say(f"Footage Finder is already running at {url}")
        if show:
            open_app_window(url)
        return
    server = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    SERVER[0] = server
    say(f"Footage Finder running at {url}")
    if show:
        threading.Timer(0.4, lambda: open_app_window(url)).start()
    if "--stay" not in sys.argv and show:
        threading.Thread(target=PRESENCE.watch, args=(server,), daemon=True).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    try:
        main()
    except Exception:  # noqa: BLE001 - pythonw hides errors, so keep a log
        import traceback
        (ROOT / "footage-finder-error.log").write_text(traceback.format_exc(), encoding="utf-8")
        raise
