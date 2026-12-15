import { AbsoluteFill, interpolate, useCurrentFrame } from "remotion";
import { HEADING_FONT } from "./fonts";
import { LOOK } from "./look";

/** A line on its own, on your background. *Asterisks* mark the part shown in your accent colour. */
export const TextCard: React.FC<{ text: string }> = ({ text }) => {
  const frame = useCurrentFrame();
  const opacity = interpolate(frame, [0, 8], [0, 1], { extrapolateLeft: "clamp", extrapolateRight: "clamp" });
  const parts = text.split("*");
  return (
    <AbsoluteFill
      style={{ backgroundColor: LOOK.colors.background, justifyContent: "center", alignItems: "center", padding: 90 }}
    >
      <div
        style={{
          opacity,
          textAlign: "center",
          fontFamily: HEADING_FONT,
          fontWeight: LOOK.fonts.heading.weight,
          fontSize: 84,
          lineHeight: 1.15,
          color: LOOK.colors.text,
        }}
      >
        {parts.map((p, i) => (
          <span key={i} style={{ color: i % 2 === 1 ? LOOK.colors.accent : undefined }}>
            {p}
          </span>
        ))}
      </div>
    </AbsoluteFill>
  );
};
