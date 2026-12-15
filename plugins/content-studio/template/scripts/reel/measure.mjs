// The timing spine for a reel, measured from its VO. Run after `npm run transcribe`.
//
//   npm run measure -- <reel> [--threshold -30]
//
// Inputs
//   public/<reel>/vo.mp3              the VO (or `vo` in projects.mjs)
//   public/<reel>/vo-words-raw.json   whisper timing (npm run transcribe)
//   src/<reel>/script.txt             the VERBATIM approved script
//
// Output: src/<reel>/vo.gen.ts - every script word with its frame range, the VO
// length in frames, and the breaths (low-energy windows) a cut can land in. The
// composition imports it, so beats are looked up by word instead of hand-typed.
//
// The script supplies the TEXT and whisper only the TIMING. Words whisper heard
// differently are interpolated between their neighbours and marked anchored: false;
// if one of those carries a beat, add a `spoken` alias for it in projects.mjs.
//
// Paid-ad reels with a hand-tuned spine (projects.mjs `measure`) run their own
// script from scripts/legacy/ instead.
import path from "path";
import fs from "fs";
import { spawnSync } from "child_process";
import {
  alignWindow,
  applyCheckedTimes,
  applyFolds,
  durationSec,
  lowWindows,
  makeNormalize,
  mergeTokens,
  parseArgs,
  projectConfig,
  rel,
  rmsEnvelope,
  root,
} from "./lib.mjs";

const { project, flags } = parseArgs(
  "npm run measure -- <reel> [--threshold -30]",
);
const config = projectConfig(project);

if (config.measure) {
  const { status } = spawnSync(
    process.execPath,
    [path.join(root, config.measure)],
    { stdio: "inherit" },
  );
  process.exit(status ?? 1);
}

const { fps } = config;
const f = (ms) => Math.round((ms / 1000) * fps);

// --- 1. energy envelope -------------------------------------------------------------
const rmsDb = rmsEnvelope(config.voPath);
const seconds = durationSec(config.voPath);
const firstLoud = rmsDb.findIndex((db) => db > -60) * 0.02;
const lastLoud = rmsDb.findLastIndex((db) => db > -60) * 0.02 + 0.02;

// Breath threshold: 6 dB above the quietest tenth of the read, so it sits over a music
// bed or room tone but under consonant closures. A clean, gated VO bottoms out at the
// -50 clamp. Override with --threshold when the report shows missing or extra breaths.
const inRead = rmsDb
  .slice(Math.round(firstLoud / 0.02), Math.round(lastLoud / 0.02))
  .sort((a, b) => a - b);
const floorDb = inRead[Math.floor(inRead.length * 0.1)] ?? -60;
const thresholdDb =
  typeof flags.threshold === "string"
    ? Number(flags.threshold)
    : Math.round(Math.min(-24, Math.max(-50, floorDb + 6)));
const breaths = lowWindows(rmsDb, thresholdDb).filter(
  (w) => w.start > firstLoud && w.start < lastLoud,
);

// --- 2. words -----------------------------------------------------------------------
if (!fs.existsSync(config.rawPath)) {
  throw new Error(
    `No ${rel(config.rawPath)} - run "npm run transcribe -- ${project}" first`,
  );
}
const whisperWords = applyFolds(
  mergeTokens(JSON.parse(fs.readFileSync(config.rawPath, "utf8"))),
  config.align?.folds,
);

const scriptPath = path.join(config.srcDir, "script.txt");
const hasScript = fs.existsSync(scriptPath);
const words = hasScript
  ? (() => {
      const verbatim = fs
        .readFileSync(scriptPath, "utf8")
        .split(/\s+/)
        .filter((w) => w !== "");
      const normalize = makeNormalize(config.align?.spoken);
      const { words: whisperAligned, anchored } = alignWindow({
        verbatim,
        whisperWords,
        startMs: 0,
        endMs: seconds * 1000,
        normalize,
      });
      const aligned = applyCheckedTimes(
        whisperAligned,
        config.align,
        normalize,
      );
      return aligned.map((w, i) => ({
        text: w.text,
        from: f(w.fromMs),
        to: Math.max(f(w.fromMs) + 1, f(w.toMs)),
        anchored: anchored.has(i),
      }));
    })()
  : whisperWords.map((w) => ({
      text: w.text,
      from: f(w.startMs),
      to: Math.max(f(w.startMs) + 1, f(w.endMs)),
      anchored: true,
    }));

const durationInFrames = Math.ceil(seconds * fps);
const breathFrames = breaths.map((w) => ({
  from: f(w.start * 1000),
  to: f(w.end * 1000),
}));

// --- 3. report ----------------------------------------------------------------------
console.log(
  `VO ${rel(config.voPath)}: ${seconds.toFixed(3)}s = ${durationInFrames} frames @${fps}`,
);
console.log(
  `read ${firstLoud.toFixed(2)}s -> ${lastLoud.toFixed(2)}s, floor ${floorDb.toFixed(1)} dB, breath threshold ${thresholdDb} dB`,
);
console.log(
  `\nbreaths (>= 100ms below ${thresholdDb} dB), frames:\n  ` +
    (breathFrames.map((b) => `${b.from}-${b.to}`).join("  ") || "none"),
);
console.log(`\nwords (~ = not heard by whisper, interpolated):`);
words.forEach((w, i) =>
  console.log(
    `  ${String(i).padStart(3)}  f${String(w.from).padStart(5)}-${String(w.to).padEnd(5)} ${w.anchored ? " " : "~"} ${w.text}`,
  ),
);
const guessed = words.filter((w) => !w.anchored).length;
console.log(`\n${words.length - guessed}/${words.length} words anchored`);

if (!hasScript) {
  console.log(
    `\nNo ${rel(scriptPath)}, so the words above are whisper's text and nothing was written.`,
  );
  process.exit(0);
}

// --- 4. vo.gen.ts -------------------------------------------------------------------
const lines = [
  `// GENERATED by \`npm run measure -- ${project}\`. Do not edit - change`,
  `// src/${project}/script.txt or the VO and re-run it.`,
  `// Text is verbatim from script.txt; timing is whisper's (${config.model}), in frames @${fps}.`,
  `// anchored: false = whisper heard that word differently, so its timing is interpolated.`,
  "",
  "export const VO = {",
  `  fps: ${fps},`,
  `  /** Last frame of the VO file; add the silent tail on top. */`,
  `  durationInFrames: ${durationInFrames},`,
  `  /** Low-energy windows below ${thresholdDb} dB - where cuts should land. */`,
  "  breaths: [",
  ...breathFrames.map((b) => `    { from: ${b.from}, to: ${b.to} },`),
  "  ],",
  "  words: [",
  ...words.map(
    (w) =>
      `    { text: ${JSON.stringify(w.text)}, from: ${w.from}, to: ${w.to}, anchored: ${w.anchored} },`,
  ),
  "  ],",
  "};",
  "",
];
const outPath = path.join(config.srcDir, "vo.gen.ts");
if (!fs.existsSync(config.srcDir)) {
  throw new Error(
    `No src/${project}/ - make the reel's folder first (/content-studio:new-reel does this)`,
  );
}
fs.writeFileSync(outPath, lines.join("\n"));
console.log(`Wrote ${rel(outPath)}`);
