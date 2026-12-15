import { interpolate, spring, useCurrentFrame, useVideoConfig } from "remotion";
import { CAPTION_FONT } from "./fonts";
import { LOOK } from "./look";

const clamp = { extrapolateLeft: "clamp", extrapolateRight: "clamp" } as const;

/**
 * A picture or clip shown as a card: your border, corners and shadow, arriving your way (LOOK.cards.entrance).
 * Place it with left/top/width/height on the 1080x1920 frame. An optional label sits on the top-left corner.
 */
export const Card: React.FC<{
  left: number;
  top: number;
  width: number;
  height: number;
  label?: string;
  children: React.ReactNode;
}> = ({ left, top, width, height, label, children }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const { border, radius, shadow, entrance } = LOOK.cards;
  const scale = entrance === "pop" ? spring({ frame, fps, config: { damping: 14, stiffness: 180 } }) : 1;
  const opacity = entrance === "fade" ? interpolate(frame, [0, 10], [0, 1], clamp) : 1;
  return (
    <div style={{ position: "absolute", left, top, width, height, transform: `scale(${scale})`, opacity }}>
      <div
        style={{
          position: "absolute",
          inset: 0,
          border: border ? `${border}px solid ${LOOK.colors.cardBorder}` : undefined,
          borderRadius: radius,
          overflow: "hidden",
          boxSizing: "border-box",
          boxShadow: shadow ? "0 12px 32px rgba(0,0,0,0.45)" : undefined,
          backgroundColor: LOOK.colors.background,
        }}
      >
        {children}
      </div>
      {label ? (
        <div
          style={{
            position: "absolute",
            left: 0,
            top: -46,
            padding: "6px 14px",
            backgroundColor: LOOK.colors.accent,
            color: LOOK.colors.onAccent,
            fontFamily: CAPTION_FONT,
            fontWeight: LOOK.fonts.caption.weight,
            fontSize: 30,
            textTransform: "uppercase",
            borderRadius: Math.min(radius, 10),
          }}
        >
          {label}
        </div>
      ) : null}
    </div>
  );
};
