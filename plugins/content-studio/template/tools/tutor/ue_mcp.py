"""Talk to Unreal Editor's built-in MCP server (UE 5.9 ModelContextProtocol plugin).

The YourProject sandbox starts it on http://127.0.0.1:8000/mcp (bAutoStartServer). With
bEnableToolSearch on, the 5.9 server lists list_toolsets, describe_toolsets, describe_tools and call_tool;
everything else is reached through call_tool. Calls fail with "slow task" while shaders compile.
"""
import json
import os
import socket
import urllib.parse

# Port 8010 since 2026-12-01: the Godot MCP server (godot_ai) now sits on 8000. The sandbox's
# Config/DefaultEditorPerProjectUserSettings.ini has ServerPortNumber=8010 to match. UE_MCP_URL overrides.
URL = os.environ.get("UE_MCP_URL") or "http://127.0.0.1:8010/mcp"


class UnrealMCP:
    def __init__(self, url=URL, timeout=60):
        self.url, self.timeout, self.session, self._id = url, timeout, None, 0

    def _post(self, payload, notify=False):
        """POST one JSON-RPC message over a raw socket.

        Unreal answers tools/call with an SSE stream that has no Content-Length and isn't chunked, and
        keeps the connection open; Python's http.client reads that as an empty body. So: read the
        stream ourselves and return the first JSON-RPC message that carries our id.
        """
        u = urllib.parse.urlsplit(self.url)
        body = json.dumps(payload).encode()
        head = [f"POST {u.path or '/'} HTTP/1.1", f"Host: {u.hostname}:{u.port}",
                "Content-Type: application/json", "Accept: application/json, text/event-stream",
                # keep-alive is required: with "close" Unreal drops the stream before the result
                f"Content-Length: {len(body)}", "Connection: keep-alive"]
        if self.session:
            head.append(f"Mcp-Session-Id: {self.session}")
        want = payload.get("id")
        with socket.create_connection((u.hostname, u.port), timeout=self.timeout) as s:
            s.sendall(("\r\n".join(head) + "\r\n\r\n").encode() + body)
            buf = b""
            while b"\r\n\r\n" not in buf:
                chunk = s.recv(65536)
                if not chunk:
                    break
                buf += chunk
            raw_head, _, rest = buf.partition(b"\r\n\r\n")
            headers = {}
            for line in raw_head.decode("latin-1").split("\r\n")[1:]:
                k, _, v = line.partition(":")
                headers[k.strip().lower()] = v.strip()
            self.session = headers.get("mcp-session-id") or self.session
            if notify:
                return None
            length = int(headers.get("content-length", -1))
            chunked = "chunked" in headers.get("transfer-encoding", "").lower()
            while True:
                text = self._dechunk(rest) if chunked else rest
                if length >= 0 and len(rest) >= length:
                    return json.loads(rest[:length]) if length else None
                for msg in self._sse_messages(text.decode("utf-8", "replace")):
                    if want is None or msg.get("id") == want:
                        return msg
                if "json" in headers.get("content-type", "") and length < 0:
                    try:
                        return json.loads(text)
                    except ValueError:
                        pass
                chunk = s.recv(1 << 20)
                if not chunk:
                    break
                rest += chunk
        text = (self._dechunk(rest) if chunked else rest).decode("utf-8", "replace")
        msgs = list(self._sse_messages(text))
        return msgs[-1] if msgs else None

    @staticmethod
    def _sse_messages(text):
        for event in text.replace("\r\n", "\n").split("\n\n"):
            data = "\n".join(l[5:].lstrip() for l in event.split("\n") if l.startswith("data:"))
            if data:
                try:
                    yield json.loads(data)
                except ValueError:
                    pass  # incomplete event: wait for more bytes

    @staticmethod
    def _dechunk(raw):
        out, i = b"", 0
        while True:
            j = raw.find(b"\r\n", i)
            if j < 0:
                return out
            try:
                n = int(raw[i:j].split(b";")[0], 16)
            except ValueError:
                return out
            if n == 0 or j + 2 + n > len(raw):
                return out + raw[j + 2:j + 2 + n]
            out += raw[j + 2:j + 2 + n]
            i = j + 2 + n + 2

    def rpc(self, method, params=None):
        self._id += 1
        msg = self._post({"jsonrpc": "2.0", "id": self._id, "method": method, "params": params or {}})
        if msg is None:
            raise RuntimeError(f"{method}: empty reply")
        if "error" in msg:
            raise RuntimeError(f"{method}: {msg['error']}")
        return msg.get("result")

    def connect(self):
        res = self.rpc("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                      "clientInfo": {"name": "content-studio-tutor", "version": "0.1"}})
        self._post({"jsonrpc": "2.0", "method": "notifications/initialized"}, notify=True)
        return res

    def tool(self, name, **args):
        """Call a top-level MCP tool and return its text (images are returned as dicts)."""
        res = self.rpc("tools/call", {"name": name, "arguments": args})
        out = []
        for c in res.get("content", []):
            out.append(c.get("text") if c.get("type") == "text" else c)
        if res.get("isError"):
            raise RuntimeError(f"{name}: {out}")
        return out[0] if len(out) == 1 else out


    def call(self, toolset, tool, **args):
        """Call a toolset tool, e.g. call("SlateInspectorToolset.SlateInspectorToolset", "Snapshot", maxDepth=8).

        While the editor runs a slow task (shader compile, level load) every call is refused with "Not run: ...
        slow task ... made no changes", so waiting and retrying is safe.
        """
        import time
        deadline = time.time() + self.busy_wait
        while True:
            try:
                return self.tool("call_tool", toolset_name=toolset, tool_name=tool, arguments=args)
            except RuntimeError as e:
                if "slow task" not in str(e) or time.time() > deadline:
                    raise
                time.sleep(3)

    busy_wait = 300  # seconds to wait out a slow task before giving up


SLATE = "SlateInspectorToolset.SlateInspectorToolset"
EDITOR = "EditorToolset.EditorAppToolset"
# UE 5.9 replaced 5.8's Python toolsets (editor_toolset.toolsets.scene.SceneTools / actor.ActorTools /
# object.ObjectTools) with these native ones, and added ConsoleToolset.
LEVEL = "EditorToolset.LevelToolset"
ACTOR = "EditorToolset.ActorToolset"
OBJECT = "EditorToolset.ObjectToolset"
CONSOLE = "ConsoleToolset.ConsoleToolset"


def alive(url=URL):
    try:
        UnrealMCP(url, timeout=3).connect()
        return True
    except Exception:
        return False
