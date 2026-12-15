/**
 * YOUR LOOK. Every colour, font, caption and card setting your reels use comes from this one file.
 *
 * It starts plain on purpose: white captions, a standard font, simple cards. Nothing here is anyone else's
 * style. Onboarding fills it in from your own reels, and you can change it any time by telling Claude
 * ("bigger captions", "use my brand yellow", "my font is Montserrat") or with /content-studio:style.
 */

export type FontChoice = {
  /** The font's name, e.g. "Montserrat". */
  readonly family: string;
  /** 400 regular, 700 bold, 800-900 heavy. */
  readonly weight: number;
  /** A font file you put in public/fonts/ (e.g. "montserrat-black.ttf"), or null for a font installed on this PC. */
  readonly file: string | null;
};

export type Look = {
  readonly name: string;
  readonly colors: {
    /** Behind everything when no footage is on screen. */
    readonly background: string;
    /** Captions and text cards. */
    readonly text: string;
    /** Your one highlight colour: the spoken word, the marked part of a text card, label chips. */
    readonly accent: string;
    /** Text on top of the accent colour (label chips). */
    readonly onAccent: string;
    /** The edge drawn around captions so they read over any footage. */
    readonly outline: string;
    /** The frame around a picture shown as a card. */
    readonly cardBorder: string;
  };
  readonly fonts: { readonly caption: FontChoice; readonly heading: FontChoice };
  readonly captions: {
    /** Letter height in pixels on the 1080x1920 frame. */
    readonly size: number;
    readonly case: "upper" | "as-spoken";
    /** Outline thickness in pixels; 0 for none. */
    readonly outline: number;
    /** Where the captions sit, as a share of the frame's height from the top (0.5 = middle). */
    readonly position: number;
    /** 1 = one word at a time. 3-5 = a short phrase, the spoken word in the accent colour. */
    readonly wordsAtOnce: number;
    /**
     * Caption colours that take turns word by word (e.g. ["#FFFFFF", "#7CFC5A", "#FFE14D"]). Empty = every word in
     * the text colour.
     */
    readonly palette: readonly string[];
  };
  readonly cards: {
    readonly border: number;
    readonly radius: number;
    readonly shadow: boolean;
    /** How a card arrives. */
    readonly entrance: "pop" | "fade" | "cut";
  };
  /** Footage slowly zooms in by this much over a shot (1 = no movement). */
  readonly push: number;
};

export const LOOK: Look = {
  name: "starter",
  colors: {
    background: "#111111",
    text: "#FFFFFF",
    accent: "#FFFFFF",
    onAccent: "#111111",
    outline: "#000000",
    cardBorder: "#FFFFFF",
  },
  fonts: {
    caption: { family: "Arial", weight: 800, file: null },
    heading: { family: "Arial", weight: 800, file: null },
  },
  captions: { size: 92, case: "upper", outline: 10, position: 0.7, wordsAtOnce: 1, palette: [] },
  cards: { border: 6, radius: 0, shadow: true, entrance: "pop" },
  push: 1.06,
};

/** The reel's frame. Instagram reels: 1080x1920. */
export const FRAME = { width: 1080, height: 1920, fps: 60 } as const;
