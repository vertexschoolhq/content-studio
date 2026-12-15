// Shared plumbing for scripts/reel/*. Every reel used to carry its own copy of this
// (transcribe-<reel>.mjs, align-<reel>.mjs); the per-reel differences now live in
// scripts/reel/projects.mjs and everything else is here.
import path from "path";
import fs from "fs";
import { execSync } from "child_process";
import { PROJECTS } from "./projects.mjs";

export const root = process.cwd();

/** `<project> --flag value --switch` -> { project, flags }. */
export const parseArgs = (usage) => {
  const [project, ...rest] = process.argv.slice(2);
  if (!project || project.startsWith("--")) {
    console.error(`Usage: ${usage}`);
    process.exit(1);
  }
  const flags = {};
  for (let i = 0; i < rest.length; i++) {
    if (!rest[i].startsWith("--")) continue;
    const key = rest[i].slice(2);
    const next = rest[i + 1];
    flags[key] =
      next !== undefined && !next.startsWith("--") ? rest[++i] : true;
  }
  return { project, flags };
};

/**
 * A reel's settings: the defaults below, overridden by its entry in projects.mjs.
 * New organic reels need no entry - they get public/<project>/vo.mp3, base.en, 60fps.
 */
export const projectConfig = (project) => {
  const config = {
    vo: "vo.mp3",
    model: "base.en",
    rawFile: "vo-words-raw.json",
    fps: 60,
    ...PROJECTS[project],
  };
  const publicDir = path.join(root, "public", project);
  if (!fs.existsSync(publicDir)) {
    throw new Error(
      `public/${project}/ does not exist - put the VO there first`,
    );
  }
  return {
    ...config,
    publicDir,
    srcDir: path.join(root, config.srcDir ?? path.join("src", project)),
    voPath: path.join(publicDir, config.vo),
    rawPath: path.join(publicDir, config.rawFile),
  };
};

/** Repo-relative path with forward slashes, for log lines. */
export const rel = (p) => path.relative(root, p).split(path.sep).join("/");

/* --- whisper words ------------------------------------------------------------- */

/**
 * Whisper returns sub-word tokens ("sculpt" "ing", "week" ","). A token that starts
 * with whitespace opens a new word; anything else is glued onto the previous one.
 */
export const mergeTokens = (rawTokens) => {
  const words = [];
  for (const token of rawTokens) {
    const startsWord = /^\s/.test(token.text) || words.length === 0;
    const text = token.text.trim();
    if (startsWord && text !== "") {
      words.push({ text, startMs: token.startMs, endMs: token.endMs });
      continue;
    }
    if (words.length === 0) {
      continue;
    }
    const last = words[words.length - 1];
    last.text += text;
    last.endMs = Math.max(last.endMs, token.endMs);
  }
  return words;
};

/**
 * Fold two-word whisper splits into the one token the script uses
 * ("triple" "A" -> "AAA", "game" "ready" -> "game-ready"). Applied in order.
 */
export const applyFolds = (words, folds = []) => {
  for (const fold of folds) {
    for (let k = words.length - 2; k >= 0; k--) {
      const a = words[k];
      const b = words[k + 1];
      if (fold.first.test(a.text) && fold.second.test(b.text)) {
        words.splice(k, 2, {
          text: fold.text,
          startMs: a.startMs,
          endMs: b.endMs,
        });
      }
    }
  }
  return words;
};

/** Script digits vs spoken words / whisper spellings: both sides map to one form. */
export const makeNormalize =
  (spoken = {}) =>
  (word) => {
    const plain = word.toLowerCase().replace(/[^a-z0-9]/g, "");
    return spoken[plain] ?? plain;
  };

/** Longest common subsequence over normalized words; returns [verbatimIdx, whisperIdx] pairs. */
const lcsAnchors = (a, b) => {
  const table = Array.from({ length: a.length + 1 }, () =>
    new Array(b.length + 1).fill(0),
  );
  for (let i = a.length - 1; i >= 0; i--) {
    for (let j = b.length - 1; j >= 0; j--) {
      table[i][j] =
        a[i] !== "" && a[i] === b[j]
          ? table[i + 1][j + 1] + 1
          : Math.max(table[i + 1][j], table[i][j + 1]);
    }
  }
  const anchors = [];
  let i = 0;
  let j = 0;
  while (i < a.length && j < b.length) {
    if (a[i] !== "" && a[i] === b[j]) {
      anchors.push([i, j]);
      i++;
      j++;
    } else if (table[i + 1][j] >= table[i][j + 1]) {
      i++;
    } else {
      j++;
    }
  }
  return anchors;
};

/**
 * Snap whisper TIMING onto VERBATIM script text inside one window [startMs, endMs).
 *
 * The script supplies the text and whisper supplies only the timing: whisper writes
 * what was SAID, and if it supplied the text the reel would quietly ship unapproved
 * copy. Words whisper agrees on are anchored; unanchored runs split the gap between
 * their neighbours in proportion to word length. Output is monotonic, clamped to the
 * window, and never zero-length.
 */
export const alignWindow = ({
  verbatim,
  whisperWords,
  startMs,
  endMs,
  normalize,
}) => {
  const anchors = lcsAnchors(
    verbatim.map((w) => normalize(w)),
    whisperWords.map((w) => normalize(w.text)),
  );
  const timings = new Array(verbatim.length).fill(null);
  for (const [vi, wi] of anchors) {
    timings[vi] = {
      fromMs: Math.max(startMs, whisperWords[wi].startMs),
      toMs: Math.min(
        endMs,
        Math.max(whisperWords[wi].endMs, whisperWords[wi].startMs + 1),
      ),
    };
  }
  const anchored = new Set(anchors.map(([vi]) => vi));

  let cursor = 0;
  while (cursor < timings.length) {
    if (timings[cursor] !== null) {
      cursor++;
      continue;
    }
    let end = cursor;
    while (end < timings.length && timings[end] === null) {
      end++;
    }
    const spanStart = cursor === 0 ? startMs : timings[cursor - 1].toMs;
    const spanEnd = end === timings.length ? endMs : timings[end].fromMs;
    const run = verbatim.slice(cursor, end);
    const weight = run.reduce((sum, w) => sum + Math.max(1, w.length), 0);
    let at = spanStart;
    for (let k = 0; k < run.length; k++) {
      const share =
        ((spanEnd - spanStart) * Math.max(1, run[k].length)) / weight;
      timings[cursor + k] = { fromMs: at, toMs: at + share };
      at += share;
    }
    cursor = end;
  }

  let previousEnd = startMs;
  const words = timings.map((t, index) => {
    const fromMs = Math.min(Math.max(t.fromMs, previousEnd), endMs);
    const toMs = Math.min(Math.max(t.toMs, fromMs + 1), endMs);
    previousEnd = toMs;
    return {
      text: verbatim[index],
      fromMs: Math.round(fromMs),
      toMs: Math.round(toMs),
    };
  });
  return { words, anchored };
};

/** Spread `run` (mutated) across [fromMs, toMs] in proportion to word length. */
const spread = (run, fromMs, toMs) => {
  const weight = run.reduce((sum, w) => sum + Math.max(1, w.text.length), 0);
  let at = fromMs;
  for (const w of run) {
    const share = ((toMs - fromMs) * Math.max(1, w.text.length)) / weight;
    w.fromMs = Math.round(at);
    w.toMs = Math.round(at + share);
    at += share;
  }
};

const MIN_WORD_MS = 60;
/** Further than this from whisper's time and the override is probably for an older VO. */
const MAX_OVERRIDE_SHIFT_MS = 1500;

/**
 * Checked word times that replace whisper's (projects.mjs align.onsets / align.ends:
 * ms, keyed by the normalized word, first occurrence). On some reads whisper's
 * segment times drift up to ~0.8s around pauses; the overrides come from cutting the
 * VO just before the word, re-transcribing the cut, and snapping to the energy onset.
 *
 * Neighbours a moved word now overlaps are re-spread by length between it and the
 * nearest word that still fits, so the karaoke stays monotonic.
 */
export const applyCheckedTimes = (words, align = {}, normalize) => {
  const out = words.map((w) => ({ ...w }));
  const indexOf = (key, kind, ms) => {
    const i = out.findIndex((w) => normalize(w.text) === normalize(key));
    if (i < 0) {
      throw new Error(`align.${kind}: "${key}" is not in the script`);
    }
    const was = kind === "ends" ? out[i].toMs : out[i].fromMs;
    if (Math.abs(was - ms) > MAX_OVERRIDE_SHIFT_MS) {
      throw new Error(
        `align.${kind}: "${key}" ${ms}ms is ${ms - was}ms from whisper - stale for this VO?`,
      );
    }
    return i;
  };

  for (const [key, ms] of Object.entries(align.onsets ?? {})) {
    const i = indexOf(key, "onsets", ms);
    const toMs = out[i].toMs;
    out[i].fromMs = ms;
    out[i].toMs = Math.max(toMs, ms + MIN_WORD_MS);

    let prev = i - 1;
    while (prev >= 0 && out[prev].toMs > ms - MIN_WORD_MS * (i - 1 - prev)) {
      prev--;
    }
    if (prev < i - 1) {
      spread(out.slice(prev + 1, i), prev >= 0 ? out[prev].toMs : 0, ms);
    }

    let next = i + 1;
    while (
      next < out.length &&
      out[next].fromMs < ms + MIN_WORD_MS * (next - i)
    ) {
      next++;
    }
    if (next > i + 1 || (next < out.length && out[i].toMs > out[next].fromMs)) {
      spread(out.slice(i, next), ms, next < out.length ? out[next].fromMs : toMs);
    }
  }

  for (const [key, ms] of Object.entries(align.ends ?? {})) {
    const i = indexOf(key, "ends", ms);
    out[i].toMs = Math.max(ms, out[i].fromMs + 1);
  }
  return out;
};

/* --- audio --------------------------------------------------------------------- */

export const durationSec = (file) =>
  Number(
    execSync(
      `ffprobe -v error -show_entries format=duration -of csv=p=0 "${file}"`,
    )
      .toString()
      .trim(),
  );

/** 20ms RMS windows of the file's audio, in dB. */
export const rmsEnvelope = (file) => {
  const SAMPLE_RATE = 44100;
  const WINDOW = Math.round(SAMPLE_RATE * 0.02);
  const pcm = execSync(
    `ffmpeg -v error -i "${file}" -vn -ac 1 -ar ${SAMPLE_RATE} -f f32le -`,
    { maxBuffer: 1 << 28 },
  );
  const samples = new Float32Array(
    pcm.buffer,
    pcm.byteOffset,
    pcm.byteLength / 4,
  );
  const rmsDb = [];
  for (let i = 0; i + WINDOW <= samples.length; i += WINDOW) {
    let sum = 0;
    for (let k = i; k < i + WINDOW; k++) sum += samples[k] * samples[k];
    rmsDb.push(10 * Math.log10(sum / WINDOW + 1e-12));
  }
  return rmsDb;
};

/** Runs of 20ms windows below `thresholdDb` lasting >= minMs, in seconds. */
export const lowWindows = (rmsDb, thresholdDb, minMs = 100) => {
  const out = [];
  let start = -1;
  rmsDb.forEach((db, i) => {
    if (db < thresholdDb && start < 0) start = i;
    if ((db >= thresholdDb || i === rmsDb.length - 1) && start >= 0) {
      const end = db >= thresholdDb ? i : i + 1;
      if ((end - start) * 20 >= minMs)
        out.push({ start: start * 0.02, end: end * 0.02 });
      start = -1;
    }
  });
  return out;
};
