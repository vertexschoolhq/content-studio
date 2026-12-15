// Disk cleanup for Content Studio. It only lists; nothing moves until the creator ticks files and confirms,
// and then they go to the Windows Recycle Bin, never deleted outright.
//   "copy"    a staged copy in public/sb-*/ the staged reel no longer plays (the original is in the reel's footage)
//   "footage" a clip or still in <Reel>/footage the current cut doesn't use (older versions' videos still play)
import { spawn } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import { REPO, readJson, storyReels } from "./lib.mjs";

const MEDIA = /\.(mp4|webm|mov|png|jpe?g|webp|gif|avif|mp3|wav|m4a)$/i;
const KEEP_STAGED = new Set(["storyboard.json", "vo.mp3", "vo-words-raw.json"]);

const sizeOf = (file) => {
  try {
    return fs.statSync(file).size;
  } catch {
    return 0;
  }
};

const filesIn = (dir) => {
  try {
    return fs.readdirSync(dir, { withFileTypes: true }).filter((e) => e.isFile()).map((e) => e.name);
  } catch {
    return [];
  }
};

export const scanCleanup = () => {
  const groups = [];
  for (const reel of storyReels()) {
    const pub = path.join(REPO, "public", reel.key);
    const props = readJson(path.join(pub, "storyboard.json")) || {};
    const playing = new Set(
      [...(props.shots || []).flatMap((s) => [s.src, s.src2]), props.bed?.src, props.vo, props.endImage, props.sound?.music?.src,
        ...(props.sound?.sfx || []).map((s) => s.src), ...(props.sound?.clips || []).map((s) => s.src)].filter(Boolean).map((p) => path.basename(p)),
    );
    const copies = filesIn(pub).filter((f) => !KEEP_STAGED.has(f) && !playing.has(f));

    const footageDir = path.join(REPO, reel.title, "footage");
    const story = readJson(path.join(footageDir, "storyboard.json")) || {};
    const used = new Set(
      [...(story.beats || []).flatMap((b) => (b.shots || []).map((s) => s.file)), story.bed?.file].filter(Boolean).map((f) => path.basename(f)),
    );
    const footage = filesIn(footageDir).filter((f) => MEDIA.test(f) && !used.has(f));

    const entry = (dir, kind) => (name) => {
      const full = path.join(dir, name);
      return { path: path.relative(REPO, full).replaceAll("\\", "/"), name, size: sizeOf(full), kind };
    };
    const files = [...copies.map(entry(pub, "copy")), ...footage.map(entry(footageDir, "footage"))];
    if (files.length) groups.push({ reel: reel.title, key: reel.key, files });
  }
  return groups;
};

/** Send files to the Recycle Bin. Each path must be one the scan lists right now. */
export const recycle = (paths) =>
  new Promise((resolve, reject) => {
    const allowed = new Set(scanCleanup().flatMap((g) => g.files.map((f) => f.path)));
    const full = paths.filter((p) => allowed.has(p)).map((p) => path.join(REPO, p));
    if (!full.length) return resolve(0);
    recycleFiles(full).then(() => resolve(full.length), reject);
  });

/** The Windows Recycle Bin, through PowerShell. Paths go in on stdin so no quoting can go wrong. */
export const recycleFiles = (full) =>
  new Promise((resolve, reject) => {
    const script = "Add-Type -AssemblyName Microsoft.VisualBasic; $list = [Console]::In.ReadToEnd() | ConvertFrom-Json; "
      + "foreach ($p in @($list)) { if (Test-Path -LiteralPath $p) { [Microsoft.VisualBasic.FileIO.FileSystem]::DeleteFile($p, 'OnlyErrorDialogs', 'SendToRecycleBin') } }";
    const ps = spawn("powershell", ["-NoProfile", "-NonInteractive", "-Command", script], { windowsHide: true, stdio: ["pipe", "ignore", "pipe"] });
    let errors = "";
    ps.stderr.on("data", (chunk) => (errors += chunk));
    ps.on("error", reject);
    ps.on("close", (code) => (code ? reject(new Error(errors.trim().slice(0, 300) || "The Recycle Bin refused.")) : resolve()));
    ps.stdin.end(JSON.stringify(full));
  });
