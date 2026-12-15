"""Source check for image-search results, before any of them can reach a reel.

Every Brave image result is sorted by where it comes from (its page and the image host) and what its title
says, into one of:

- "official": the game's store pages (Steam, Epic, GOG, consoles), press kits, or a site named after the
  game/studio. Usable as the game's own footage.
- "artist": portfolio sites (ArtStation, Behance, Cara) whose title names the game/subject. Usable for a
  line about that artist's work or the game's art.
- "example": documentation and teaching sites (Epic, Autodesk, Adobe, Blender, SideFX, Unity, Polycount,
  80.lv, GDC...). Usable only as a labelled "EXAMPLE: <TERM>" card, never as the reel's game.
- "reject": AI image/3D generators and their demo images, stock and reposting sites, wallpaper and
  merch sites, fan art. Never usable. (The Hades "dwarven hammer" was an AI-remesher demo image.)
- "unknown": anything else. Dropped from game reels; allowed for tool reels.

Pure string checks: no network calls, no tokens.
"""
import re
import urllib.parse

import rejects

REJECT_HOSTS = (
    # AI image / 3D generators and their example galleries
    "3daistudio", "meshy.ai", "tripo3d", "lumalabs", "csm.ai", "kaedim", "midjourney", "leonardo.ai",
    "openart.ai", "lexica.art", "civitai", "nightcafe", "playgroundai", "playground.com", "krea.ai",
    "artbreeder", "dreamstudio", "stability.ai", "runwayml", "pixai", "tensor.art", "getimg.ai", "starryai",
    "deepai", "craiyon", "ideogram", "imagine.art", "seaart", "scenario.com", "layer.ai", "hyper3d",
    "sloyd.ai", "alpha3d", "masterpiecex", "pika.art", "klingai", "hailuoai", "genmo", "dzine.ai", "fotor",
    "labs.openai", "sora.com", "bing.com/images/create", "aitubo", "neural.love", "dreamina",
    # stock, reposts, wallpapers, merch, fan art
    "shutterstock", "stock.adobe", "istockphoto", "gettyimages", "dreamstime", "freepik", "vecteezy", "123rf",
    "alamy", "depositphotos", "pngtree", "pngwing", "pngegg", "cleanpng", "kindpng", "pngitem", "pngkey",
    "favpng", "stickpng", "pinterest", "pinimg", "wallpapercave", "wallpaperaccess", "wallpaperflare",
    "wallhaven", "alphacoders", "hdqwalls", "wallpapers.com", "redbubble", "teepublic", "etsy", "amazon.",
    "ebay.", "aliexpress", "tenor.com", "giphy", "deviantart", "zerochan", "danbooru", "tumblr",
    # fan-made 3D models / 3D-print files (the live "Hades Nyx 3D model" search was all of these)
    "specialstl", "assetsfree", "thingiverse", "printables", "cults3d", "myminifactory", "cgtrader",
    "turbosquid", "sketchfab", "free3d", "3dexport", "models-resource", "stlfinder", "yeggi",
)
OFFICIAL_HOSTS = (
    "steampowered.com", "steamstatic.com", "store.epicgames.com", "gog.com", "playstation.com", "xbox.com",
    "nintendo.com", "presskit", "dopresskit", "press-kit", "presskit.html",
)
ARTIST_HOSTS = ("artstation.com", "behance.net", "cara.app")
EXAMPLE_HOSTS = (
    "dev.epicgames.com", "docs.unrealengine.com", "unrealengine.com", "docs.blender.org", "blender.org",
    "help.autodesk.com", "autodesk.com", "area.autodesk", "adobe.com", "substance3d", "sidefx.com",
    "docs.unity3d.com", "unity.com", "polycount.com", "80.lv", "gamedeveloper.com", "gdcvault.com",
    "wikipedia.org", "pixologic.com", "maxon.net", "marmoset.co", "quixel.com", "fab.com", "learn.foundry",
)
REJECT_WORDS = re.compile(
    r"\b(ai[- ]?(generated|art|remesh\w*|image|3d|model)|generated (with|by) ai|midjourney|stable diffusion|"
    r"dall[- ]?e|text[- ]to[- ](3d|image)|image[- ]to[- ]3d|fan ?art|mock-?up|stock (photo|image|vector)|"
    r"wallpaper|clipart|png transparent|free download|for sale|t-shirt|poster|3d print\w*|stl)\b", re.I)
GENERIC = {"the", "game", "games", "of", "and", "for", "studio", "studios", "inc", "ltd", "llc", "entertainment",
           "interactive", "art", "3d", "2d", "how", "made"}

SAFE_TIERS_GAME = ("official", "artist")


def _host(url):
    try:
        return urllib.parse.urlsplit(url or "").netloc.lower()
    except ValueError:
        return ""


def _words(text):
    return [w for w in re.findall(r"[a-z0-9]+", (text or "").lower()) if len(w) >= 4 and w not in GENERIC]


def classify(item, subject="", owners=()):
    """-> (tier, why). `subject` is the game (or tool); `owners` extra names, e.g. the studio."""
    page, media = (item.get("page") or "").lower(), (item.get("media") or "").lower()
    hosts = " ".join([_host(page), _host(media), (item.get("site") or "").lower(), page, media])
    title = item.get("title") or ""
    for h in REJECT_HOSTS:
        if h in hosts:
            return "reject", f"{h}: AI-tool, stock or repost site"
    if REJECT_WORDS.search(title):
        return "reject", f"title says '{REJECT_WORDS.search(title).group(0)}'"
    names = set(_words(subject)) | {w for o in owners for w in _words(o)}
    named = any(n in title.lower() or n in page for n in names)
    for h in OFFICIAL_HOSTS:
        if h in hosts:
            return "official", f"{h}: store page or press kit"
    if names and any(n in _host(page) for n in names):
        return "official", f"{_host(page)}: the game's or studio's own site"
    for h in ARTIST_HOSTS:
        if h in hosts:
            return ("artist", f"{h} portfolio naming the subject") if named else \
                   ("unknown", f"{h} portfolio, doesn't name the subject")
    for h in EXAMPLE_HOSTS:
        if h in hosts:
            return "example", f"{h}: documentation or teaching site"
    return "unknown", f"{_host(page) or 'no page'}: not a known official or teaching source"


def keep(items, subject="", owners=(), game=True):
    """Usable results, official first, each tagged item["trust"] / item["trust_why"].
    A game reel keeps official + artist + example (examples get an [EXAMPLE] title prefix so the editor
    labels the card "EXAMPLE: <TERM>"); a tool reel also keeps unknown. Rejects are always dropped."""
    order = {"official": 0, "artist": 1, "example": 2, "unknown": 3}
    out = []
    for it in items or []:
        tier, why = classify(it, subject, owners)
        if tier == "reject" or (game and tier == "unknown"):
            rejects.add("image source", it.get("title") or it.get("media") or "?", f"{tier}: {why}",
                        page=it.get("page"), subject=subject)
            continue
        it = dict(it, trust=tier, trust_why=why)
        if game and tier == "example" and not it.get("title", "").startswith("[EXAMPLE"):
            it["title"] = "[EXAMPLE, not from the game] " + (it.get("title") or "")
        out.append(it)
    return sorted(out, key=lambda x: order[x["trust"]])
