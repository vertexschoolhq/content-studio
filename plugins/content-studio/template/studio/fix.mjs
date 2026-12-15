// "Fix with Claude": runs Claude Code in the background on one Content Studio note, on the Claude
// subscription this computer is signed in to (the same `claude` the creator chats with), and reports
// what it is doing while it works. One fix runs at a time; the rest wait in line, because two
// fixes editing the same reel would collide.
import { spawn } from "node:child_process";
import path from "node:path";
import { REPO, loadNotes, storyReels, updateNote } from "./lib.mjs";

export const MODELS = ["sonnet", "opus", "fable"];
const jobs = new Map(); // "<key>#<id>" -> job
const queue = [];
let running = null;
let notify = () => {};

const view = (job) => ({ key: job.key, id: job.id, model: job.model, state: job.state, status: job.status, started: job.started });
const tell = (job, patch) => {
  Object.assign(job, patch);
  notify(view(job));
};
const noteOf = (job) => loadNotes(job.key).notes.find((n) => n.id === job.id);

export const onFixChange = (fn) => {
  notify = fn;
};
export const fixJobs = () => [...jobs.values()].map(view);

const prompt = (job, note) => {
  const reel = storyReels().find((r) => r.key === job.key);
  const mark = note.mark
    ? `${note.mark.w ? `He dragged a box at x=${note.mark.x} y=${note.mark.y}, ${note.mark.w}x${note.mark.h} px` : `He clicked at x=${note.mark.x} y=${note.mark.y}`}, in the composition's own pixels.`
    : "He marked no spot: the note is about the whole frame.";
  return [
    'the creator left a review note in Content Studio and pressed "Fix with Claude". Fix this one note now, in this repo.',
    "He is watching the live preview, so be quick and change as little as possible.",
    "",
    reel
      ? `Reel: "${reel.title}", a Content Studio reel. Its data is "${reel.title}/footage/storyboard.json", it is staged as public/${reel.key}/ and played by the Storyboard composition.`
      : `Composition: ${job.key}, registered in src/Root.tsx. Its source is under src/.`,
    `Note #${note.id} at ${note.time} (frame ${note.frame})${note.beat ? `, beat ${note.beat}` : ""}.`,
    note.line ? `Script line: "${note.line}"` : null,
    note.onScreen ? `On screen at that frame: ${note.onScreen}` : null,
    mark,
    `His note: "${note.text}"`,
    note.stillThere
      ? `He sent this back as STILL THERE (${note.stillThere}x). Your last reply was: "${note.reply}". That did not fix what he sees, so check what is really on screen at that frame.`
      : null,
    "",
    "Rules:",
    "- One note = one change. Touch only what the note flags. Never change the script, the voiceover, other beats or other reels.",
    "- Follow src/reel-kit/EDITING.md, src/style/README.md and the workspace CLAUDE.md.",
    "- Remotion code changes show in his preview by themselves.",
    reel
      ? `- After changing this reel's beats, shots or footage, run: PYTHONIOENCODING=utf-8 python studio/preview.py "${reel.title}". If the shot on screen is a clip rendered from a composition in src/, change that composition, render only that clip to a new versioned file in the reel's footage folder (npx remotion render src/index.ts <CompId> ...), point the beat at it, then run preview.py.`
      : null,
    "- Never render the whole reel, never commit, and never delete a file you did not create in this run. Keep earlier versions of clips.",
    "- Looking at pictures is expensive. Only open an image if the note cannot be fixed without seeing it, and make a JPG no wider than 640 px first.",
    "- If the note needs something you cannot get or verify (a picture that is not on disk, a choice that is his to make), do not fake it: leave everything as it is and say what you need.",
    "",
    "When finished, run exactly one of these and stop:",
    `  node studio/notes.mjs fixed "${job.key}" ${note.id} "<one plain sentence: what changed>"`,
    `  node studio/notes.mjs reply "${job.key}" ${note.id} "<one plain sentence: why it is not fixed and what you need from him>"`,
  ].filter((line) => line !== null).join("\n");
};

/** One short line for the note card from a piece of Claude's output. */
const describe = (block) => {
  if (block.type === "text") return block.text.trim().split("\n")[0].slice(0, 160) || null;
  if (block.type !== "tool_use") return null;
  const input = block.input || {};
  const file = path.basename(String(input.file_path || ""));
  if (block.name === "Read") return `Reading ${file}`;
  if (block.name === "Edit" || block.name === "Write") return `Editing ${file}`;
  if (block.name === "Glob" || block.name === "Grep") return `Searching for ${String(input.pattern || "").slice(0, 60)}`;
  if (block.name === "Bash" || block.name === "PowerShell") {
    return String(input.description || `Running ${String(input.command || "").slice(0, 110)}`).slice(0, 160);
  }
  return `Using ${block.name}`;
};

const next = () => {
  if (!running && queue.length) run(queue.shift());
};

const run = (job) => {
  const note = noteOf(job);
  if (!note || note.status !== "open") {
    jobs.delete(`${job.key}#${job.id}`);
    tell(job, { state: "done", status: "Already handled." });
    return next();
  }
  running = job;
  const replyBefore = note.reply;
  let last = "";
  let errors = "";
  let buffer = "";
  let ended = false;
  tell(job, { state: "running", status: "Starting Claude", started: Date.now() });

  const end = (problem) => {
    if (ended) return;
    ended = true;
    running = null;
    job.proc = null;
    jobs.delete(`${job.key}#${job.id}`);
    const now = noteOf(job);
    if (job.state === "stopped") {
      if (now?.status === "open") updateNote(job.key, job.id, { reply: "Stopped. Anything Claude had already changed is still there." });
      tell(job, { status: "Stopped." });
    } else if (now?.status === "fixed") {
      tell(job, { state: "done", status: now.reply });
    } else {
      // Claude ended without marking it fixed: keep the note open and show why on the card.
      const wrote = now && now.reply && now.reply !== replyBefore;
      const why = wrote ? now.reply : (problem || last || "Claude stopped without fixing it.").slice(0, 600);
      if (now && !wrote) updateNote(job.key, job.id, { reply: why });
      tell(job, { state: "failed", status: why });
    }
    next();
  };

  let proc;
  try {
    proc = spawn("claude", [
      "-p", "--output-format", "stream-json", "--verbose", "--model", job.model,
      "--permission-mode", "auto", // safe steps run by themselves; risky ones are refused, never asked
      "--strict-mcp-config", // no browser, Discord or other connectors: faster start, fewer tokens
      "--no-session-persistence",
    ], { cwd: REPO, windowsHide: true, stdio: ["pipe", "pipe", "pipe"] });
  } catch (err) {
    return end(`Couldn't start Claude Code: ${err.message}`);
  }
  job.proc = proc;
  proc.on("error", (err) => end(`Couldn't start Claude Code: ${err.message}`));
  proc.stdin.on("error", () => undefined);
  proc.stdin.end(prompt(job, note));
  proc.stderr.on("data", (chunk) => (errors = (errors + chunk).slice(-600)));
  proc.stdout.setEncoding("utf8");
  proc.stdout.on("data", (chunk) => {
    buffer += chunk;
    for (let at = buffer.indexOf("\n"); at >= 0; at = buffer.indexOf("\n")) {
      const line = buffer.slice(0, at).trim();
      buffer = buffer.slice(at + 1);
      if (!line) continue;
      let event;
      try {
        event = JSON.parse(line);
      } catch {
        continue;
      }
      if (event.type === "assistant") {
        for (const block of event.message?.content || []) {
          const status = describe(block);
          if (block.type === "text" && block.text.trim()) last = block.text.trim();
          if (status && job.state === "running") tell(job, { status });
        }
      } else if (event.type === "result") {
        if (typeof event.result === "string" && event.result.trim()) last = event.result.trim();
      }
    }
  });
  proc.on("close", (code) => end(code ? errors.trim() || `Claude stopped early (code ${code}).` : null));
};

/** Queue a fix for one open note. Returns the job as the page sees it. */
export const startFix = (key, id, model) => {
  const name = `${key}#${Number(id)}`;
  if (jobs.has(name)) return view(jobs.get(name));
  const job = { key, id: Number(id), model: MODELS.includes(model) ? model : MODELS[0], state: "queued", status: "Waiting for the fix before it", started: null, proc: null };
  const note = noteOf(job);
  if (!note) throw new Error(`No note #${id} on this reel.`);
  if (note.status !== "open") throw new Error("That note is not open.");
  jobs.set(name, job);
  queue.push(job);
  notify(view(job));
  next();
  return view(job);
};

export const stopFix = (key, id) => {
  const name = `${key}#${Number(id)}`;
  const job = jobs.get(name);
  if (!job) return;
  const waiting = queue.indexOf(job);
  if (waiting >= 0) {
    queue.splice(waiting, 1);
    jobs.delete(name);
    return tell(job, { state: "stopped", status: "Taken out of line." });
  }
  job.state = "stopped";
  // Claude starts renders and scripts of its own; end the whole tree.
  if (job.proc?.pid) spawn("taskkill", ["/PID", String(job.proc.pid), "/T", "/F"], { windowsHide: true });
};

export const stopAllFixes = () => {
  for (const job of [...jobs.values()]) stopFix(job.key, job.id);
};
