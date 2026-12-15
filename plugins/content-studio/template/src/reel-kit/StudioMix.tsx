import { Audio } from "@remotion/media";
import { createContext, useCallback, useContext, useEffect, useMemo } from "react";
import { Internals, Sequence, staticFile, useVideoConfig } from "remotion";
import type { TRenderAsset } from "remotion";
import stored from "./studio-mix.json";

/**
 * The sound the creator sets on Content Studio's music lane, played by the reel itself so the
 * live preview and every render (the studio's, the Autopilot's, the command line's)
 * carry the same mix: music clips placed under the timeline, and one level for the
 * reel's own audio (voiceover, pops, effects, footage).
 *
 * Where a reel's mix comes from:
 *   in Content Studio      the page hands it over live (LiveMix), so a drag is heard at once
 *   a code reel, render ./studio-mix.json, keyed by composition id (the studio writes it and
 *                       copies the sound files to public/studio-mix/)
 *   a Content Studio    the reel's props (sound.clips and sound.reel, from
 *   reel, render        <Reel>/footage/sound.json)
 *
 * Every composition registered through reel-kit's Composition gets this (StudioSound);
 * nothing to add in the reel's own code.
 */

/** One piece of audio on the timeline. `at`, `len` and the fades are reel frames; `in` is seconds into the file. */
export type MixTiming = {
  readonly at: number;
  readonly in: number;
  readonly len: number;
  /** 1 = the file as it is. Music under a voiceover sits near 0.1 (20 dB down). */
  readonly volume: number;
  readonly fadeIn: number;
  readonly fadeOut: number;
};
/** As saved for a code reel: the file is in the studio's sound library. */
export type StoredClip = MixTiming & { readonly id: string; readonly file: string };
/** As handed to a Content Studio reel: a path inside public/. */
export type PropsClip = MixTiming & { readonly src: string };
type PlayClip = MixTiming & { readonly id?: string; readonly url: string };
/** A code reel's entry in studio-mix.json. `reel` is the level of the reel's own audio, 1 = as mixed. */
type StoredMix = { readonly reel?: number; readonly clips?: readonly StoredClip[] };

/** Set by Content Studio around its player. `seen` tells the page this reel's code plays the mix. */
export const LiveMix = createContext<{
  readonly reel: number;
  readonly clips: readonly PlayClip[];
  readonly seen: () => void;
} | null>(null);

const level = (f: number, c: MixTiming) =>
  c.volume * Math.max(0, Math.min(1, c.fadeIn > 0 ? f / c.fadeIn : 1, c.fadeOut > 0 ? (c.len - f) / c.fadeOut : 1));

const Clips: React.FC<{ clips: readonly PlayClip[] }> = ({ clips }) => {
  const { fps } = useVideoConfig();
  return (
    <>
      {clips.map((c, i) => (
        <Sequence key={c.id ?? `${c.url}-${i}`} name="Studio music" from={c.at} durationInFrames={Math.max(1, c.len)} layout="none">
          <Audio src={c.url} trimBefore={Math.max(0, Math.round(c.in * fps))} volume={(f) => level(f, c)} />
        </Sequence>
      ))}
    </>
  );
};

/** What a render collects for one frame of sound, turned up or down. */
const scaled = (asset: TRenderAsset, gain: number): TRenderAsset => {
  if (asset.type === "audio" || asset.type === "video") return { ...asset, volume: asset.volume * gain };
  if (asset.type === "inline-audio") {
    // 16-bit samples, as @remotion/media hands them over
    const audio = Array.from(asset.audio, (v) => Math.max(-32768, Math.min(32767, v * gain)));
    return { ...asset, audio: asset.audio instanceof Int16Array ? Int16Array.from(audio) : audio };
  }
  return asset;
};

/**
 * Turns every sound inside it up or down by `gain`, whichever component plays it.
 * Remotion has no such wrapper, so this stands in the two places all audio passes:
 * the preview's media volume, and the assets a render collects per frame.
 */
const Gain: React.FC<{ gain: number; children: React.ReactNode }> = ({ gain, children }) => {
  const media = useContext(Internals.MediaVolumeContext);
  const assets = useContext(Internals.RenderAssetManager);
  const mediaValue = useMemo(() => ({ ...media, mediaVolume: media.mediaVolume * gain }), [media, gain]);
  // The function must keep its identity while the list of assets grows: every audio tag
  // re-registers when it changes, which would loop.
  const { registerRenderAsset, unregisterRenderAsset, renderAssets } = assets;
  const register = useCallback((asset: TRenderAsset) => registerRenderAsset(scaled(asset, gain)), [registerRenderAsset, gain]);
  const assetsValue = useMemo(
    () => ({ registerRenderAsset: gain === 1 ? registerRenderAsset : register, unregisterRenderAsset, renderAssets }),
    [gain, register, registerRenderAsset, unregisterRenderAsset, renderAssets],
  );
  return (
    <Internals.MediaVolumeContext.Provider value={mediaValue}>
      <Internals.RenderAssetManager.Provider value={assetsValue}>{children}</Internals.RenderAssetManager.Provider>
    </Internals.MediaVolumeContext.Provider>
  );
};

const gainOf = (v: number | undefined) => (typeof v === "number" && Number.isFinite(v) ? Math.max(0, Math.min(2, v)) : 1);

/**
 * A reel with its studio sound: the reel's own audio at the level set in the studio, and
 * the music from the lane beside it (not touched by that level). reel-kit's Composition
 * wraps every reel in this.
 */
export const StudioSound: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const live = useContext(LiveMix);
  const { id } = useVideoConfig();
  useEffect(() => live?.seen(), [live]);
  if (live) {
    // Always wrapped in the studio, so moving the slider through 100% never remounts the reel.
    return (
      <>
        <Gain gain={gainOf(live.reel)}>{children}</Gain>
        <Clips clips={live.clips} />
      </>
    );
  }
  const entry = (stored as Record<string, StoredMix | readonly StoredClip[] | undefined>)[id];
  const saved: StoredMix = Array.isArray(entry) ? { clips: entry } : ((entry as StoredMix | undefined) ?? {});
  const gain = gainOf(saved.reel);
  return (
    <>
      {gain === 1 ? children : <Gain gain={gain}>{children}</Gain>}
      <Clips clips={(saved.clips ?? []).map((c) => ({ ...c, url: staticFile(`studio-mix/${c.file}`) }))} />
    </>
  );
};

/**
 * For the Storyboard composition, whose reels carry their mix in the props: the reel's
 * own audio at `reel`, and the lane's clips. Both stand aside in Content Studio, where
 * StudioSound applies the live mix.
 */
export const PropsSound: React.FC<{ reel: number | undefined; clips: readonly PropsClip[] | undefined; children: React.ReactNode }> = ({
  reel,
  clips,
  children,
}) => {
  const live = useContext(LiveMix);
  const gain = live ? 1 : gainOf(reel);
  return (
    <>
      {gain === 1 ? children : <Gain gain={gain}>{children}</Gain>}
      {!live && clips?.length ? <Clips clips={clips.map((c) => ({ ...c, url: staticFile(c.src) }))} /> : null}
    </>
  );
};
