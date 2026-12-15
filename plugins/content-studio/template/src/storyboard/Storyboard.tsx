import { Audio } from "@remotion/media";
import {
  AbsoluteFill,
  CalculateMetadataFunction,
  interpolate,
  Img,
  OffthreadVideo,
  Sequence,
  staticFile,
  useCurrentFrame,
  useVideoConfig,
} from "remotion";
import { Composition } from "../reel-kit/Composition";
import { PropsSound, type PropsClip } from "../reel-kit/StudioMix";
import type { VoWord } from "../reel-kit/vo";
import { Caption } from "../style/Caption";
import { Card } from "../style/Card";
import { EndCard } from "../style/EndCard";
import { CAPTION_FONT, HEADING_FONT } from "../style/fonts";
import { FRAME, LOOK } from "../style/look";
import { Media } from "../style/Media";
import { TextCard } from "../style/TextCard";

/**
 * A reel drawn from a plan: the pipeline (tools/storyboard.py) writes public/<reel>/storyboard.json - the shots,
 * the voiceover's word timings, the captions, the call to action - and renders this composition with it.
 *
 * Everything you see comes from src/style/ (your look and your parts), so a reel made this way looks like you.
 * A reel that needs its own graphics graduates to src/<reel>/Reel.tsx, built from the same parts.
 */

export type StoryboardShot = {
  /** Path inside public/. Empty for a text card. */
  readonly src: string;
  readonly kind: "image" | "video" | "text" | "card" | "compare" | "stack" | "videocard" | "videofill" | "diagram";
  readonly from: number;
  readonly durationInFrames: number;
  /** Video only: frames skipped at the start of the file. */
  readonly trimStart?: number;
  /** Text card only: the line, *asterisks* around the part in your accent colour. */
  readonly text?: string;
  /** Card / compare: a label on the (first) card. */
  readonly label?: string;
  readonly src2?: string;
  readonly label2?: string;
  /** A credit line shown small at the bottom, e.g. "Name | Studio". */
  readonly credit?: string;
  readonly aspect?: number;
};

export type StoryboardBed = { readonly src: string; readonly trimStart: number };

export type StoryboardSound = {
  readonly vo?: number;
  readonly pops?: number;
  readonly music?: { readonly src: string; readonly volume: number; readonly trimStart?: number } | null;
  readonly sfx?: readonly { readonly src: string; readonly at: number; readonly volume: number }[];
  readonly clips?: readonly PropsClip[];
  readonly reel?: number;
};

export type HeadlineLine = { readonly at: number; readonly text: string; readonly keyAt?: number };
export type HeadlineFlip = { readonly at: number; readonly struck: string; readonly lead?: string };
export type KineticLine = {
  readonly from: number;
  readonly to: number;
  readonly words: readonly { readonly text: string; readonly from: number; readonly key: boolean }[];
};

export type StoryboardProps = {
  /** "fullframe": footage fills the frame. "window": footage in a box under a headline. */
  readonly look: "fullframe" | "window";
  readonly vo: string | null;
  readonly durationInFrames: number;
  readonly words: readonly VoWord[];
  readonly shots: readonly StoryboardShot[];
  /** Footage that runs under every card, so a still is never on an empty background. */
  readonly bed: StoryboardBed | null;
  readonly headline: readonly HeadlineLine[];
  readonly flip: HeadlineFlip | null;
  readonly keyword: string;
  readonly lead: string;
  readonly freebie: string;
  /** Frame the end card takes over. */
  readonly endAt: number;
  readonly endImage?: string;
  /** Text lines over the footage instead of word captions. */
  readonly lines?: readonly KineticLine[];
  readonly sound?: StoryboardSound;
};

const clamp = { extrapolateLeft: "clamp", extrapolateRight: "clamp" } as const;
/** Where footage sits in the "window" layout and where cards sit: the upper middle, clear of the captions. */
const BOX = { left: 90, top: 520, width: 900, height: 640 } as const;

const MusicBed: React.FC<{ music: NonNullable<StoryboardSound["music"]> }> = ({ music }) => {
  const { durationInFrames } = useVideoConfig();
  const fadeOut = Math.max(31, durationInFrames - 60);
  return (
    <Audio
      src={staticFile(music.src)}
      loop
      trimBefore={music.trimStart ?? 0}
      volume={(f) => music.volume * interpolate(f, [0, 30, fadeOut, durationInFrames], [0, 1, 1, 0], clamp)}
    />
  );
};

const Credit: React.FC<{ text: string }> = ({ text }) => (
  <div
    style={{
      position: "absolute",
      left: 60,
      right: 60,
      bottom: 110,
      textAlign: "center",
      fontFamily: HEADING_FONT,
      fontSize: 34,
      color: LOOK.colors.text,
      opacity: 0.85,
    }}
  >
    {text}
  </div>
);

const ShotView: React.FC<{ shot: StoryboardShot; full: boolean }> = ({ shot, full }) => {
  const half = { ...BOX, height: 560 };
  switch (shot.kind) {
    case "text":
      return <TextCard text={shot.text ?? ""} />;
    case "card":
    case "videocard":
    case "diagram":
      return (
        <Card {...BOX} label={shot.label}>
          <Media src={shot.src} trimStart={shot.trimStart} fit={shot.kind === "diagram" ? "contain" : "cover"} />
        </Card>
      );
    case "compare":
      return (
        <>
          <Card {...half} top={300} label={shot.label}>
            <Media src={shot.src} />
          </Card>
          <Sequence from={10} layout="none">
            <Card {...half} top={960} label={shot.label2}>
              <Media src={shot.src2 ?? ""} />
            </Card>
          </Sequence>
        </>
      );
    case "stack":
      return (
        <AbsoluteFill style={{ backgroundColor: LOOK.colors.background }}>
          <div style={{ position: "absolute", left: 0, top: 0, width: FRAME.width, height: FRAME.height / 2 }}>
            <Media src={shot.src} />
          </div>
          <div style={{ position: "absolute", left: 0, top: FRAME.height / 2, width: FRAME.width, height: FRAME.height / 2 }}>
            <Media src={shot.src2 ?? shot.src} />
          </div>
          {shot.credit ? <Credit text={shot.credit} /> : null}
        </AbsoluteFill>
      );
    case "videofill":
      return (
        <AbsoluteFill style={{ justifyContent: "center", alignItems: "center" }}>
          <div style={{ width: 960, height: Math.min(1500, 960 / Math.max(0.3, shot.aspect ?? 0.75)) }}>
            <Media src={shot.src} trimStart={shot.trimStart} fit="cover" />
          </div>
          {shot.credit ? <Credit text={shot.credit} /> : null}
        </AbsoluteFill>
      );
    default:
      return full ? (
        <AbsoluteFill>
          <Media src={shot.src} trimStart={shot.trimStart} />
          {shot.credit ? <Credit text={shot.credit} /> : null}
        </AbsoluteFill>
      ) : (
        <div style={{ position: "absolute", ...BOX, overflow: "hidden" }}>
          <Media src={shot.src} trimStart={shot.trimStart} />
        </div>
      );
  }
};

/** Headline for the "window" layout: the latest line that has landed, *asterisks* in the accent colour. */
const Headline: React.FC<{ lines: readonly HeadlineLine[] }> = ({ lines }) => {
  const frame = useCurrentFrame();
  const line = [...lines].reverse().find((l) => frame >= l.at);
  if (!line) return null;
  return (
    <div
      style={{
        position: "absolute",
        left: 70,
        right: 70,
        top: 230,
        textAlign: "center",
        fontFamily: HEADING_FONT,
        fontWeight: LOOK.fonts.heading.weight,
        fontSize: 76,
        lineHeight: 1.1,
        color: LOOK.colors.text,
      }}
    >
      {line.text.split("*").map((p, i) => (
        <span key={i} style={{ color: i % 2 === 1 ? LOOK.colors.accent : undefined }}>
          {p}
        </span>
      ))}
    </div>
  );
};

/** Text lines over footage: each line's words appear as they are spoken, key words in the accent colour. */
const Lines: React.FC<{ lines: readonly KineticLine[] }> = ({ lines }) => {
  const frame = useCurrentFrame();
  const line = lines.find((l) => frame >= l.from && frame < l.to);
  if (!line) return null;
  const { size, outline, position } = LOOK.captions;
  return (
    <div
      style={{
        position: "absolute",
        left: 70,
        right: 70,
        top: FRAME.height * position - size,
        textAlign: "center",
        fontFamily: CAPTION_FONT,
        fontWeight: LOOK.fonts.caption.weight,
        fontSize: size * 0.8,
        lineHeight: 1.15,
        color: LOOK.colors.text,
        WebkitTextStroke: outline ? `${outline}px ${LOOK.colors.outline}` : undefined,
        paintOrder: "stroke fill",
      }}
    >
      {line.words
        .filter((w) => frame >= w.from)
        .map((w, i) => (
          <span key={`${w.from}-${i}`} style={{ color: w.key ? LOOK.colors.accent : undefined }}>
            {w.text}{" "}
          </span>
        ))}
    </div>
  );
};

export const StoryboardVideo: React.FC<StoryboardProps> = ({
  look,
  vo,
  words,
  shots,
  bed,
  headline,
  keyword,
  lead,
  freebie,
  endAt,
  endImage,
  lines,
  sound,
}) => {
  const full = look !== "window";
  const until = Math.max(1, endAt);
  return (
    <PropsSound reel={sound?.reel} clips={sound?.clips}>
      <AbsoluteFill style={{ backgroundColor: LOOK.colors.background }}>
        {vo ? <Audio src={staticFile(vo)} volume={sound?.vo ?? 1} /> : null}
        {sound?.music ? <MusicBed music={sound.music} /> : null}
        {(sound?.sfx ?? []).map((s, i) => (
          <Sequence key={`${s.src}-${s.at}-${i}`} name="Sound effect" from={s.at} layout="none">
            <Audio src={staticFile(s.src)} volume={s.volume} />
          </Sequence>
        ))}

        {full && bed ? (
          <Sequence name="Footage bed" durationInFrames={until}>
            <OffthreadVideo
              muted
              src={staticFile(bed.src)}
              trimBefore={bed.trimStart}
              style={{ width: "100%", height: "100%", objectFit: "cover" }}
            />
          </Sequence>
        ) : null}

        {shots.map((shot, i) => {
          if (shot.from >= until) return null;
          const dur = Math.max(1, Math.min(shot.durationInFrames, until - shot.from));
          return (
            <Sequence key={`${shot.src}-${i}`} name={`Shot ${i + 1} (${shot.kind})`} from={shot.from} durationInFrames={dur}>
              <ShotView shot={shot} full={full} />
            </Sequence>
          );
        })}

        {full ? null : (
          <Sequence name="Headline" durationInFrames={until}>
            <Headline lines={headline} />
          </Sequence>
        )}

        <Sequence name="Captions" durationInFrames={until}>
          {lines && lines.length ? <Lines lines={lines} /> : <Caption words={words} />}
        </Sequence>

        <Sequence name="End card" from={until}>
          {endImage ? (
            <AbsoluteFill style={{ backgroundColor: LOOK.colors.background }}>
              <Img src={staticFile(endImage)} style={{ width: "100%", height: "100%", objectFit: "cover" }} />
            </AbsoluteFill>
          ) : (
            <EndCard lead={lead} keyword={keyword} freebie={freebie} />
          )}
        </Sequence>
      </AbsoluteFill>
    </PropsSound>
  );
};

const calculateMetadata: CalculateMetadataFunction<StoryboardProps> = ({ props }) => ({
  durationInFrames: Math.max(1, props.durationInFrames),
});

/** What the preview shows before a real reel passes its plan: the starter voice and text cards only. */
const DEFAULT_PROPS: StoryboardProps = {
  look: "fullframe",
  vo: "starter/vo.mp3",
  durationInFrames: 420,
  words: [],
  shots: [
    { src: "", kind: "text", from: 0, durationInFrames: 180, text: "A reel drawn from a *plan*" },
    { src: "", kind: "text", from: 180, durationInFrames: 180, text: "Your footage goes *here*" },
  ],
  bed: null,
  headline: [],
  flip: null,
  keyword: "",
  lead: "Follow",
  freebie: "",
  endAt: 360,
};

export const Storyboard: React.FC = () => (
  <Composition
    id="Storyboard"
    component={StoryboardVideo}
    durationInFrames={DEFAULT_PROPS.durationInFrames}
    fps={FRAME.fps}
    width={FRAME.width}
    height={FRAME.height}
    defaultProps={DEFAULT_PROPS}
    calculateMetadata={calculateMetadata}
  />
);
