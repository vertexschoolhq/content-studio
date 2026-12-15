import { loadFont } from "@remotion/fonts";
import { staticFile } from "remotion";
import { type FontChoice, LOOK } from "./look";

/** Loads a font file from public/fonts/ once. A font installed on this PC needs no loading. */
const loaded = new Set<string>();
const load = (f: FontChoice) => {
  if (!f.file || loaded.has(f.file)) return;
  loaded.add(f.file);
  loadFont({ family: f.family, url: staticFile(`fonts/${f.file}`), weight: String(f.weight) }).catch(() => {
    // A missing file falls back to the next font in the list below; the preview still plays.
  });
};
load(LOOK.fonts.caption);
load(LOOK.fonts.heading);

const stack = (f: FontChoice) => `"${f.family}", "Segoe UI", Arial, sans-serif`;
export const CAPTION_FONT = stack(LOOK.fonts.caption);
export const HEADING_FONT = stack(LOOK.fonts.heading);
