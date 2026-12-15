import "./index.css";
import { StarterReel } from "./starter/StarterReel";
import { Storyboard } from "./storyboard/Storyboard";

/**
 * Every video this workspace can render is registered here. A reel with its own graphics is a folder in src/
 * whose Reel.tsx exports a <Composition> (from src/reel-kit/Composition, so Content Studio's music lane plays in
 * it); import it and add it below, then `npm run render:reel -- <its id>`.
 */
export const RemotionRoot: React.FC = () => {
  return (
    <>
      {/* The plain reel every new workspace renders first. */}
      <StarterReel />
      {/* A reel drawn from a plan the pipeline writes (shots, timing, captions). */}
      <Storyboard />
    </>
  );
};
