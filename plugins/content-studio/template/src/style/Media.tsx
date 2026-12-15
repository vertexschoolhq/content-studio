import { Img, interpolate, OffthreadVideo, staticFile, useCurrentFrame, useVideoConfig } from "remotion";
import { LOOK } from "./look";

const isVideo = (src: string) => /\.(mp4|mov|webm|m4v)$/i.test(src);

/**
 * A picture or clip from public/, filling its box ("cover") or shown whole ("contain"), with your slow push-in
 * (LOOK.push) over the length of the shot.
 */
export const Media: React.FC<{ src: string; fit?: "cover" | "contain"; trimStart?: number; muted?: boolean }> = ({
  src,
  fit = "cover",
  trimStart = 0,
  muted = true,
}) => {
  const frame = useCurrentFrame();
  const { durationInFrames } = useVideoConfig();
  const scale = interpolate(frame, [0, Math.max(1, durationInFrames)], [1, LOOK.push], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });
  const style: React.CSSProperties = { width: "100%", height: "100%", objectFit: fit, transform: `scale(${scale})` };
  if (!src) return null;
  return isVideo(src) ? (
    <OffthreadVideo src={staticFile(src)} trimBefore={trimStart} muted={muted} style={style} />
  ) : (
    <Img src={staticFile(src)} style={style} />
  );
};
