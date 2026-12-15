import { AbsoluteFill, useCurrentFrame } from "remotion";
import type { VoWord } from "../reel-kit/vo";
import { CAPTION_FONT } from "./fonts";
import { FRAME, LOOK } from "./look";

type Word = Pick<VoWord, "text" | "from" | "to">;

const clean = (t: string) => {
  const s = t.replace(/[^\w'’-]/g, "");
  return LOOK.captions.case === "upper" ? s.toUpperCase() : s;
};

/** A word's colour: the accent while it is spoken inside a phrase, else your caption palette in turn, else the text colour. */
const wordColour = (index: number, spokenInPhrase: boolean): string | undefined => {
  if (spokenInPhrase) return LOOK.colors.accent;
  const { palette } = LOOK.captions;
  return palette.length ? palette[index % palette.length] : undefined;
};

/**
 * The spoken words as captions, in your look: one word at a time, or a short phrase with the spoken word in your
 * accent colour (LOOK.captions.wordsAtOnce). Nothing shows between words that are far apart.
 */
export const Caption: React.FC<{ words: readonly Word[] }> = ({ words }) => {
  const frame = useCurrentFrame();
  const at = words.findIndex((w) => frame >= w.from && frame < w.to);
  if (at < 0) return null;
  const n = Math.max(1, LOOK.captions.wordsAtOnce);
  const start = Math.floor(at / n) * n;
  const group = words.slice(start, start + n);
  const { size, outline, position } = LOOK.captions;
  return (
    <AbsoluteFill style={{ pointerEvents: "none" }}>
      <div
        style={{
          position: "absolute",
          left: 60,
          right: 60,
          top: FRAME.height * position - size / 2,
          textAlign: "center",
          fontFamily: CAPTION_FONT,
          fontWeight: LOOK.fonts.caption.weight,
          fontSize: size,
          lineHeight: 1.1,
          color: LOOK.colors.text,
          WebkitTextStroke: outline ? `${outline}px ${LOOK.colors.outline}` : undefined,
          paintOrder: "stroke fill",
        }}
      >
        {group.map((w, i) => (
          <span key={`${w.from}-${i}`} style={{ color: wordColour(start + i, n > 1 && start + i === at) }}>
            {clean(w.text)}
            {i < group.length - 1 ? " " : ""}
          </span>
        ))}
      </div>
    </AbsoluteFill>
  );
};
