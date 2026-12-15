"""Run a tutorial take: Claude drives Unreal's UI with the real mouse and keyboard while ffmpeg records.

    python tutor/driver.py <plan.json> --dry    # find every target, move nothing, record nothing
    python tutor/driver.py <plan.json> --go     # record the take (hands off; mouse into a corner = stop)

A plan is JSON:
    {"name": "proof", "lead": 1.0, "tail": 1.5,
     "setup": [ ...steps run before recording... ],
     "steps": [
        {"beat": 1, "do": "hold", "secs": 1.0},
        {"beat": 2, "do": "click", "target": {"label": "Start simulation"}, "hover": 0.8},
        {"beat": 2, "do": "click", "target": {"actor": "SM_Cube"}, "button": "right"},
        {"beat": 3, "do": "key", "keys": "alt+s"},
        {"beat": 3, "do": "type", "text": "Cube"},
        {"beat": 4, "do": "drag", "target": {"label": "Foo"}, "to": {"xy": [900, 500]}},
        {"beat": 4, "do": "move", "target": {"label": "Details"}, "hover": 1.0},
        {"beat": 5, "do": "ue", "toolset": "EditorToolset.EditorAppToolset", "tool": "StopPIE", "args": {}}
     ]}

Targets: {"label": text, "role": optional, "nth": optional, "exact": optional, "popup": only menus and pickers,
"window": title part} (Slate widget, found through the SlateInspector snapshot), {"actor": label or refPath} (projected into the level viewport), or {"xy": [x, y]}.

Writes <out>/take.mp4 and <out>/events.json. Every event has t = seconds into take.mp4, so the editor can
zoom and highlight on each click without anyone watching the video.
"""
import argparse
import json
import math
import os
import re
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ue_mcp  # noqa: E402
from recorder import Recorder  # noqa: E402

LINE = re.compile(r'^(?P<ind>\s*)(?P<role>\S+)(?: "(?P<label>(?:[^"\\]|\\.)*)")?(?P<flags>.*?)'
                  r'\[pos=(?P<x>-?\d+),(?P<y>-?\d+) size=(?P<w>\d+),(?P<h>\d+)\](?: \[ref=(?P<ref>\w+)\])?')
ROLE_RANK = {"button": 0, "menu": 1, "menuitem": 1, "tab": 2, "combobox": 3, "checkbox": 4, "textbox": 5,
             "text": 6}


class NotFound(Exception):
    pass


class UnrealUI:
    def __init__(self, mcp):
        self.m = mcp

    def snapshot(self, ref=""):
        raw = self.m.call(ue_mcp.SLATE, "Snapshot", ref=ref, maxDepth=60)
        text = json.loads(raw)["returnValue"] if isinstance(raw, str) else str(raw)
        out, win = [], ""
        for line in text.splitlines():
            mt = LINE.match(line)
            if not mt:
                continue
            d = mt.groupdict()
            depth = len(d["ind"]) // 2
            label = (d["label"] or "").replace('\\"', '"')
            if depth == 0:
                win = label
            out.append({"depth": depth, "role": d["role"], "label": label, "flags": d["flags"].strip(),
                        "x": int(d["x"]), "y": int(d["y"]), "w": int(d["w"]), "h": int(d["h"]),
                        "ref": d["ref"], "window": win})
        # a widget's "inner" text: its own label plus its children's (combobox -> text "Lit")
        for i, w in enumerate(out):
            inner = [w["label"]] if w["label"] else []
            for c in out[i + 1:]:
                if c["depth"] <= w["depth"]:
                    break
                if c["label"]:
                    inner.append(c["label"])
            w["inner"] = inner
        return out

    def find(self, label, role=None, nth=0, exact=False, menu=False, pick=None, window=None, popup=False):
        """menu=True: only popups (menus, dropdowns), never the main editor window.

        popup=True: only untitled windows, which is what a menu, a dropdown list or an asset picker is. Stricter
        than menu: an asset editor (a Blueprint, a material) is its own titled window and menu=True lets it in.
        window="Color Picker": only widgets of the window whose title contains that.

        pick="right" / "left": of several widgets with that label, the right-most / left-most one (a promoted
        parameter node is titled like the pin it came from; the pin is the one on the right).
        """
        want = label.lower()
        hits = []
        for w in self.snapshot():
            if w["w"] <= 0 or w["h"] <= 0 or "[disabled]" in w["flags"]:
                continue
            if role and w["role"] != role:
                continue
            if menu and "Unreal Editor" in w["window"]:
                continue
            if popup and w["window"]:
                continue
            if window and window not in w["window"]:
                continue
            labs = [s.lower() for s in (w["inner"][:3] if role else [w["label"]])]
            if want in labs:
                hits.append((0, ROLE_RANK.get(w["role"], 9), w))
            elif not exact and any(want in s for s in labs):
                hits.append((1, ROLE_RANK.get(w["role"], 9), w))
        if not hits:
            raise NotFound(f'no visible widget labelled "{label}"' + (f" ({role})" if role else ""))
        hits.sort(key=lambda h: (h[0], h[1]))
        best = [h[2] for h in hits if (h[0], h[1]) == (hits[0][0], hits[0][1])]
        best.sort(key=lambda w: (w["y"], w["x"]))
        if pick == "right":
            return max(best, key=lambda w: w["x"])
        if pick == "left":
            return min(best, key=lambda w: w["x"])
        if nth >= len(best):
            raise NotFound(f'only {len(best)} widgets labelled "{label}", wanted #{nth}')
        return best[nth]

    def viewport_rect(self):
        """The level viewport: the biggest splitter left of the Outliner, under the toolbar."""
        cands = [w for w in self.snapshot() if w["role"] == "splitter" and w["w"] > 400 and w["h"] > 300]
        tabs = [w for w in self.snapshot() if w["role"] == "tab" and w["label"] in ("Outliner", "Details")]
        right = min((t["x"] for t in tabs), default=10 ** 6)
        cands = [c for c in cands if c["x"] + c["w"] <= right + 8] or cands
        v = min(cands, key=lambda c: c["w"] * c["h"])
        return {"x": v["x"], "y": v["y"], "w": v["w"], "h": v["h"]}

    def actor_ref(self, actor):
        if actor.startswith("/"):
            return {"refPath": actor}
        res = json.loads(self.m.call(ue_mcp.LEVEL, "FindActors", filter={"name": actor}))
        found = res.get("returnValue") or []
        # name filter is "label contains": prefer an exact label match
        found = [a for a in found if a.get("label", "").lower() == actor.lower()] or found
        if not found:
            raise NotFound(f'no actor named "{actor}"')
        return {"refPath": found[0]["actorPath"]}

    def _project(self, p):
        r = json.loads(self.m.call(ue_mcp.EDITOR, "WorldPosToScreenCoords", position=p)).get("returnValue")
        return r if r and 0 <= r.get("x", -1) <= 1 and 0 <= r.get("y", -1) <= 1 else None

    def actor_point(self, actor):
        """A screen point where the actor itself is visible.

        The middle of its bounds can be covered by something else (proof take: the disc on top of SM_Cube13
        got selected), so sample a 5x5 grid inside its on-screen box and keep the point closest to the middle
        whose viewport trace lands inside the actor's own bounds.
        """
        ref = self.actor_ref(actor)
        b = json.loads(self.m.call(ue_mcp.ACTOR, "GetActorBounds", actor=ref)).get("returnValue", {})
        lo, hi = b["min"], b["max"]
        corners = [self._project({"x": x, "y": y, "z": z}) for x in (lo["x"], hi["x"])
                   for y in (lo["y"], hi["y"]) for z in (lo["z"], hi["z"])]
        corners = [c for c in corners if c]
        if not corners:
            raise NotFound(f'actor "{actor}" is not in view')
        u0, u1 = min(c["x"] for c in corners), max(c["x"] for c in corners)
        v0, v1 = min(c["y"] for c in corners), max(c["y"] for c in corners)
        mid, tol, best = ((u0 + u1) / 2, (v0 + v1) / 2), 1.0, None
        for i in range(1, 6):
            for j in range(1, 6):
                u, v = u0 + (u1 - u0) * i / 6, v0 + (v1 - v0) * j / 6
                hit = json.loads(self.m.call(ue_mcp.EDITOR, "ScreenCoordsToWorld", coords={"x": u, "y": v},
                                             traceDistance=1e6)).get("returnValue")
                if hit and all(lo[k] - tol <= hit[k] <= hi[k] + tol for k in "xyz"):
                    d = (u - mid[0]) ** 2 + (v - mid[1]) ** 2
                    if best is None or d < best[0]:
                        best = (d, u, v)
        if best is None:
            raise NotFound(f'actor "{actor}" is hidden behind other objects from this camera')
        vp = self.viewport_rect()
        x, y = vp["x"] + best[1] * vp["w"], vp["y"] + best[2] * vp["h"]
        return {"x": int(x) - 20, "y": int(y) - 20, "w": 40, "h": 40, "label": actor, "role": "actor"}

    def console(self, cmd):
        """Run an editor console command (no mouse). UE 5.9: ConsoleToolset; else type into the status bar box."""
        try:
            return self.m.call(ue_mcp.CONSOLE, "RunConsoleCommand", command=cmd)
        except RuntimeError:
            pass
        boxes = [w for w in self.snapshot() if w["role"] == "textbox" and w["w"] > 0]
        # labelled "console" if Unreal names it; otherwise the unlabelled one in the bottom status bar
        box = [w for w in boxes if "console" in w["label"].lower()] or \
              [w for w in boxes if not w["label"] and w["y"] > 1000]
        if not box:
            raise NotFound("no console command box in the status bar")
        return self.m.call(ue_mcp.SLATE, "Type", ref=box[0]["ref"], text=cmd, submit=True)

    VALUE_ROLES = ("slider", "checkbox", "textbox", "combobox", "spinbutton")

    def row_value(self, name, nth=0):
        """The value widget of a Details-panel property row: the first editable widget right of the label `name`.

        A category header can carry the same text as a property ("Volumetric Fog"); headers have no value widget,
        so they are skipped. Also returns the whole row's rect ("row") for the edit's punch-in.
        """
        snap = [w for w in self.snapshot() if w["w"] > 0 and w["h"] > 0]
        labels = sorted((w for w in snap if w["label"].lower() == name.lower() and w["role"] in ("generic", "text")),
                        key=lambda w: (w["y"], w["x"]))
        hits = []
        for lab in labels:
            cy = lab["y"] + lab["h"] / 2
            vals = [w for w in snap if w["role"] in self.VALUE_ROLES and "[disabled]" not in w["flags"]
                    and abs(w["y"] + w["h"] / 2 - cy) <= 8 and w["x"] > lab["x"] + 10]
            # (not "right of the label's end": a long label such as "Volumetric Scattering Intensity" is wider
            # than the name column and overlaps the value box)
            if vals:
                v = min(vals, key=lambda w: w["x"])
                rows = [w for w in snap if w["role"] == "generic" and w["label"].lower().startswith(name.lower() + "\\r")
                        and abs(w["y"] + w["h"] / 2 - cy) <= 8]
                row = rows[0] if rows else lab
                hits.append({**{k: v[k] for k in ("x", "y", "w", "h", "role", "ref")}, "label": name,
                             "row": {k: row[k] for k in ("x", "y", "w", "h")}})
        if nth >= len(hits):
            raise NotFound(f'no property row "{name}" with a value in view')
        return hits[nth]

    def resolve(self, target):
        if "xy" in target:
            x, y = target["xy"]
            return {"x": x - 10, "y": y - 10, "w": 20, "h": 20, "label": target.get("name", ""), "role": "point"}
        if "actor" in target:
            return self.actor_point(target["actor"])
        if "world" in target:  # a point in the level, projected into the viewport (a crate's face, say)
            x, y, z = target["world"]
            r = self._project({"x": x, "y": y, "z": z})
            if r is None:
                raise NotFound(f"world point {target['world']} is not in view")
            vp = self.viewport_rect()
            px, py = vp["x"] + r["x"] * vp["w"], vp["y"] + r["y"] * vp["h"]
            return {"x": int(px) - 20, "y": int(py) - 20, "w": 40, "h": 40, "label": target.get("name", "point"),
                    "role": "world"}
        if "row" in target:
            return self.row_value(target["row"], target.get("nth", 0))
        w = self.find(target["label"], target.get("role"), target.get("nth", 0), target.get("exact", False),
                      target.get("menu", False), target.get("pick"), target.get("window"), target.get("popup", False))
        return {k: w[k] for k in ("x", "y", "w", "h", "label", "role", "ref")}


def bring_to_front(title_part="Unreal Editor", screen=(0, 0, 1920, 1080)):
    """Restore, move to the primary monitor, maximize and focus the app window.

    Slate only describes windows that are on screen: a minimized editor gives an empty snapshot.
    """
    import ctypes
    from ctypes import wintypes
    user32 = ctypes.windll.user32
    found = []

    @ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)
    def each(h, _):
        if user32.IsWindowVisible(h):
            n = user32.GetWindowTextLengthW(h)
            buf = ctypes.create_unicode_buffer(n + 1)
            user32.GetWindowTextW(h, buf, n + 1)
            if title_part in buf.value:
                found.append(h)
        return True

    user32.EnumWindows(each, 0)
    if not found:
        raise RuntimeError(f'no open window with "{title_part}" in its title')
    h = found[0]
    rect = wintypes.RECT()
    user32.GetWindowRect(h, ctypes.byref(rect))
    on_primary = screen[0] - 16 <= rect.left < screen[2] - 100 and screen[1] - 16 <= rect.top < screen[3] - 100
    if user32.IsIconic(h) or not on_primary:
        user32.ShowWindow(h, 9)  # SW_RESTORE
        user32.SetWindowPos(h, 0, screen[0] + 40, screen[1] + 40, 1280, 720, 0x0004)  # SWP_NOZORDER
    user32.ShowWindow(h, 3)  # SW_MAXIMIZE
    user32.keybd_event(0x12, 0, 0, 0)  # a tap of Alt lets a background process take focus
    user32.SetForegroundWindow(h)
    user32.keybd_event(0x12, 0, 2, 0)
    time.sleep(1.0)
    user32.GetWindowRect(h, ctypes.byref(rect))
    return rect.left, rect.top, rect.right - rect.left, rect.bottom - rect.top


class NotInFront(Exception):
    pass


def app_in_front(title_part="Unreal Editor"):
    """True when the foreground window belongs to the app (its main window, or one of its menus and popups).

    Real clicks and keys go to whatever is in front. On 2026-11-10 a take started with another app over Unreal and
    the first click landed there, so every real input is checked against this first.
    """
    import ctypes
    from ctypes import wintypes
    user32 = ctypes.windll.user32
    pids = set()

    @ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)
    def each(h, _):
        if user32.IsWindowVisible(h):
            n = user32.GetWindowTextLengthW(h)
            buf = ctypes.create_unicode_buffer(n + 1)
            user32.GetWindowTextW(h, buf, n + 1)
            if title_part in buf.value:
                pid = wintypes.DWORD()
                user32.GetWindowThreadProcessId(h, ctypes.byref(pid))
                pids.add(pid.value)
        return True

    user32.EnumWindows(each, 0)
    front = wintypes.DWORD()
    user32.GetWindowThreadProcessId(user32.GetForegroundWindow(), ctypes.byref(front))
    return front.value in pids


class Take:
    def __init__(self, plan, out_dir, live):
        self.plan, self.out, self.live = plan, out_dir, live
        self.m = ue_mcp.UnrealMCP()
        self.m.connect()
        self.ui = UnrealUI(self.m)
        self.window = bring_to_front()
        if not self.ui.snapshot():
            raise RuntimeError("Unreal is open but its window reports no widgets (still minimized?)")
        self.rec, self.events, self.t_dry = None, [], time.perf_counter()
        if live:
            import pyautogui
            pyautogui.FAILSAFE = True  # mouse into a screen corner aborts the take
            pyautogui.PAUSE = 0.02
            self.pg = pyautogui
            if not app_in_front():
                raise NotInFront("Unreal would not come to the front; nothing was clicked or recorded")

    def guard(self):
        """Before any real mouse or key input: Unreal must be the app in front, or the take stops."""
        if self.live and not app_in_front():
            raise NotInFront("another app came in front of Unreal; stopped before sending input to it")

    def now(self):
        return round(self.rec.now() if self.rec else time.perf_counter() - self.t_dry, 3)

    def log(self, step, **kv):
        e = {"t": self.now(), "beat": step.get("beat"), "do": step["do"], **kv}
        self.events.append(e)
        return e

    def glide(self, cx, cy):
        x0, y0 = self.pg.position()
        dist = math.hypot(cx - x0, cy - y0)
        dur = min(0.9, max(0.3, dist / 1800))
        self.pg.moveTo(cx, cy, duration=dur, tween=self.pg.easeInOutQuad)

    def point(self, step, key="target"):
        """The widget and the screen point to aim at: its middle, or just outside one edge.

        "edge": "right" / "left" aims `pad` px beyond that side of the widget, for a material pin, whose dot
        sits beside its label (outputs on the right, inputs on the left).
        """
        t = step[key]
        r = self.ui.resolve(t)
        cx, cy = r["x"] + r["w"] // 2, r["y"] + r["h"] // 2
        if t.get("edge") == "right":
            cx = r["x"] + r["w"] + t.get("pad", 8)
        elif t.get("edge") == "left":
            cx = r["x"] - t.get("pad", 8)
        if "at" in t:  # a fraction of the widget's box (0-1): a graph node's pin, whatever size the node is
            cx, cy = r["x"] + round(t["at"][0] * r["w"]), r["y"] + round(t["at"][1] * r["h"])
        if "offset" in t:  # px from the aim point: empty graph beside a pin, a pin with no label
            cx, cy = cx + t["offset"][0], cy + t["offset"][1]
        return r, cx, cy

    def run_step(self, step):
        do = step["do"]
        if do == "hold":
            if self.live:
                time.sleep(step.get("secs", 1.0))
            return self.log(step, secs=step.get("secs", 1.0))
        if do == "ue":
            res = self.m.call(step["toolset"], step["tool"], **step.get("args", {}))
            return self.log(step, tool=step["tool"], result=str(res)[:200])
        if do == "console":
            if self.live:
                self.ui.console(step["cmd"])
            return self.log(step, cmd=step["cmd"])
        if do in ("move", "click", "drag"):
            r, cx, cy = self.point(step)
            r = {**r, "ax": cx, "ay": cy}  # the point aimed at, which "edge" and "offset" move off the middle
            if not self.live:
                return self.log(step, target=r)
            self.guard()
            t_move = self.now()
            self.glide(cx, cy)
            hover = step.get("hover", 0.8 if do == "click" else 0.6)
            time.sleep(hover)  # hold still so the edit can zoom and highlight before the click
            if do == "move":
                return self.log(step, target=r, t_move=t_move)
            self.guard()
            if do == "click":
                t_click = self.now()
                self.pg.click(button=step.get("button", "left"), clicks=2 if step.get("double") else 1)
                time.sleep(step.get("after", 0.5))
                return self.log(step, target=r, t_move=t_move, t_click=t_click)
            r2, x2, y2 = self.point(step, "to")
            r2 = {**r2, "ax": x2, "ay": y2}
            t_down = self.now()
            self.pg.mouseDown()
            self.pg.moveTo(x2, y2, duration=step.get("secs", 0.8), tween=self.pg.easeInOutQuad)
            self.pg.mouseUp()
            time.sleep(step.get("after", 0.5))
            return self.log(step, target=r, to=r2, t_move=t_move, t_down=t_down)
        if do == "key":
            if self.live:
                keys = step["keys"].lower().split("+")
                self.guard()
                self.pg.hotkey(*keys) if len(keys) > 1 else self.pg.press(keys[0])
                time.sleep(step.get("after", 0.6))
            return self.log(step, keys=step["keys"])
        if do == "type":
            if self.live:
                text = step["text"]
                for i in range(0, len(text), 6):  # check between short bursts, not once for a long string
                    self.guard()
                    self.pg.write(text[i:i + 6], interval=step.get("interval", 0.06))
                time.sleep(step.get("after", 0.4))
            return self.log(step, text=step["text"])
        raise ValueError(f"unknown step: {do}")

    def run(self):
        aborted, error = False, None
        for s in self.plan.get("setup", []):
            self.run_step(s)
        self.events.clear()
        if self.live:
            self.rec = Recorder(os.path.join(self.out, "take.mp4"))
            self.rec.start()
            time.sleep(self.plan.get("lead", 1.0))
        try:
            for i, s in enumerate(self.plan["steps"]):
                try:
                    e = self.run_step(s)
                    print(f"  {i + 1:>2}. {s['do']:<5} ok   t={e['t']:>6.2f}  {describe(e)}")
                except NotFound as nf:
                    if self.live:
                        raise
                    print(f"  {i + 1:>2}. {s['do']:<5} --   {nf} (fine if an earlier click opens it)")
            if self.live:
                time.sleep(self.plan.get("tail", 1.5))
        except Exception as ex:  # includes pyautogui.FailSafeException
            aborted, error = True, f"{type(ex).__name__}: {ex}"
        finally:
            if self.rec:
                self.rec.stop()
        meta = {"plan": self.plan.get("name"), "live": self.live, "aborted": aborted, "error": error,
                "screen": {"w": 1920, "h": 1080}, "events": self.events}
        with open(os.path.join(self.out, "events.json" if self.live else "dry.json"), "w", encoding="utf-8") as f:
            json.dump(meta, f, indent=1)
        return meta


def describe(e):
    t = e.get("target")
    if t:
        return f'"{t.get("label")}" ({t.get("role")}) at {t["x"] + t["w"] // 2},{t["y"] + t["h"] // 2}'
    return e.get("keys") or e.get("text") or e.get("tool") or (f'{e.get("secs")} s' if "secs" in e else "")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("plan")
    ap.add_argument("--go", action="store_true", help="record for real (moves the mouse)")
    ap.add_argument("--dry", action="store_true", help="resolve targets only (default)")
    ap.add_argument("--out", help="output folder (default: next to the plan, <plan name>-take)")
    a = ap.parse_args()
    plan = json.load(open(a.plan, encoding="utf-8"))
    out = a.out or os.path.join(os.path.dirname(os.path.abspath(a.plan)), plan.get("name", "take") + "-take")
    os.makedirs(out, exist_ok=True)
    print(("RECORDING" if a.go else "DRY RUN") + f" {plan.get('name')} -> {out}")
    meta = Take(plan, out, live=a.go).run()
    print("ABORTED: " + meta["error"] if meta["aborted"] else "done")


if __name__ == "__main__":
    main()
