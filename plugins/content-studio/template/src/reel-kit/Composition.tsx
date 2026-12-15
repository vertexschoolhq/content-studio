import type React from "react";
import { Composition as RemotionComposition } from "remotion";
import { StudioSound } from "./StudioMix";

/**
 * Remotion's <Composition>, plus the sound set in Content Studio (StudioSound): the music on
 * its lane and the level of the reel's own audio. Register every reel, ad and clip through
 * this one, not through "remotion", so what the creator sets in the studio is in the preview and
 * in the render with no change to the reel. A composition he has not touched renders
 * exactly as before.
 */

// eslint-disable-next-line @typescript-eslint/no-explicit-any
type AnyComponent = React.ComponentType<any>;
/** One wrapper per component, so a re-render of the Root registers the same component again. */
const wrapped = new Map<AnyComponent, AnyComponent>();

const withMix = (Inner: AnyComponent): AnyComponent => {
  let Outer = wrapped.get(Inner);
  if (!Outer) {
    const Mixed: AnyComponent = (props) => (
      <StudioSound>
        <Inner {...props} />
      </StudioSound>
    );
    Mixed.displayName = `WithStudioMix(${Inner.displayName || Inner.name || "Reel"})`;
    Outer = Mixed;
    wrapped.set(Inner, Outer);
  }
  return Outer;
};

// eslint-disable-next-line @typescript-eslint/no-explicit-any
export const Composition = ((props: any) =>
  "component" in props && props.component ? (
    <RemotionComposition {...props} component={withMix(props.component)} />
  ) : (
    <RemotionComposition {...props} />
  )) as typeof RemotionComposition;
