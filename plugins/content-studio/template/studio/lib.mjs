// Shared by the Content Studio server (server.mjs) and the notes reader Claude runs (notes.mjs):
// which reels exist, where each one's notes live, and what a frame of a reel is showing.
import crypto from "node:crypto";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

export const REPO = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const CODE_NOTES = path.join(REPO, "studio", "notes");
const KEY_RE = /^[A-Za-z0-9_-]+$/;
/** Silent hold after the VO (reel-kit TAIL_FRAMES), so the last beat runs to the end of the reel. */
const TAIL = 60;

/** One value from the text of a KEY=value file (a workspace's tools/.env). "" when it is missing or empty. */
export const envValue = (text, name) => {
  for (const line of String(text || "").split(/\r?\n/)) {
    const i = line.indexOf("=");
    if (i > 0 && line.slice(0, i).trim() === name) return line.slice(i + 1).trim().replace(/^"(.*)"$/, "$1");
  }
  return "";
};

export const readJson = (file) => {
  try {
    return JSON.parse(fs.readFileSync(file, "utf8"));
  } catch {
    return null;
  }
};

/** Same name Content Studio's storyboard.py stages a reel under (public/<name>, src/<name>). */
export const stageName = (folder) => {
  const slug = (folder.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "") || "reel").slice(0, 48);
  const hash = crypto.createHash("sha1").update(folder, "utf8").digest("hex").slice(0, 4);
  return `sb-${slug.slice(0, 40)}-${hash}`;
};

/** Reels made with Content Studio that have been staged at least once, newest work first. */
export const storyReels = () => {
  const reels = [];
  for (const entry of fs.readdirSync(REPO, { withFileTypes: true })) {
    if (!entry.isDirectory() || entry.name.startsWith(".") || entry.name === "node_modules") continue;
    const story = path.join(REPO, entry.name, "footage", "storyboard.json");
    const key = stageName(entry.name);
    const staged = path.join(REPO, "public", key, "storyboard.json");
    if (!fs.existsSync(story) || !fs.existsSync(staged)) continue;
    reels.push({ key, title: entry.name, props: `/${key}/storyboard.json`, changed: fs.statSync(staged).mtimeMs });
  }
  return reels.sort((a, b) => b.changed - a.changed);
};

/** A reel by its key, its folder name, or a unique part of the folder name. Null when it isn't a Content Studio reel. */
export const findStoryReel = (query) => {
  const q = String(query).trim().toLowerCase();
  const reels = storyReels();
  const exact = reels.find((r) => r.key.toLowerCase() === q || r.title.toLowerCase() === q);
  if (exact) return exact;
  const partial = reels.filter((r) => r.title.toLowerCase().includes(q));
  return partial.length === 1 ? partial[0] : null;
};

/** Beats with the frames each one covers, from the script split and the measured VO words. */
export const beatsFor = (title) => {
  const story = readJson(path.join(REPO, title, "footage", "storyboard.json"));
  const words = story?.timing?.words;
  if (!story?.beats?.length || !words?.length) return [];
  const beats = [];
  let at = 0;
  for (const [i, beat] of story.beats.entries()) {
    const count = String(beat.text || "").trim().split(/\s+/).filter(Boolean).length;
    if (!count || at >= words.length) return [];
    beats.push({ n: i + 1, text: String(beat.text).trim(), from: i === 0 ? 0 : words[at].from, to: 0 });
    at += count;
  }
  if (at !== words.length) return []; // the script changed since the VO was timed
  const end = (story.timing.durationInFrames || words[words.length - 1].to) + TAIL;
  beats.forEach((b, i) => (b.to = i + 1 < beats.length ? beats[i + 1].from : end));
  return beats;
};

/** What the staged reel has on screen at a frame, e.g. "beat5_youtube_ab12.mp4 (video)". */
const onScreen = (key, frame) => {
  const props = readJson(path.join(REPO, "public", key, "storyboard.json"));
  const shots = (props?.shots || []).filter((s) => frame >= s.from && frame < s.from + s.durationInFrames);
  return shots
    .map((s) => {
      const files = [s.src, s.src2].filter(Boolean).map((f) => path.basename(f));
      const what = files.length ? files.join(" + ") : `"${s.text || ""}"`;
      return `${what} (${s.kind}${s.label ? `, ${[s.label, s.label2].filter(Boolean).join(" / ")}` : ""})`;
    })
    .join("; ");
};

/** Cover composition id -> reel folder (studio/covers.json; add a line when a reel gets a cover). */
const covers = () => readJson(path.join(REPO, "studio", "covers.json")) || {};

/** What the studio needs to know about one reel or composition besides its picture. */
export const reelInfo = (key) => {
  const reel = storyReels().find((r) => r.key === key);
  const map = covers();
  if (!reel) {
    // A cover: say which reel it belongs to, so the page can link back.
    const owner = storyReels().find((r) => r.title === map[key]);
    return { beats: [], versions: [], cover: null, coverOf: map[key] ? { title: map[key], key: owner?.key ?? null } : null };
  }
  const story = readJson(path.join(REPO, reel.title, "footage", "storyboard.json"));
  const versions = (story?.versions || [])
    .filter((v) => v?.file && fs.existsSync(path.join(REPO, reel.title, v.file)))
    .map((v) => ({ n: v.n, file: v.file, at: v.at || "", notes: String(v.notes || "").slice(0, 400) }));
  return {
    beats: beatsFor(reel.title),
    versions,
    cover: Object.keys(map).find((id) => map[id] === reel.title) ?? null,
    coverOf: null,
  };
};

/** The reel folder a cover composition saves its PNG into, or null. */
export const coverFolder = (compId) => {
  const title = covers()[compId];
  return title && fs.existsSync(path.join(REPO, title)) ? title : null;
};

// ------------------------------------------------------------------ notes ---

/** Content Studio reels keep notes beside their versions; everything else under studio/notes. */
export const notesFile = (key) => {
  const reel = storyReels().find((r) => r.key === key);
  if (reel) return path.join(REPO, reel.title, "notes.json");
  if (!KEY_RE.test(key)) throw new Error(`Unknown reel: ${key}`);
  return path.join(CODE_NOTES, `${key}.json`);
};

export const loadNotes = (key) => {
  const file = notesFile(key);
  const data = readJson(file);
  const stamp = fs.existsSync(file) ? fs.statSync(file).mtimeMs : 0;
  return { notes: Array.isArray(data?.notes) ? data.notes : [], stamp };
};

const saveNotes = (key, notes) => {
  const file = notesFile(key);
  fs.mkdirSync(path.dirname(file), { recursive: true });
  const tmp = `${file}.tmp`;
  fs.writeFileSync(tmp, JSON.stringify({ reel: storyReels().find((r) => r.key === key)?.title || key, notes }, null, 2));
  fs.renameSync(tmp, file);
};

export const timeLabel = (frame, fps) => {
  const secs = frame / fps;
  return `${Math.floor(secs / 60)}:${(secs % 60).toFixed(2).padStart(5, "0")}`;
};

const num = (v, lo, hi) => (Number.isFinite(v) ? Math.min(hi, Math.max(lo, Math.round(v))) : null);

/** A new note from the studio. The server adds what Claude needs to act on it without watching the reel. */
export const addNote = (key, input) => {
  const { notes } = loadNotes(key);
  const text = String(input.text || "").trim().slice(0, 2000);
  if (!text) throw new Error("The note is empty.");
  const fps = num(input.fps, 1, 240) || 60;
  const frame = num(input.frame, 0, 1e7) ?? 0;
  const reel = storyReels().find((r) => r.key === key);
  const beat = reel ? beatsFor(reel.title).find((b) => frame >= b.from && frame < b.to) : null;
  const note = {
    id: notes.reduce((m, n) => Math.max(m, n.id), 0) + 1,
    status: "open",
    frame,
    time: timeLabel(frame, fps),
    beat: beat?.n ?? null,
    line: beat?.text ?? null,
    onScreen: reel ? onScreen(key, frame) || null : null,
    // Where he clicked or the box he dragged, in the reel's own pixels (1080x1920 for a reel).
    mark: input.mark && Number.isFinite(input.mark.x)
      ? { x: num(input.mark.x, 0, 1e5), y: num(input.mark.y, 0, 1e5), w: num(input.mark.w, 0, 1e5) || 0, h: num(input.mark.h, 0, 1e5) || 0 }
      : null,
    text,
    reply: "",
    stillThere: 0,
    created: new Date().toISOString(),
  };
  saveNotes(key, [...notes, note]);
  return note;
};

/** Change one note. `patch` may set text, status ("open" | "fixed" | "done"), reply, stillThere. */
export const updateNote = (key, id, patch) => {
  const { notes } = loadNotes(key);
  const note = notes.find((n) => n.id === Number(id));
  if (!note) throw new Error(`No note #${id} on this reel.`);
  if (typeof patch.text === "string" && patch.text.trim()) note.text = patch.text.trim().slice(0, 2000);
  if (["open", "fixed", "done"].includes(patch.status)) note.status = patch.status;
  if (typeof patch.reply === "string") note.reply = patch.reply.trim().slice(0, 1000);
  if (patch.stillThere) note.stillThere = (note.stillThere || 0) + 1;
  saveNotes(key, notes);
  return note;
};

/** Fixes that are not in a rendered version yet: what the next version's notes should say. */
export const unrenderedFixes = (key) =>
  loadNotes(key).notes.filter((n) => (n.status === "fixed" || n.status === "done") && !n.version && n.reply);

/** After a render: these fixes are in version n. */
export const stampVersion = (key, n) => {
  const { notes } = loadNotes(key);
  let changed = false;
  for (const note of notes) {
    if ((note.status === "fixed" || note.status === "done") && !note.version) {
      note.version = n;
      changed = true;
    }
  }
  if (changed) saveNotes(key, notes);
};

export const deleteNote = (key, id) => {
  const { notes } = loadNotes(key);
  saveNotes(key, notes.filter((n) => n.id !== Number(id)));
};

/** Every reel or composition that has notes, with how many are waiting on Claude and on the creator. */
export const noteCounts = () => {
  const counts = {};
  const tally = (key, title) => {
    const { notes } = loadNotes(key);
    if (!notes.length) return;
    counts[key] = {
      title,
      open: notes.filter((n) => n.status === "open").length,
      fixed: notes.filter((n) => n.status === "fixed").length,
    };
  };
  for (const reel of storyReels()) tally(reel.key, reel.title);
  if (fs.existsSync(CODE_NOTES)) {
    for (const file of fs.readdirSync(CODE_NOTES)) {
      if (file.endsWith(".json") && KEY_RE.test(file.slice(0, -5))) tally(file.slice(0, -5), file.slice(0, -5));
    }
  }
  return counts;
};
