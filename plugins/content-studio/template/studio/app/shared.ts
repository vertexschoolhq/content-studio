// Types and small helpers shared by the Content Studio page and its panels.
import type React from "react";
import { useSyncExternalStore } from "react";

// eslint-disable-next-line @typescript-eslint/no-explicit-any
export type AnyProps = Record<string, any>;
export type Comp = {
  id: string;
  component: React.ComponentType<AnyProps>;
  componentFromProps?: React.ComponentType<AnyProps> | null;
  durationInFrames?: number;
  fps?: number;
  width?: number;
  height?: number;
  defaultProps?: AnyProps;
  calculateMetadata?: ((options: AnyProps) => AnyProps | Promise<AnyProps>) | null;
};
export type StoryReel = { key: string; title: string; props: string };
export type Counts = Record<string, { open: number; fixed: number }>;
export type Item = { key: string; title: string; story: StoryReel | null; compId: string };
export type Beat = { n: number; text: string; from: number; to: number };
export type Mark = { x: number; y: number; w: number; h: number };
export type Status = "open" | "fixed" | "done";
export type Note = {
  id: number;
  status: Status;
  frame: number;
  time: string;
  beat: number | null;
  mark: Mark | null;
  text: string;
  reply: string;
  stillThere: number;
};
export type Resolved = {
  key: string;
  component: React.ComponentType<AnyProps>;
  props: AnyProps;
  durationInFrames: number;
  fps: number;
  width: number;
  height: number;
};
export type Draft = { frame: number; mark: Mark | null };
/** A background "Fix with Claude" run on one note (studio/fix.mjs). */
export type Job = { key: string; id: number; model: string; state: "queued" | "running" | "done" | "failed" | "stopped"; status: string; started: number | null };
export const MODELS = [["sonnet", "Sonnet, fastest"], ["opus", "Opus, stronger"], ["fable", "Fable, strongest"]] as const;

export const clamp = (v: number, lo: number, hi: number) => Math.min(hi, Math.max(lo, v));
export const timeLabel = (frame: number, fps: number) => {
  const secs = frame / fps;
  return `${Math.floor(secs / 60)}:${(secs % 60).toFixed(2).padStart(5, "0")}`;
};

export const api = async <T,>(url: string, body?: unknown): Promise<T> => {
  const res = await fetch(url, body
    ? { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }
    : { cache: "no-store" });
  const data = await res.json();
  if (!res.ok) throw new Error(data.error || "That didn't work.");
  return data as T;
};

/** The playhead, outside React state so 60 updates a second only redraw what shows the frame. */
export const playhead = {
  frame: 0,
  subs: new Set<() => void>(),
  set(frame: number) {
    if (frame === this.frame) return;
    this.frame = frame;
    this.subs.forEach((fn) => fn());
  },
};
export const subscribe = (fn: () => void) => {
  playhead.subs.add(fn);
  return () => {
    playhead.subs.delete(fn);
  };
};
export const useFrame = () => useSyncExternalStore(subscribe, () => playhead.frame);

/** A render in Content Studio's queue (studio/render.mjs). */
export type RenderJob = { key: string; title: string; state: "queued" | "running" | "done" | "failed" | "stopped"; status: string; pct: number; started: number | null; file: string | null };
export type Version = { n: number; file: string; at: string; notes: string };
/** What the server knows about a reel besides its picture (studio/lib.mjs reelInfo). */
export type Info = { beats: Beat[]; versions: Version[]; cover: string | null; coverOf: { title: string; key: string | null } | null };
/** The Sound panel's settings for one reel (studio/sound.mjs). `in` is seconds into the music file; `at` is a frame. */
export type Sound = {
  vo: number;
  pops: number;
  music: { file: string; volume: number; in: number } | null;
  sfx: { file: string; at: number; volume: number }[];
};
/** A piece of audio on the music lane (studio/sound.mjs saveMix). `at`, `len` and the fades are reel frames; `in` is seconds into the file. */
export type Clip = { id: string; file: string; at: number; in: number; len: number; volume: number; fadeIn: number; fadeOut: number };
export type LibrarySound ={ file: string; size: number; at: number };
export const megabytes = (bytes: number) => (bytes >= 1e9 ? `${(bytes / 1e9).toFixed(1)} GB` : `${Math.max(0.1, bytes / 1e6).toFixed(bytes >= 1e7 ? 0 : 1)} MB`);
