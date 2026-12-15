/**
 * The shape of a reel's vo.gen.ts (written by `npm run measure -- <reel>`), plus
 * lookups so beats are pinned to WORDS instead of hand-typed frame numbers:
 *
 *   const DIAGRAM_IN = cue(VO, "camera");        // first "camera"
 *   const AFTER_IN = cue(VO, "field", 2);        // second "field"
 *
 * A cue that matches nothing throws at render time, so a script edit that drops a
 * word breaks loudly instead of silently mistiming a beat.
 */
export type VoWord = {
  readonly text: string;
  /** First frame of the word. */
  readonly from: number;
  /** Frame the word ends on (exclusive). */
  readonly to: number;
  /** false = whisper heard it differently; timing interpolated from neighbours. */
  readonly anchored: boolean;
};

export type FrameRange = { readonly from: number; readonly to: number };

export type VoTiming = {
  readonly fps: number;
  readonly durationInFrames: number;
  readonly breaths: readonly FrameRange[];
  readonly words: readonly VoWord[];
};

const norm = (s: string) => s.toLowerCase().replace(/[^a-z0-9]/g, "");

/** Index into VO.words of the `nth` (1-based) word matching `word`, ignoring case and punctuation. */
export const wordIndex = (vo: VoTiming, word: string, nth = 1): number => {
  let seen = 0;
  const target = norm(word);
  const index = vo.words.findIndex(
    (w) => norm(w.text) === target && ++seen === nth,
  );
  if (index < 0) {
    throw new Error(`cue: "${word}" #${nth} is not in the VO script`);
  }
  return index;
};

/** First frame of the `nth` spoken `word`. */
export const cue = (vo: VoTiming, word: string, nth = 1): number =>
  vo.words[wordIndex(vo, word, nth)].from;

/** Last frame (exclusive) of the `nth` spoken `word`. */
export const cueEnd = (vo: VoTiming, word: string, nth = 1): number =>
  vo.words[wordIndex(vo, word, nth)].to;

/**
 * Start of the first breath after `frame` - where a beat that ends "after this
 * sentence" should cut. Falls back to the end of the VO.
 */
export const breathAfter = (vo: VoTiming, frame: number): number =>
  vo.breaths.find((b) => b.from >= frame)?.from ?? vo.durationInFrames;
