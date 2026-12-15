// Word-level timings for a reel's VO, via whisper.cpp.
//
//   npm run transcribe -- <reel> [--model small] [--out <dir>]
//
// Reads public/<reel>/vo.mp3 (or the `vo` set in projects.mjs) and writes the raw
// whisper token list to public/<reel>/vo-words-raw.json: [{text, startMs, endMs}, ...].
// It is TIMING only - `npm run measure` snaps it onto the verbatim script.
import path from "path";
import fs from "fs";
import { execSync } from "child_process";
import {
  downloadWhisperModel,
  installWhisperCpp,
  transcribe,
  toCaptions,
} from "@remotion/install-whisper-cpp";
import { parseArgs, projectConfig, rel, root } from "./lib.mjs";

const { project, flags } = parseArgs(
  "npm run transcribe -- <reel> [--model small] [--out <dir>]",
);
const config = projectConfig(project);
const model = typeof flags.model === "string" ? flags.model : config.model;
const outDir =
  typeof flags.out === "string" ? path.resolve(flags.out) : config.publicDir;

if (!fs.existsSync(config.voPath)) {
  throw new Error(`No VO at ${rel(config.voPath)}`);
}

const to = path.join(root, "whisper.cpp");
await installWhisperCpp({ to, version: "1.5.5" });
await downloadWhisperModel({ model, folder: to });

// whisper.cpp only accepts 16kHz mono wav. -vn so a video file works as the source.
fs.mkdirSync(outDir, { recursive: true });
const wav = path.join(outDir, "vo-16k.wav");
execSync(`ffmpeg -i "${config.voPath}" -vn -ar 16000 -ac 1 "${wav}" -y`, {
  stdio: "ignore",
});

const whisperCppOutput = await transcribe({
  model,
  whisperPath: to,
  whisperCppVersion: "1.5.5",
  inputPath: wav,
  tokenLevelTimestamps: true,
});

const { captions } = toCaptions({ whisperCppOutput });
const out = path.join(outDir, config.rawFile);
fs.writeFileSync(out, JSON.stringify(captions, null, 2));
fs.rmSync(wav, { force: true });
console.log(`Wrote ${captions.length} tokens (${model}) to ${rel(out)}`);
