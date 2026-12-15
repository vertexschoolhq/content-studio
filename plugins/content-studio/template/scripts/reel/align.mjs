// Paged caption alignment for the paid-ad reels (miniatures, adv-material,
// character-art). Organic reels don't need this - `npm run measure` aligns them.
//
//   npm run align -- <reel> [--out <file>]
//
//   public/<reel>/vo-words-raw.json  (npm run transcribe)
//   + the verbatim pages in the reel's beats.ts
//   -> public/<reel>/vo-words.json   [{from, to, words: [{text, fromMs, toMs}]}]
//
// The page boundaries in beats.ts are measured ground truth, so every word is clamped
// inside its own page's window - a highlight never outlives the page carrying it.
import path from "path";
import fs from "fs";
import {
  alignWindow,
  applyFolds,
  makeNormalize,
  mergeTokens,
  parseArgs,
  projectConfig,
  rel,
  root,
} from "./lib.mjs";

const { project, flags } = parseArgs("npm run align -- <reel> [--out <file>]");
const config = projectConfig(project);
const rules = config.align;
if (!rules?.pagesFrom) {
  throw new Error(
    `${project} has no paged captions in scripts/reel/projects.mjs - use "npm run measure -- ${project}"`,
  );
}

// --- read the verbatim pages straight out of beats.ts, the single source of truth ---
const beatsSource = fs.readFileSync(path.join(root, rules.pagesFrom), "utf8");
const PAGE_RE =
  /\{\s*from:\s*(\d+),\s*to:\s*(\d+),\s*text:\s*("(?:[^"\\]|\\.)*")\s*,?\s*\}/g;

const pages = [];
let match;
while ((match = PAGE_RE.exec(beatsSource)) !== null) {
  pages.push({
    from: Number(match[1]),
    to: Number(match[2]),
    text: JSON.parse(match[3]),
  });
}
if (pages.length !== rules.pageCount) {
  throw new Error(
    `Expected ${rules.pageCount} pages in ${rules.pagesFrom}, parsed ${pages.length}`,
  );
}

const whisperWords = applyFolds(
  mergeTokens(JSON.parse(fs.readFileSync(config.rawPath, "utf8"))),
  rules.folds,
);
const normalize = makeNormalize(rules.spoken);

const out = [];
let totalAnchored = 0;
let totalWords = 0;

for (const page of pages) {
  const startMs = (page.from / config.fps) * 1000;
  const endMs = (page.to / config.fps) * 1000;

  // Whisper words belonging to this page, by midpoint or (when whisper's boundaries
  // run contiguous and a word's end absorbs the next breath) by onset.
  const inPage = whisperWords.filter((w) => {
    const at = rules.inPage === "onset" ? w.startMs : (w.startMs + w.endMs) / 2;
    return at >= startMs && at < endMs;
  });

  // Non-whitespace tokens, in order. \n line breaks are layout, not words.
  const verbatim = page.text.split(/\s+/).filter((w) => w !== "");
  const { words, anchored } = alignWindow({
    verbatim,
    whisperWords: inPage,
    startMs,
    endMs,
    normalize,
  });

  totalAnchored += anchored.size;
  totalWords += words.length;
  out.push({ from: page.from, to: page.to, words });
  console.log(
    `page ${page.from}-${page.to}: ${words.length} words, ${anchored.size} anchored to whisper`,
  );
}

const outPath =
  typeof flags.out === "string"
    ? path.resolve(flags.out)
    : path.join(config.publicDir, "vo-words.json");
fs.writeFileSync(outPath, JSON.stringify(out, null, 2));
console.log(
  `Wrote ${rel(outPath)} - ${totalAnchored}/${totalWords} words anchored`,
);
