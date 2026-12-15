import { Audio } from "@remotion/media";
import { AbsoluteFill, Sequence, staticFile } from "remotion";
import { Composition } from "../reel-kit/Composition";
import { Caption } from "../style/Caption";
import { Card } from "../style/Card";
import { CAPTION_FONT } from "../style/fonts";
import { FRAME, LOOK } from "../style/look";
import words from "./words.json";

/**
 * The starter reel: a computer voice, your captions and one card, all in your current look (src/style/look.ts).
 * Onboarding renders two seconds of it to prove this PC can make video, then again after it has built your
 * look, so you can see the difference. New reels are not copies of this: Claude builds each one from your parts
 * in src/style/.
 */
const TAIL = 30;
const DURATION = words[words.length - 1].to + TAIL;
/** The card arrives on "captions" and leaves after "placeholders". */
const at = (w: string) => words.find((x) => x.text.toLowerCase().replace(/[^a-z]/g, "") === w)?.from ?? 0;
const CARD_IN = at("captions");
const CARD_OUT = at("now") + 40;

const StarterVideo: React.FC = () => (
  <AbsoluteFill style={{ backgroundColor: LOOK.colors.background }}>
    <Audio src={staticFile("starter/vo.mp3")} />
    <Sequence name="Card" from={CARD_IN} durationInFrames={CARD_OUT - CARD_IN}>
      <Card left={140} top={420} width={800} height={600} label="Your footage">
        <AbsoluteFill
          style={{
            justifyContent: "center",
            alignItems: "center",
            fontFamily: CAPTION_FONT,
            fontSize: 44,
            color: LOOK.colors.text,
            opacity: 0.6,
          }}
        >
          your clip plays here
        </AbsoluteFill>
      </Card>
    </Sequence>
    <Caption words={words} />
  </AbsoluteFill>
);

export const StarterReel: React.FC = () => (
  <Composition
    id="StarterReel"
    component={StarterVideo}
    durationInFrames={DURATION}
    fps={FRAME.fps}
    width={FRAME.width}
    height={FRAME.height}
  />
);
