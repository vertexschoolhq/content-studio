// Content Studio's Sound panel: voiceover / pop levels, a music bed and sound effects for a Reel
// Generator reel, plus the sound library (studio/sounds) that uploads and ElevenLabs effects go into.
// Settings live in <Reel>/footage/sound.json. Saving also patches the staged reel so the open
// preview plays the change at once; Content Studio's storyboard.sound_props() does the same
// mapping at render time, so keep the two in step.
//
// The music timeline (clips placed under the reel's timeline) works on every reel:
//   a Content Studio reel keeps its clips in the same sound.json ("clips")
//   any other composition keeps them in src/reel-kit/studio-mix.json, keyed by composition id,
//   with the sound files copied to public/studio-mix/ so a render finds them
// src/reel-kit/StudioMix.tsx plays them, in the preview and in every render.
import { execFileSync } from "node:child_process";
import crypto from "node:crypto";
import fs from "node:fs";
import path from "node:path";
import { recycleFiles } from "./cleanup.mjs";
import { REPO, envValue, readJson, storyReels } from "./lib.mjs";

export const SOUNDS = path.join(REPO, "studio", "sounds");
const AUDIO = /\.(mp3|wav|m4a|aac|ogg|flac)$/i;
const FPS = 60;
const KEY_RE = /^[A-Za-z0-9_-]+$/;
const CODE_MIX = path.join(REPO, "src", "reel-kit", "studio-mix.json");
const CODE_STAGED = path.join(REPO, "public", "studio-mix");
const safeName = (name) => path.basename(String(name || "")).replace(/[^A-Za-z0-9._ -]/g, "_").slice(0, 90);
const vol = (v, fallback) => (Number.isFinite(v) ? Math.round(Math.min(2, Math.max(0, v)) * 1000) / 1000 : fallback);
const reelOf = (key) => {
  const reel = storyReels().find((r) => r.key === key);
  if (!reel) throw new Error("Sound settings are for Content Studio reels.");
  return reel;
};
const soundFile = (reel) => path.join(REPO, reel.title, "footage", "sound.json");

export const library = () => {
  if (!fs.existsSync(SOUNDS)) return [];
  return fs.readdirSync(SOUNDS)
    .filter((f) => AUDIO.test(f))
    .map((file) => {
      const stat = fs.statSync(path.join(SOUNDS, file));
      return { file, size: stat.size, at: stat.mtimeMs };
    })
    .sort((a, b) => b.at - a.at);
};

const whole = (v, lo, hi, fallback) => (Number.isFinite(Number(v)) ? Math.min(hi, Math.max(lo, Math.round(Number(v)))) : fallback);

/** Clips on the music timeline. `at`, `len` and the fades are reel frames; `in` is seconds into the file. */
const cleanClips = (list) => {
  const ids = new Set();
  return (Array.isArray(list) ? list : [])
    .filter((c) => c?.file)
    .slice(0, 80)
    .map((c, i) => {
      let id = String(c.id || "").replace(/[^A-Za-z0-9_-]/g, "").slice(0, 24) || `c${i + 1}`;
      while (ids.has(id)) id = `${id}x`;
      ids.add(id);
      return {
        id,
        file: safeName(c.file),
        at: whole(c.at, 0, 1e7, 0),
        in: Math.round(Math.max(0, Number(c.in) || 0) * 1000) / 1000,
        len: whole(c.len, 1, 1e7, 1),
        volume: vol(Number(c.volume), 0.1),
        fadeIn: whole(c.fadeIn, 0, 1e6, 0),
        fadeOut: whole(c.fadeOut, 0, 1e6, 0),
      };
    })
    .sort((a, b) => a.at - b.at);
};

const clean = (s) => ({
  vo: vol(s?.vo, 1),
  pops: vol(s?.pops, 1),
  music: s?.music?.file
    ? { file: safeName(s.music.file), volume: vol(s.music.volume, 0.1), in: Math.max(0, Number(s.music.in) || 0) }
    : null,
  sfx: (Array.isArray(s?.sfx) ? s.sfx : [])
    .filter((x) => x?.file)
    .slice(0, 100)
    .map((x) => ({ file: safeName(x.file), at: Math.max(0, Math.round(Number(x.at) || 0)), volume: vol(x.volume, 1) }))
    .sort((a, b) => a.at - b.at),
  clips: cleanClips(s?.clips),
  // The level of the reel's own audio, set beside the music lane (the clips are not touched by it).
  reel: vol(Number(s?.reel ?? 1), 1),
});

export const loadSound = (key) => clean(readJson(soundFile(reelOf(key))));

/** Copy a library sound beside the staged footage (snd_ keeps it clear of vo.mp3) and return its public path. */
const stage = (reel, file) => {
  const src = path.join(SOUNDS, file);
  if (!fs.existsSync(src)) return null;
  const dst = path.join(REPO, "public", reel.key, `snd_${file}`);
  const from = fs.statSync(src);
  const to = fs.existsSync(dst) ? fs.statSync(dst) : null;
  if (!to || to.size !== from.size || to.mtimeMs < from.mtimeMs) fs.copyFileSync(src, dst);
  return `${reel.key}/snd_${file}`;
};

/** Write a Content Studio reel's sound settings, and the same into its staged props. */
const writeSound = (reel, sound) => {
  fs.writeFileSync(soundFile(reel), JSON.stringify(sound, null, 1));
  const propsFile = path.join(REPO, "public", reel.key, "storyboard.json");
  const props = readJson(propsFile);
  if (props) {
    const music = sound.music ? stage(reel, sound.music.file) : null;
    props.sound = {
      vo: sound.vo,
      pops: sound.pops,
      music: music ? { src: music, volume: sound.music.volume, trimStart: Math.floor(sound.music.in * FPS) } : null,
      sfx: sound.sfx.map((x) => ({ src: stage(reel, x.file), at: x.at, volume: x.volume })).filter((x) => x.src),
      clips: sound.clips.map(({ id: _id, file, ...timing }) => ({ src: stage(reel, file), ...timing })).filter((x) => x.src),
      reel: sound.reel,
    };
    fs.writeFileSync(propsFile, JSON.stringify(props));
  }
  return sound;
};

/** The Sound panel's save: levels, bed and effects. The timeline's clips are saved by saveMix and kept as they are. */
export const saveSound = (key, input) => {
  const reel = reelOf(key);
  const { clips, reel: level } = clean(readJson(soundFile(reel)));
  return writeSound(reel, { ...clean(input), clips, reel: level });
};

// --------------------------------------------------------- music timeline ---

const codeMixes = () => {
  const all = readJson(CODE_MIX);
  return all && typeof all === "object" && !Array.isArray(all) ? all : {};
};

/** Copy a code reel's sounds to public/studio-mix/, where its render looks for them. */
/** One code reel's entry: its clips and the level of the reel's own audio. (The first entries were a bare list of clips.) */
const codeMix = (entry) => ({
  reel: vol(Number((Array.isArray(entry) ? 1 : entry?.reel) ?? 1), 1),
  clips: cleanClips(Array.isArray(entry) ? entry : entry?.clips),
});

export const stageMix = (key) => {
  for (const clip of codeMix(codeMixes()[key]).clips) {
    const src = path.join(SOUNDS, clip.file);
    const dst = path.join(CODE_STAGED, clip.file);
    if (!fs.existsSync(src)) continue;
    const from = fs.statSync(src);
    const to = fs.existsSync(dst) ? fs.statSync(dst) : null;
    if (to && to.size === from.size && to.mtimeMs >= from.mtimeMs) continue;
    fs.mkdirSync(CODE_STAGED, { recursive: true });
    fs.copyFileSync(src, dst);
  }
};

export const loadMix = (key) => {
  const reel = storyReels().find((r) => r.key === key);
  if (reel) {
    const sound = clean(readJson(soundFile(reel)));
    return { reel: sound.reel, clips: sound.clips };
  }
  return codeMix(KEY_RE.test(key) ? codeMixes()[key] : null);
};

export const saveMix = (key, input) => {
  const mix = codeMix(input);
  const reel = storyReels().find((r) => r.key === key);
  if (reel) {
    const sound = writeSound(reel, { ...clean(readJson(soundFile(reel))), ...mix });
    return { reel: sound.reel, clips: sound.clips };
  }
  if (!KEY_RE.test(key)) throw new Error(`Unknown reel: ${key}`);
  const all = codeMixes();
  if (mix.clips.length || mix.reel !== 1) all[key] = mix;
  else delete all[key];
  const sorted = Object.fromEntries(Object.keys(all).sort().map((k) => [k, all[k]]));
  const tmp = `${CODE_MIX}.tmp`;
  fs.writeFileSync(tmp, JSON.stringify(sorted, null, 1) + "\n");
  fs.renameSync(tmp, CODE_MIX);
  stageMix(key);
  // Staged copies no code reel plays any more (the originals stay in the library).
  const playing = new Set(Object.values(sorted).flatMap((entry) => codeMix(entry).clips.map((c) => c.file)));
  if (fs.existsSync(CODE_STAGED)) {
    for (const file of fs.readdirSync(CODE_STAGED)) {
      if (AUDIO.test(file) && !playing.has(file)) fs.rmSync(path.join(CODE_STAGED, file), { force: true });
    }
  }
  return mix;
};

export const saveUpload = (name, data) => {
  const file = safeName(name);
  if (!AUDIO.test(file)) throw new Error("That isn't a sound file (mp3, wav, m4a, aac, ogg or flac).");
  fs.mkdirSync(SOUNDS, { recursive: true });
  fs.writeFileSync(path.join(SOUNDS, file), data);
  return file;
};

/** Take a sound out of the library (to the Recycle Bin), unless a reel still plays it. */
export const removeSound = async (name) => {
  const file = safeName(name);
  for (const reel of storyReels()) {
    const s = clean(readJson(soundFile(reel)));
    if (s.music?.file === file || s.sfx.some((x) => x.file === file) || s.clips.some((x) => x.file === file)) {
      throw new Error(`${reel.title} still uses that sound. Take it off the reel first.`);
    }
  }
  for (const [id, entry] of Object.entries(codeMixes())) {
    if (codeMix(entry).clips.some((x) => x.file === file)) throw new Error(`${id} still uses that sound. Take it off the reel first.`);
  }
  const full = path.join(SOUNDS, file);
  if (fs.existsSync(full)) await recycleFiles([full]);
};

// ------------------------------------------------------------ ElevenLabs ---

/** the creator's own key: the ELEVENLABS_API_KEY Windows user variable, as his voiceover tool reads it, or the same
 *  name in <project>/tools/.env (where a creator's workspace keeps it). Never sent to the page. */
const elevenKey = () => {
  if (process.env.ELEVENLABS_API_KEY) return process.env.ELEVENLABS_API_KEY;
  let key = "";
  try {
    const out = execFileSync("reg", ["query", "HKCU\\Environment", "/v", "ELEVENLABS_API_KEY"], { encoding: "utf8", windowsHide: true, stdio: ["ignore", "pipe", "ignore"] });
    key = /REG_(?:EXPAND_)?SZ\s+(\S.*)/.exec(out)?.[1].trim() ?? "";
  } catch {
    key = "";
  }
  if (key) return key;
  try {
    return envValue(fs.readFileSync(path.join(REPO, "tools", ".env"), "utf8"), "ELEVENLABS_API_KEY");
  } catch {
    return "";
  }
};
export const hasElevenKey = () => Boolean(elevenKey());

/** Text -> a sound effect in the library. `seconds` 0 lets ElevenLabs pick the length. */
export const generateSfx = async ({ text, seconds }) => {
  const prompt = String(text || "").trim().slice(0, 450);
  if (!prompt) throw new Error("Describe the sound first.");
  const key = elevenKey();
  if (!key) throw new Error("No ElevenLabs key on this computer (the ELEVENLABS_API_KEY Windows variable).");
  const ask = async (model) => {
    const body = { text: prompt, model_id: model, prompt_influence: 0.3 };
    if (Number(seconds) > 0) body.duration_seconds = Math.min(30, Math.max(0.5, Number(seconds)));
    return fetch("https://api.elevenlabs.io/v1/sound-generation?output_format=mp3_44100_128", {
      method: "POST",
      headers: { "xi-api-key": key, "Content-Type": "application/json", Accept: "audio/mpeg" },
      body: JSON.stringify(body),
    });
  };
  let res = await ask("eleven_text_to_sound_v3");
  if (res.status === 400 || res.status === 422) res = await ask("eleven_text_to_sound_v2"); // accounts without v3 yet
  if (!res.ok) {
    const detail = await res.text();
    let message = detail.slice(0, 200);
    try {
      const parsed = JSON.parse(detail).detail;
      message = String(parsed?.message || parsed || message).slice(0, 200);
    } catch {
      // not JSON: keep the text
    }
    throw new Error(`ElevenLabs didn't make the sound (${res.status}): ${message}`);
  }
  const data = Buffer.from(await res.arrayBuffer());
  const slug = prompt.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "").slice(0, 40) || "sound";
  const file = `sfx_${slug}_${crypto.createHash("sha1").update(data).digest("hex").slice(0, 4)}.mp3`;
  fs.mkdirSync(SOUNDS, { recursive: true });
  fs.writeFileSync(path.join(SOUNDS, file), data);
  return file;
};
