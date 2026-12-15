import { AbsoluteFill } from "remotion";
import { CAPTION_FONT, HEADING_FONT } from "./fonts";
import { LOOK } from "./look";

/**
 * The last seconds: "Comment KEYWORD" (or "Follow"), with an optional line about what they get.
 * `backdrop` (0-1, default 1 = solid) lets footage underneath show through your background colour.
 */
export const EndCard: React.FC<{ lead: string; keyword: string; freebie?: string; backdrop?: number }> = ({
  lead,
  keyword,
  freebie,
  backdrop = 1,
}) => (
  <AbsoluteFill
    style={{
      backgroundColor:
        backdrop >= 1
          ? LOOK.colors.background
          : `color-mix(in srgb, ${LOOK.colors.background} ${Math.round(Math.max(0, backdrop) * 100)}%, transparent)`,
      justifyContent: "center",
      alignItems: "center",
      gap: 28,
      // a keyword too long for one line wraps centred inside the safe area (x 80-1000), not off the left edge
      textAlign: "center",
      paddingLeft: 80,
      paddingRight: 80,
    }}
  >
    <div style={{ fontFamily: HEADING_FONT, fontWeight: LOOK.fonts.heading.weight, fontSize: 70, color: LOOK.colors.text }}>
      {lead}
    </div>
    {keyword ? (
      <div
        style={{
          fontFamily: HEADING_FONT,
          fontWeight: LOOK.fonts.heading.weight,
          fontSize: 130,
          color: LOOK.colors.accent,
          textTransform: "uppercase",
        }}
      >
        {keyword}
      </div>
    ) : null}
    {freebie ? (
      <div style={{ fontFamily: CAPTION_FONT, fontSize: 46, color: LOOK.colors.text, opacity: 0.8 }}>{freebie}</div>
    ) : null}
  </AbsoluteFill>
);
