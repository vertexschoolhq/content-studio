// Content Studio: plays every reel in this repo live from its code (no render) and saves the creator's
// frame notes where Claude can read them (studio/notes.mjs). Start: node studio/server.mjs [--open]
//
// Local only. It listens on 127.0.0.1, refuses other hosts and cross-site writes, and serves
// nothing outside public/ and its own page.
import { exec } from "node:child_process";
import fs from "node:fs";
import http from "node:http";
import path from "node:path";
import * as esbuild from "esbuild";
import { recycle, scanCleanup } from "./cleanup.mjs";
import { fixJobs, onFixChange, startFix, stopAllFixes, stopFix } from "./fix.mjs";
import { REPO, addNote, deleteNote, loadNotes, noteCounts, reelInfo, storyReels, updateNote } from "./lib.mjs";
import { onRenderChange, renderJobs, startRender, stopAllRenders, stopRender } from "./render.mjs";
import { SOUNDS, generateSfx, hasElevenKey, library, loadMix, loadSound, removeSound, saveMix, saveSound, saveUpload } from "./sound.mjs";

const PORT = Number(process.env.CONTENT_STUDIO_PORT || 8790);
const HOST = "127.0.0.1";
const APP = path.join(REPO, "studio", "app");
const CACHE = path.join(REPO, "studio", ".cache");
const PUBLIC = path.join(REPO, "public");
const TYPES = {
  ".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8",
  ".json": "application/json; charset=utf-8", ".map": "application/json", ".svg": "image/svg+xml",
  ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp", ".gif": "image/gif",
  ".avif": "image/avif", ".mp4": "video/mp4", ".webm": "video/webm", ".mov": "video/quicktime",
  ".mp3": "audio/mpeg", ".wav": "audio/wav", ".m4a": "audio/mp4", ".otf": "font/otf", ".ttf": "font/ttf",
  ".woff": "font/woff", ".woff2": "font/woff2",
};

// ------------------------------------------------------------- live page ---

const clients = new Set();
const send = (event, data = {}) => {
  for (const res of clients) res.write(`event: ${event}\ndata: ${JSON.stringify(data)}\n\n`);
};

/** Changes with every good build and every server start, so an open page knows its code is old. */
let build = { id: `${Date.now()}`, error: null };

const ctx = await esbuild.context({
  entryPoints: [path.join(APP, "main.tsx")],
  bundle: true,
  format: "esm",
  outfile: path.join(CACHE, "app.js"),
  sourcemap: true,
  platform: "browser",
  target: "es2022",
  jsx: "automatic",
  define: { "process.env.NODE_ENV": '"development"' },
  logLevel: "silent",
  plugins: [{
    name: "content-studio",
    setup(b) {
      // Root.tsx imports Tailwind for the render bundle; no reel uses its classes.
      b.onLoad({ filter: /[\\/]src[\\/]index\.css$/ }, () => ({ contents: "", loader: "js" }));
      // The saved music of the code reels is for renders. The page gets the clips live (LiveMix),
      // so a save must not rebuild and reload it: the import never reaches the real file.
      b.onResolve({ filter: /studio-mix\.json$/ }, () => ({ path: "studio-mix", namespace: "live-mix" }));
      b.onLoad({ filter: /.*/, namespace: "live-mix" }, () => ({ contents: "{}", loader: "json" }));
      b.onEnd((result) => {
        const error = result.errors.length
          ? result.errors.slice(0, 3).map((e) => `${e.location ? `${e.location.file}:${e.location.line}  ` : ""}${e.text}`).join("\n")
          : null;
        build = { id: error ? build.id : `${Date.now()}`, error };
        send("build", build);
        console.log(error ? `Build failed:\n${error}` : "Built the reels.");
      });
    },
  }],
});
await ctx.watch();

// A staged reel changed on disk (new storyboard.json, a re-cut clip): tell the open preview.
let mediaTimer = null;
/** The music timeline saves into public/ too; the page already plays those changes, so it is not told. */
let quietUntil = 0;
fs.watch(PUBLIC, { recursive: true }, (_event, file) => {
  if (Date.now() < quietUntil || String(file || "").split(/[\\/]/)[0] === "studio-mix") return;
  clearTimeout(mediaTimer);
  mediaTimer = setTimeout(() => send("media", { at: Date.now() }), 600);
});

// A background fix moved on (started, a new step, done): show it on the note card.
onFixChange((job) => send("fix", job));
onRenderChange((job) => send("render", job));
for (const signal of ["SIGINT", "SIGTERM"]) {
  process.on(signal, () => {
    stopAllFixes();
    stopAllRenders();
    process.exit(0);
  });
}

// ----------------------------------------------------------------- server ---

const json = (res, code, body) => {
  res.writeHead(code, { "Content-Type": TYPES[".json"], "Cache-Control": "no-store" });
  res.end(JSON.stringify(body));
};

const sendFile = (req, res, file) => {
  let stat;
  try {
    stat = fs.statSync(file);
  } catch {
    stat = null;
  }
  if (!stat?.isFile()) {
    res.writeHead(404, { "Content-Type": "text/plain" });
    return res.end("Not found");
  }
  const head = {
    "Content-Type": TYPES[path.extname(file).toLowerCase()] || "application/octet-stream",
    "Cache-Control": "no-cache",
    "Accept-Ranges": "bytes",
    "Last-Modified": stat.mtime.toUTCString(),
  };
  const range = /^bytes=(\d*)-(\d*)$/.exec(req.headers.range || "");
  if (range && (range[1] || range[2])) {
    // Video seeking: the browser asks for byte ranges.
    const start = range[1] ? Number(range[1]) : Math.max(0, stat.size - Number(range[2]));
    const end = range[1] && range[2] ? Math.min(Number(range[2]), stat.size - 1) : stat.size - 1;
    if (start > end || start >= stat.size) {
      res.writeHead(416, { "Content-Range": `bytes */${stat.size}` });
      return res.end();
    }
    res.writeHead(206, { ...head, "Content-Range": `bytes ${start}-${end}/${stat.size}`, "Content-Length": end - start + 1 });
    return req.method === "HEAD" ? res.end() : fs.createReadStream(file, { start, end }).pipe(res);
  }
  if (req.headers["if-modified-since"] === head["Last-Modified"]) {
    res.writeHead(304, head);
    return res.end();
  }
  res.writeHead(200, { ...head, "Content-Length": stat.size });
  return req.method === "HEAD" ? res.end() : fs.createReadStream(file).pipe(res);
};

const body = (req) =>
  new Promise((resolve, reject) => {
    let data = "";
    req.on("data", (chunk) => {
      data += chunk;
      if (data.length > 1e6) reject(new Error("Too large"));
    });
    req.on("end", () => {
      try {
        resolve(JSON.parse(data || "{}"));
      } catch {
        reject(new Error("Bad request"));
      }
    });
    req.on("error", reject);
  });

const rawBody = (req, limit) =>
  new Promise((resolve, reject) => {
    const chunks = [];
    let size = 0;
    req.on("data", (chunk) => {
      size += chunk.length;
      if (size > limit) {
        reject(new Error("That file is too large."));
        req.destroy();
      } else chunks.push(chunk);
    });
    req.on("end", () => resolve(Buffer.concat(chunks)));
    req.on("error", reject);
  });

const api = async (req, res, url) => {
  const key = url.searchParams.get("key") || "";
  if (req.method === "GET" && url.pathname === "/api/reels") {
    return json(res, 200, { reels: storyReels(), counts: noteCounts() });
  }
  if (req.method === "GET" && url.pathname === "/api/reel") return json(res, 200, reelInfo(key));
  if (req.method === "GET" && url.pathname === "/api/notes") return json(res, 200, loadNotes(key));
  if (req.method === "GET" && url.pathname === "/api/sound") {
    // Levels, bed and effects are a Content Studio reel's; any reel can use the library.
    const story = storyReels().some((r) => r.key === key);
    return json(res, 200, { sound: story ? loadSound(key) : null, library: library(), eleven: hasElevenKey() });
  }
  if (req.method === "GET" && url.pathname === "/api/mix") return json(res, 200, loadMix(key));
  if (req.method === "GET" && url.pathname === "/api/cleanup") return json(res, 200, { groups: scanCleanup() });
  if (req.method === "POST" && url.pathname === "/api/sound/upload") {
    // The sound file itself is the request body.
    const file = saveUpload(url.searchParams.get("name"), await rawBody(req, 80e6));
    return json(res, 200, { file, library: library() });
  }
  if (req.method === "POST") {
    const input = await body(req);
    if (url.pathname === "/api/sound") return json(res, 200, { sound: saveSound(input.key, input.sound), library: library() });
    if (url.pathname === "/api/mix") {
      quietUntil = Date.now() + 3000;
      return json(res, 200, saveMix(String(input.key || ""), { reel: input.reel, clips: input.clips }));
    }
    if (url.pathname === "/api/sound/generate") return json(res, 200, { file: await generateSfx(input), library: library() });
    if (url.pathname === "/api/sound/remove") {
      await removeSound(input.file);
      return json(res, 200, { library: library() });
    }
    if (url.pathname === "/api/render") return json(res, 200, startRender(input.key, input.title, input.still));
    if (url.pathname === "/api/render/stop") return json(res, 200, { stopped: stopRender(input.key) ?? true });
    if (url.pathname === "/api/cleanup") {
      const moved = await recycle(Array.isArray(input.paths) ? input.paths.map(String) : []);
      return json(res, 200, { moved, groups: scanCleanup() });
    }
    if (url.pathname === "/api/fix") return json(res, 200, startFix(input.key, input.id, input.model));
    if (url.pathname === "/api/fix/stop") return json(res, 200, { stopped: stopFix(input.key, input.id) ?? true });
    if (url.pathname === "/api/notes/add") addNote(input.key, input);
    else if (url.pathname === "/api/notes/update") updateNote(input.key, input.id, input.patch || {});
    else if (url.pathname === "/api/notes/delete") deleteNote(input.key, input.id);
    else return json(res, 404, { error: "Not found" });
    return json(res, 200, loadNotes(input.key));
  }
  return json(res, 404, { error: "Not found" });
};

const server = http.createServer(async (req, res) => {
  const hosts = [`${HOST}:${PORT}`, `localhost:${PORT}`];
  const origin = req.headers.origin;
  if (!hosts.includes(req.headers.host) || (origin && !hosts.some((h) => origin === `http://${h}`))) {
    res.writeHead(403, { "Content-Type": "text/plain" });
    return res.end("Content Studio only answers this computer.");
  }
  const url = new URL(req.url, `http://${HOST}:${PORT}`);
  try {
    if (url.pathname === "/events") {
      res.writeHead(200, { "Content-Type": "text/event-stream", "Cache-Control": "no-store", Connection: "keep-alive" });
      res.write(`event: build\ndata: ${JSON.stringify(build)}\n\n`);
      for (const job of fixJobs()) res.write(`event: fix\ndata: ${JSON.stringify(job)}\n\n`);
      for (const job of renderJobs()) res.write(`event: render\ndata: ${JSON.stringify(job)}\n\n`);
      clients.add(res);
      return req.on("close", () => clients.delete(res));
    }
    if (url.pathname.startsWith("/api/")) return await api(req, res, url);
    if (req.method !== "GET" && req.method !== "HEAD") return json(res, 405, { error: "Not allowed" });
    if (url.pathname === "/") {
      // The page carries the build it was served with, so it can tell when its code is old.
      const html = fs.readFileSync(path.join(APP, "index.html"), "utf8").replaceAll("{{build}}", build.id);
      res.writeHead(200, { "Content-Type": TYPES[".html"], "Cache-Control": "no-store" });
      return res.end(html);
    }
    if (url.pathname === "/studio/styles.css") return sendFile(req, res, path.join(APP, "styles.css"));
    if (url.pathname === "/studio/app.js" || url.pathname === "/studio/app.js.map") {
      return sendFile(req, res, path.join(CACHE, path.basename(url.pathname)));
    }
    if (url.pathname.startsWith("/studio/sounds/")) {
      // The sound library, for listening before a sound goes on a reel.
      return sendFile(req, res, path.join(SOUNDS, path.basename(decodeURIComponent(url.pathname))));
    }
    if (url.pathname === "/reel-file") {
      // A rendered version or cover in a reel's own folder, for Before / After.
      const reel = storyReels().find((r) => r.key === url.searchParams.get("key"));
      const name = path.basename(url.searchParams.get("file") || "");
      if (!reel || !/\.(mp4|png)$/i.test(name)) return json(res, 404, { error: "Not found" });
      return sendFile(req, res, path.join(REPO, reel.title, name));
    }
    // Everything else is a reel asset, exactly where staticFile() looks for it.
    const file = path.resolve(PUBLIC, `.${decodeURIComponent(url.pathname)}`);
    if (!file.startsWith(PUBLIC + path.sep)) return json(res, 403, { error: "Outside public/" });
    return sendFile(req, res, file);
  } catch (err) {
    return json(res, 400, { error: err.message });
  }
});

server.on("error", (err) => {
  console.error(err.code === "EADDRINUSE" ? `Content Studio is already running: http://${HOST}:${PORT}` : err.message);
  process.exit(err.code === "EADDRINUSE" ? 0 : 1);
});
server.listen(PORT, HOST, () => {
  console.log(`Content Studio: http://${HOST}:${PORT}`);
  if (process.argv.includes("--open")) exec(`start "" "http://${HOST}:${PORT}"`);
});
