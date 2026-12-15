// Content Studio's Render button. One render at a time; the rest wait in line.
//   Content Studio reel -> python studio/render.py: renders and files "<Reel> vN.mp4" as the next version
//   still (a cover)     -> remotion still, saved as "<Reel>/<Reel> cover.png" when the cover belongs to a reel
//   anything else       -> remotion render to out/<CompId>.mp4
import { spawn } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import { REPO, coverFolder, stampVersion, storyReels, unrenderedFixes } from "./lib.mjs";
import { stageMix } from "./sound.mjs";

const REMOTION = path.join(REPO, "node_modules", "@remotion", "cli", "remotion-cli.js");
const jobs = new Map(); // key -> job
const queue = [];
let running = null;
let notify = () => {};

const view = (job) => ({ key: job.key, title: job.title, state: job.state, status: job.status, pct: job.pct, started: job.started, file: job.file });
const tell = (job, patch) => {
  Object.assign(job, patch);
  notify(view(job));
};
export const onRenderChange = (fn) => {
  notify = fn;
};
export const renderJobs = () => [...jobs.values()].map(view);

const next = () => {
  if (!running && queue.length) run(queue.shift());
};

/** The command for this job, and where the result ends up (relative to the repo). */
const plan = (job) => {
  const reel = storyReels().find((r) => r.key === job.key);
  if (reel) {
    const fixes = unrenderedFixes(job.key).map((n) => `${n.beat ? `beat ${n.beat}: ` : ""}${n.reply}`).join("; ");
    return { cmd: "python", args: [path.join(REPO, "studio", "render.py"), reel.title, fixes], file: null, env: { PYTHONIOENCODING: "utf-8" } };
  }
  if (!/^[A-Za-z0-9_-]+$/.test(job.key)) throw new Error(`Unknown composition: ${job.key}`);
  if (job.still) {
    const folder = coverFolder(job.key);
    const file = folder ? path.join(folder, `${folder} cover.png`) : path.join("out", `${job.key}.png`);
    if (folder && fs.existsSync(path.join(REPO, file))) {
      // Keep the cover it replaces, once, beside it.
      fs.copyFileSync(path.join(REPO, file), path.join(REPO, folder, `${folder} cover (before).png`));
    }
    return { cmd: process.execPath, args: [REMOTION, "still", "src/index.ts", job.key, file], file, env: {} };
  }
  stageMix(job.key); // the music on its timeline, where the render looks for it
  const file = path.join("out", `${job.key}.mp4`);
  return { cmd: process.execPath, args: [REMOTION, "render", "src/index.ts", job.key, file, "--codec=h264", "--crf=18"], file, env: {} };
};

const run = (job) => {
  running = job;
  let tail = [];
  let buffer = "";
  let ended = false;
  const end = (problem) => {
    if (ended) return;
    ended = true;
    running = null;
    job.proc = null;
    jobs.delete(job.key);
    if (job.state === "stopped") tell(job, { status: "Stopped." });
    else if (problem) tell(job, { state: "failed", status: problem.slice(0, 500) });
    else tell(job, { state: "done", pct: 1, status: `Saved ${path.basename(job.file || "")}` });
    next();
  };
  let step;
  try {
    step = plan(job);
  } catch (err) {
    return end(err.message);
  }
  tell(job, { state: "running", status: "Starting the render", started: Date.now(), file: step.file });
  const proc = spawn(step.cmd, step.args, { cwd: REPO, windowsHide: true, env: { ...process.env, ...step.env }, stdio: ["ignore", "pipe", "pipe"] });
  job.proc = proc;
  const onText = (chunk) => {
    buffer += chunk;
    // Remotion redraws its progress line with \r; treat both as line ends.
    const lines = buffer.split(/[\r\n]+/);
    buffer = lines.pop() ?? "";
    for (const raw of lines) {
      const line = raw.replace(/\u001b\[[0-9;]*m/g, "").trim();
      if (!line) continue;
      tail = [...tail, line].slice(-6);
      const version = /^VERSION (\d+) (.+)$/.exec(line);
      const frames = /(Rendered|Encoded)\s+(\d+)\s*(?:\/|of)\s*(\d+)/.exec(line);
      if (version) {
        job.file = version[2];
        stampVersion(job.key, Number(version[1]));
      } else if (frames) {
        const part = Number(frames[2]) / Math.max(1, Number(frames[3]));
        tell(job, { pct: frames[1] === "Rendered" ? part * 0.8 : 0.8 + part * 0.2, status: `${frames[1]} ${frames[2]} of ${frames[3]} frames` });
      } else if (job.state === "running" && !/^\+|^○|^Render/.test(line)) {
        tell(job, { status: line.slice(0, 160) });
      }
    }
  };
  proc.stdout.setEncoding("utf8");
  proc.stderr.setEncoding("utf8");
  proc.stdout.on("data", onText);
  proc.stderr.on("data", onText);
  proc.on("error", (err) => end(`Couldn't start the render: ${err.message}`));
  proc.on("close", (code) => end(code ? tail.slice(-3).join(" / ") || `The render stopped (code ${code}).` : null));
};

export const startRender = (key, title, still) => {
  if (jobs.has(key)) return view(jobs.get(key));
  const job = { key, title: String(title || key).slice(0, 120), still: Boolean(still), state: "queued", status: "Waiting for the render before it", pct: 0, started: null, file: null, proc: null };
  jobs.set(key, job);
  queue.push(job);
  notify(view(job));
  next();
  return view(job);
};

export const stopRender = (key) => {
  const job = jobs.get(key);
  if (!job) return;
  const waiting = queue.indexOf(job);
  if (waiting >= 0) {
    queue.splice(waiting, 1);
    jobs.delete(key);
    return tell(job, { state: "stopped", status: "Taken out of line." });
  }
  job.state = "stopped";
  if (job.proc?.pid) spawn("taskkill", ["/PID", String(job.proc.pid), "/T", "/F"], { windowsHide: true });
};

export const stopAllRenders = () => {
  for (const job of [...jobs.values()]) stopRender(job.key);
};
