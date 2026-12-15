"""Small helpers to preview a scene through Unreal's MCP (editor captures, sun/fog state). UE 5.9 API."""
import base64
import json
from io import BytesIO

import ue_mcp


def capture(m, crop=None):
    """Screenshot of the whole editor as the user sees it (5.9 CaptureEditorImage).

    crop: optional (x, y, w, h) in editor pixels, e.g. UnrealUI.viewport_rect() values.
    """
    from PIL import Image
    res = m.call(ue_mcp.EDITOR, "CaptureEditorImage")
    img = next(c for c in (res if isinstance(res, list) else [res]) if isinstance(c, dict) and c.get("type") == "image")
    im = Image.open(BytesIO(base64.b64decode(img["data"]))).convert("RGB")
    if crop:
        x, y, w, h = crop
        im = im.crop((x, y, x + w, y + h))
    return im


def props(m, ref, names):
    return json.loads(json.loads(m.call(ue_mcp.OBJECT, "GetProperties", instance=ref, properties=names))["returnValue"])


def setprops(m, ref, values):
    if not isinstance(values, str):
        values = json.dumps(values)
    return m.call(ue_mcp.OBJECT, "SetProperties", instance=ref, values=values)


def sheet(images, path, w=520):
    from PIL import Image
    h = int(images[0].height * w / images[0].width)
    s = Image.new("RGB", (len(images) * (w + 8), h), "white")
    for i, im in enumerate(images):
        s.paste(im.resize((w, h)), (i * (w + 8), 0))
    s.save(path)
    return s.size
