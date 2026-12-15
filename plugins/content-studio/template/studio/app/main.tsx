// Content Studio page: plays any composition in this repo straight from its code with the Remotion
// Player (no render), and lets the creator pin notes on frames. Notes are saved by studio/server.mjs
// and read by Claude with studio/notes.mjs.
import { Player, type PlayerRef } from "@remotion/player";
import React, { useCallback, useContext, useEffect, useMemo, useRef, useState } from "react";
import { createRoot } from "react-dom/client";
import { Internals } from "remotion";
import { LiveMix } from "../../src/reel-kit/StudioMix";
import { RemotionRoot } from "../../src/Root";
import { MusicLane, newClip, soundUrl, uploadSound, useMix } from "./music";
import { Cleanup, RendersPanel } from "./renders";
import type { Info, RenderJob } from "./shared";
import { SoundPanel } from "./sound";

declare global {
  interface Window {
    __BUILD__: string;
  }
}

import { type AnyProps, type Comp, type StoryReel, type Counts, type Item, type Beat, type Mark, type Status, type Note, type Resolved, type Draft, type Job, MODELS, clamp, timeLabel, api, playhead, useFrame } from "./shared";

// ---------------------------------------------------------- compositions ---

const Collector: React.FC<{ onComps: (comps: Comp[]) => void }> = ({ onComps }) => {
  const { compositions } = useContext(Internals.CompositionManager);
  useEffect(() => onComps(compositions as unknown as Comp[]), [compositions, onComps]);
  return null;
};

/** Mounts the repo's real Root so every <Composition> registers itself, exactly as in a render. */
const Registry = React.memo<{ onComps: (comps: Comp[]) => void }>(({ onComps }) => (
  <Internals.CompositionManagerProvider
    onlyRenderComposition={null}
    currentCompositionMetadata={null}
    initialCompositions={[]}
    initialCanvasContent={null}
  >
    <RemotionRoot />
    <Collector onComps={onComps} />
  </Internals.CompositionManagerProvider>
));

// ---------------------------------------------------------------- player ---

const Stage = React.memo<{
  resolved: Resolved;
  playerRef: React.RefObject<PlayerRef | null>;
  rate: number;
  onPlaying: (playing: boolean) => void;
}>(({ resolved, playerRef, rate, onPlaying }) => {
  const start = useRef(clamp(playhead.frame, 0, resolved.durationInFrames - 1)).current;
  useEffect(() => {
    const player = playerRef.current;
    if (!player) return;
    const onFrame = (e: { detail: { frame: number } }) => playhead.set(e.detail.frame);
    const onPlay = () => onPlaying(true);
    const onPause = () => {
      onPlaying(false);
      sessionStorage.setItem(`frame:${resolved.key}`, String(playhead.frame));
    };
    player.addEventListener("frameupdate", onFrame);
    player.addEventListener("play", onPlay);
    player.addEventListener("pause", onPause);
    player.addEventListener("ended", onPause);
    return () => {
      player.removeEventListener("frameupdate", onFrame);
      player.removeEventListener("play", onPlay);
      player.removeEventListener("pause", onPause);
      player.removeEventListener("ended", onPause);
    };
  }, [playerRef, resolved.key, onPlaying]);
  return (
    <Player
      ref={playerRef}
      component={resolved.component}
      inputProps={resolved.props}
      durationInFrames={resolved.durationInFrames}
      fps={resolved.fps}
      compositionWidth={resolved.width}
      compositionHeight={resolved.height}
      style={{ width: "100%", height: "100%" }}
      initialFrame={start}
      playbackRate={rate}
      controls={false}
      clickToPlay={false}
      doubleClickToFullscreen={false}
      spaceKeyToPlayOrPause={false}
      acknowledgeRemotionLicense
      errorFallback={({ error }) => <div className="problem" style={{ margin: 20 }}>{error.message}</div>}
    />
  );
});

const MarkShape: React.FC<{ mark: Mark; label: string; resolved: Resolved; draft?: boolean }> = ({ mark, label, resolved, draft }) => {
  const left = `${(mark.x / resolved.width) * 100}%`;
  const top = `${(mark.y / resolved.height) * 100}%`;
  if (!mark.w && !mark.h) return <div className={`pin${draft ? " draft" : ""}`} style={{ left, top }}>{label}</div>;
  return (
    <div
      className={`box${draft ? " draft" : ""}`}
      style={{ left, top, width: `${(mark.w / resolved.width) * 100}%`, height: `${(mark.h / resolved.height) * 100}%` }}
    >
      <b>{label}</b>
    </div>
  );
};

/** Click = a pin, drag = a box. Both are stored in the reel's own pixels. */
const Overlay: React.FC<{
  resolved: Resolved;
  notes: Note[];
  selected: number | null;
  draft: Draft | null;
  playerRef: React.RefObject<PlayerRef | null>;
  onDraft: (draft: Draft) => void;
}> = ({ resolved, notes, selected, draft, playerRef, onDraft }) => {
  const frame = useFrame();
  const ref = useRef<HTMLDivElement>(null);
  const origin = useRef<{ x: number; y: number } | null>(null);
  const [drag, setDrag] = useState<Mark | null>(null);
  const point = (e: React.PointerEvent) => {
    const r = ref.current!.getBoundingClientRect();
    return {
      x: clamp(((e.clientX - r.left) / r.width) * resolved.width, 0, resolved.width),
      y: clamp(((e.clientY - r.top) / r.height) * resolved.height, 0, resolved.height),
    };
  };
  const near = notes.filter((n) => n.mark && n.status !== "done" && (n.id === selected || Math.abs(n.frame - frame) <= resolved.fps / 2));
  return (
    <div
      ref={ref}
      className="overlay"
      onPointerDown={(e) => {
        playerRef.current?.pause();
        origin.current = point(e);
        setDrag({ ...origin.current, w: 0, h: 0 });
        e.currentTarget.setPointerCapture(e.pointerId);
      }}
      onPointerMove={(e) => {
        if (!origin.current) return;
        const p = point(e);
        setDrag({
          x: Math.min(p.x, origin.current.x),
          y: Math.min(p.y, origin.current.y),
          w: Math.abs(p.x - origin.current.x),
          h: Math.abs(p.y - origin.current.y),
        });
      }}
      onPointerUp={() => {
        const start = origin.current;
        origin.current = null;
        setDrag(null);
        if (!start || !drag) return;
        const isBox = drag.w > resolved.width * 0.03 || drag.h > resolved.height * 0.03;
        onDraft({
          frame: playerRef.current?.getCurrentFrame() ?? playhead.frame,
          mark: isBox ? drag : { x: start.x, y: start.y, w: 0, h: 0 },
        });
      }}
    >
      {near.map((n) => <MarkShape key={n.id} mark={n.mark!} label={String(n.id)} resolved={resolved} />)}
      {drag ? <MarkShape mark={drag} label="" resolved={resolved} draft /> : null}
      {!drag && draft?.mark ? <MarkShape mark={draft.mark} label="new" resolved={resolved} draft /> : null}
    </div>
  );
};

const Timeline: React.FC<{
  resolved: Resolved;
  beats: Beat[];
  notes: Note[];
  playerRef: React.RefObject<PlayerRef | null>;
  /** Drawn right under the bar (the music lane). */
  children?: React.ReactNode;
}> = ({ resolved, beats, notes, playerRef, children }) => {
  const frame = useFrame();
  const ref = useRef<HTMLDivElement>(null);
  const pressed = useRef(false);
  const last = Math.max(1, resolved.durationInFrames - 1);
  const pct = (f: number) => `${clamp(f / last, 0, 1) * 100}%`;
  const seek = (e: React.PointerEvent) => {
    const r = ref.current!.getBoundingClientRect();
    playerRef.current?.seekTo(Math.round(clamp((e.clientX - r.left) / r.width, 0, 1) * last));
  };
  const now = beats.find((b) => frame >= b.from && frame < b.to);
  return (
    <>
      <div
        ref={ref}
        className="timeline"
        onPointerDown={(e) => {
          pressed.current = true;
          e.currentTarget.setPointerCapture(e.pointerId);
          seek(e);
        }}
        onPointerMove={(e) => pressed.current && seek(e)}
        onPointerUp={() => (pressed.current = false)}
      >
        <div className="track">
          {beats.map((b) => (
            <div
              key={b.n}
              className={`beat${b === now ? " now" : ""}`}
              title={`Beat ${b.n}: ${b.text}`}
              style={{ left: pct(b.from), width: `${((b.to - b.from) / last) * 100}%` }}
            >
              {b.n}
            </div>
          ))}
        </div>
        {notes.map((n) => <div key={n.id} className={`dot ${n.status}`} title={`#${n.id} ${n.text}`} style={{ left: pct(n.frame) }} />)}
        <div className="head" style={{ left: pct(frame) }} />
      </div>
      {children}
      {beats.length ? (
        <div className="line">
          {now ? <><b>Beat {now.n} of {beats.length}</b>{now.text}</> : null}
        </div>
      ) : null}
    </>
  );
};

const Clock: React.FC<{ resolved: Resolved }> = ({ resolved }) => {
  const frame = useFrame();
  return (
    <span className="time">
      {timeLabel(frame, resolved.fps)} / {timeLabel(resolved.durationInFrames, resolved.fps)} · frame {frame}
    </span>
  );
};

/** The largest box of the reel's shape that fits the space. */
const useFit = (width: number, height: number, count = 1) => {
  const ref = useRef<HTMLDivElement>(null);
  const [size, setSize] = useState({ width: 0, height: 0 });
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    const measure = () => {
      // `count` pictures side by side (Before / After), 16 px apart.
      const scale = Math.min((el.clientWidth - 16 * (count - 1)) / (width * count), el.clientHeight / height);
      setSize({ width: Math.floor(width * scale), height: Math.floor(height * scale) });
    };
    measure();
    const watcher = new ResizeObserver(measure);
    watcher.observe(el);
    return () => watcher.disconnect();
  }, [width, height, count]);
  return { ref, size };
};

/** "Before": a rendered version, kept on the same frame as the live preview beside it. */
const CompareVideo: React.FC<{ src: string; label: string; fps: number; playing: boolean; rate: number; size: { width: number; height: number } }> = ({ src, label, fps, playing, rate, size }) => {
  const frame = useFrame();
  const ref = useRef<HTMLVideoElement>(null);
  useEffect(() => {
    const video = ref.current;
    if (!video) return;
    video.playbackRate = rate;
    if (Math.abs(video.currentTime - frame / fps) > (playing ? 0.2 : 0.005)) video.currentTime = frame / fps;
  }, [frame, fps, playing, rate]);
  useEffect(() => {
    const video = ref.current;
    if (!video) return;
    if (playing) video.play().catch(() => undefined);
    else video.pause();
  }, [playing]);
  return (
    <div className="frame" style={size}>
      <video ref={ref} src={src} muted playsInline preload="auto" style={{ width: "100%", height: "100%", display: "block" }} />
      <span className="tag">{label}</span>
    </div>
  );
};

/** Guides for a 1080x1920 picture: the 3:4 grid crop on a cover, Instagram's safe area on a reel. */
const Guides: React.FC<{ resolved: Resolved }> = ({ resolved }) => {
  if (resolved.width !== 1080 || resolved.height !== 1920) return null;
  const y = (px: number) => `${(px / 1920) * 100}%`;
  const x = (px: number) => `${(px / 1080) * 100}%`;
  if (resolved.durationInFrames === 1) {
    return (
      <div className="guides">
        <div className="dim" style={{ top: 0, height: y(240) }} />
        <div className="dim" style={{ top: y(1680), bottom: 0 }} />
        <div className="edge" style={{ top: y(240), height: y(1440), left: 0, right: 0 }}><span>3:4 grid crop</span></div>
      </div>
    );
  }
  return (
    <div className="guides">
      <div className="edge" style={{ top: y(260), height: y(1140), left: x(80), width: x(920) }}><span>Instagram safe area</span></div>
    </div>
  );
};

// ----------------------------------------------------------------- notes ---

const Elapsed: React.FC<{ since: number }> = ({ since }) => {
  const [, tick] = useState(0);
  useEffect(() => {
    const timer = setInterval(() => tick((n) => n + 1), 1000);
    return () => clearInterval(timer);
  }, []);
  const secs = Math.max(0, Math.round((Date.now() - since) / 1000));
  return <span className="chip">{Math.floor(secs / 60)}:{String(secs % 60).padStart(2, "0")}</span>;
};

const NoteCard: React.FC<{
  note: Note;
  on: boolean;
  job: Job | undefined;
  onPick: () => void;
  onPatch: (patch: AnyProps) => void;
  onDelete: () => void;
  onFix: () => void;
  onStop: () => void;
}> = ({ note, on, job, onPick, onPatch, onDelete, onFix, onStop }) => {
  const [editing, setEditing] = useState<string | null>(null);
  const stop = (fn: () => void) => (e: React.MouseEvent) => {
    e.stopPropagation();
    fn();
  };
  return (
    <div className={`card${on ? " on" : ""}`} onClick={onPick}>
      <div className="chips">
        <span className="chip t">{note.time}</span>
        {note.beat ? <span className="chip">Beat {note.beat}</span> : null}
        <span className="chip">#{note.id}</span>
        {note.stillThere ? <span className="chip warn">Still there{note.stillThere > 1 ? ` x${note.stillThere}` : ""}</span> : null}
      </div>
      {editing === null ? <p>{note.text}</p> : (
        <textarea autoFocus value={editing} onClick={(e) => e.stopPropagation()} onChange={(e) => setEditing(e.target.value)} />
      )}
      {note.reply && !job ? <div className={`reply${note.status === "open" ? " need" : ""}`}><span>Claude: </span>{note.reply}</div> : null}
      {job ? (
        <div className="working">
          <i />
          <span className="what">{job.state === "queued" ? "Waiting in line" : job.status}</span>
          {job.started ? <Elapsed since={job.started} /> : null}
          <button className="small" onClick={stop(onStop)}>Stop</button>
        </div>
      ) : null}
      <div className="row" style={job ? { display: "none" } : undefined}>
        {note.status === "open" && editing === null ? <button className="small primary" onClick={stop(onFix)}>Fix with Claude</button> : null}
        {note.status === "fixed" ? (
          <>
            <button className="small primary" onClick={stop(() => onPatch({ status: "done" }))}>Looks good</button>
            <button className="small" onClick={stop(() => onPatch({ status: "open", stillThere: true }))}>Still there</button>
          </>
        ) : null}
        {note.status === "done" ? <button className="small" onClick={stop(() => onPatch({ status: "open" }))}>Reopen</button> : null}
        {note.status === "open" && editing === null ? <button className="small" onClick={stop(() => setEditing(note.text))}>Reword</button> : null}
        {editing !== null ? (
          <>
            <button className="small primary" onClick={stop(() => { onPatch({ text: editing }); setEditing(null); })}>Save</button>
            <button className="small" onClick={stop(() => setEditing(null))}>Cancel</button>
          </>
        ) : null}
        {note.status === "open" && editing === null ? <button className="small" onClick={stop(onDelete)}>Delete</button> : null}
      </div>
    </div>
  );
};

// ------------------------------------------------------------------- app ---

const App: React.FC = () => {
  const [comps, setComps] = useState<Comp[]>([]);
  const [reels, setReels] = useState<StoryReel[]>([]);
  const [counts, setCounts] = useState<Counts>({});
  const [key, setKey] = useState(() => decodeURIComponent(location.hash.slice(1)));
  const [search, setSearch] = useState("");
  const [resolved, setResolved] = useState<Resolved | null>(null);
  const [info, setInfo] = useState<Info | null>(null);
  const beats = useMemo<Beat[]>(() => info?.beats ?? [], [info]);
  const [infoStamp, setInfoStamp] = useState(0);
  const [panel, setPanel] = useState<"notes" | "sound" | "renders">("notes");
  const [compare, setCompare] = useState<string | null>(null);
  const [guides, setGuides] = useState(false);
  const [cleanup, setCleanup] = useState(false);
  const [renders, setRenders] = useState<Record<string, RenderJob>>({});
  const [lastRender, setLastRender] = useState<Record<string, RenderJob>>({});
  const [notes, setNotes] = useState<Note[]>([]);
  const [tab, setTab] = useState<Status>("open");
  const [selected, setSelected] = useState<number | null>(null);
  const [draft, setDraft] = useState<Draft | null>(null);
  const [draftText, setDraftText] = useState("");
  const [playing, setPlaying] = useState(false);
  const [rate, setRate] = useState(1);
  const [muted, setMuted] = useState(false);
  const [mediaStamp, setMediaStamp] = useState(0);
  const [problem, setProblem] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);
  const [jobs, setJobs] = useState<Record<string, Job>>({});
  const [model, setModel] = useState(() => localStorage.getItem("fix-model") || "sonnet");
  const playerRef = useRef<PlayerRef | null>(null);
  const notesStamp = useRef(0);
  const reloadNotes = useRef<() => void>(() => undefined);
  // The music lane. Stills (covers) have none.
  const mixKey = resolved && resolved.durationInFrames > 1 ? resolved.key : null;
  const mix = useMix(mixKey, setProblem);
  const [clipId, setClipId] = useState<string | null>(null);
  const [mixSeen, setMixSeen] = useState<string | null>(null);
  const [libraryStamp, setLibraryStamp] = useState(0);
  const liveMix = useMemo(() => ({
    reel: mix.mix.reel,
    clips: mix.mix.clips.map((c) => ({ ...c, url: soundUrl(c.file) })),
    seen: () => setMixSeen(mixKey),
  }), [mix.mix, mixKey]);

  /** Files from this computer go into the sound library, then onto the lane one after another from `at`. */
  const addMusic = async (files: File[], at: number) => {
    if (!resolved) return;
    try {
      let next = mix.current().clips;
      let start = at;
      let id: string | null = null;
      for (const file of files) {
        const clip = await newClip(await uploadSound(file), start, resolved);
        next = [...next, clip];
        start = clip.at + clip.len;
        id = clip.id;
      }
      mix.commit({ ...mix.current(), clips: next });
      setClipId(id);
      setLibraryStamp(Date.now());
    } catch (err) {
      setProblem((err as Error).message);
    }
  };
  const addLibraryMusic = async (file: string) => {
    if (!resolved) return;
    const clip = await newClip(file, playhead.frame, resolved);
    mix.commit({ ...mix.current(), clips: [...mix.current().clips, clip] });
    setClipId(clip.id);
  };

  const loadReels = useCallback(() => {
    api<{ reels: StoryReel[]; counts: Counts }>("/api/reels").then((d) => {
      setReels(d.reels);
      setCounts(d.counts);
    }).catch(() => undefined);
  }, []);

  // Code changed -> reload the page where it was. A staged reel changed -> reload just the reel.
  useEffect(() => {
    loadReels();
    const events = new EventSource("/events");
    events.addEventListener("build", (e) => {
      const build = JSON.parse((e as MessageEvent).data) as { id: string; error: string | null };
      setProblem(build.error);
      if (!build.error && build.id !== window.__BUILD__) location.reload();
    });
    events.addEventListener("media", () => {
      setMediaStamp(Date.now());
      loadReels();
    });
    // A render started, moved on, or ended.
    events.addEventListener("render", (e) => {
      const job = JSON.parse((e as MessageEvent).data) as RenderJob;
      const over = job.state !== "queued" && job.state !== "running";
      setRenders((all) => {
        const rest = { ...all };
        if (over) delete rest[job.key];
        else rest[job.key] = job;
        return rest;
      });
      if (!over) return;
      setLastRender((all) => ({ ...all, [job.key]: job }));
      setInfoStamp(Date.now());
      if (job.state !== "stopped" && typeof Notification !== "undefined" && Notification.permission === "granted") {
        new Notification(job.state === "done" ? `${job.title} is rendered` : `${job.title}: the render failed`, { body: job.status });
      }
    });
    // A background fix started, moved a step, or ended.
    events.addEventListener("fix", (e) => {
      const job = JSON.parse((e as MessageEvent).data) as Job;
      const name = `${job.key}#${job.id}`;
      const over = job.state !== "queued" && job.state !== "running";
      setJobs((all) => {
        const rest = { ...all };
        if (over) delete rest[name];
        else rest[name] = job;
        return rest;
      });
      if (over) reloadNotes.current();
    });
    const keep = () => sessionStorage.setItem(`frame:${decodeURIComponent(location.hash.slice(1))}`, String(playhead.frame));
    window.addEventListener("beforeunload", keep);
    return () => {
      events.close();
      window.removeEventListener("beforeunload", keep);
    };
  }, [loadReels]);

  const items = useMemo<Item[]>(() => [
    ...reels.map((r) => ({ key: r.key, title: r.title, story: r, compId: "Storyboard" })),
    ...comps.filter((c) => c.id !== "Storyboard").map((c) => ({ key: c.id, title: c.id, story: null, compId: c.id })),
  ], [reels, comps]);
  const item = items.find((i) => i.key === key) ?? null;
  const comp = comps.find((c) => c.id === item?.compId) ?? null;
  const story = item?.story ?? null;

  useEffect(() => {
    if (!key && reels.length) setKey(reels[0].key);
  }, [key, reels]);

  const pick = (next: string) => {
    if (next === key) return;
    sessionStorage.setItem(`frame:${key}`, String(playhead.frame));
    playerRef.current?.pause();
    setResolved(null);
    setDraft(null);
    setSelected(null);
    setCompare(null);
    setInfo(null);
    setClipId(null);
    setKey(next);
  };

  // A link to another reel (#key) opened in this tab switches reels, the same as clicking it.
  useEffect(() => {
    const onHash = () => {
      const next = decodeURIComponent(location.hash.slice(1));
      if (next) pick(next);
    };
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  });

  // Work out what the Player needs: the component, its props and its length.
  useEffect(() => {
    if (!item || !comp) return;
    let stale = false;
    history.replaceState(null, "", `#${encodeURIComponent(item.key)}`);
    (async () => {
      try {
        const props: AnyProps = story ? await api<AnyProps>(`${story.props}?t=${Date.now()}`) : comp.defaultProps ?? {};
        const meta: AnyProps = comp.calculateMetadata
          ? await comp.calculateMetadata({
            defaultProps: comp.defaultProps ?? {},
            props,
            abortSignal: new AbortController().signal,
            compositionId: comp.id,
            isRendering: false,
          })
          : {};
        if (stale) return;
        const durationInFrames = Math.max(1, meta.durationInFrames ?? comp.durationInFrames ?? 1);
        setResolved((old) => {
          if (old?.key !== item.key) playhead.set(clamp(Number(sessionStorage.getItem(`frame:${item.key}`)) || 0, 0, durationInFrames - 1));
          return {
            key: item.key,
            component: comp.componentFromProps ?? comp.component,
            props: meta.props ?? props,
            durationInFrames,
            fps: meta.fps ?? comp.fps ?? 30,
            width: meta.width ?? comp.width ?? 1080,
            height: meta.height ?? comp.height ?? 1920,
          };
        });
      } catch (err) {
        if (!stale) setProblem(`Couldn't open ${item.title}: ${(err as Error).message}`);
      }
    })();
    return () => {
      stale = true;
    };
    // `item` and `story` are rebuilt on every list refresh; the key is what matters.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [item?.key, comp, mediaStamp]);

  // Beats, kept versions and the cover link. Asked again when a render ends or the staged reel changes.
  useEffect(() => {
    if (!item) return;
    let stale = false;
    api<Info>(`/api/reel?key=${encodeURIComponent(item.key)}`).then((d) => !stale && setInfo(d)).catch(() => undefined);
    return () => {
      stale = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [item?.key, infoStamp, mediaStamp]);

  const render = () => {
    if (!item || !resolved) return;
    if (typeof Notification !== "undefined" && Notification.permission === "default") Notification.requestPermission();
    api<RenderJob>("/api/render", { key: item.key, title: item.title, still: resolved.durationInFrames === 1 })
      .then((job) => setRenders((all) => ({ ...all, [job.key]: job })))
      .catch((err: Error) => setProblem(err.message));
  };

  // Notes: load now, then look again every 3 s so Claude's "fixed" replies show up by themselves.
  useEffect(() => {
    if (!item) return;
    let stale = false;
    notesStamp.current = -1;
    setNotes([]);
    const load = () => api<{ notes: Note[]; stamp: number }>(`/api/notes?key=${encodeURIComponent(item.key)}`).then((d) => {
      if (stale || d.stamp === notesStamp.current) return;
      notesStamp.current = d.stamp;
      setNotes(d.notes);
      loadReels();
    }).catch(() => undefined);
    load();
    reloadNotes.current = load;
    const timer = setInterval(load, 3000);
    return () => {
      stale = true;
      clearInterval(timer);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [item?.key, loadReels]);

  const change = (url: string, body: AnyProps) =>
    api<{ notes: Note[]; stamp: number }>(url, { key, ...body }).then((d) => {
      notesStamp.current = d.stamp;
      setNotes(d.notes);
      loadReels();
    }).catch((err: Error) => setProblem(err.message));

  const fix = (ids: number[]) => {
    for (const id of ids) {
      api<Job>("/api/fix", { key, id, model })
        .then((job) => setJobs((all) => ({ ...all, [`${job.key}#${job.id}`]: job })))
        .catch((err: Error) => setProblem(err.message));
    }
  };
  const stopFix = (id: number) => {
    api("/api/fix/stop", { key, id }).catch((err: Error) => setProblem(err.message));
  };

  const saveDraft = () => {
    if (!draft || !resolved || !draftText.trim()) return;
    change("/api/notes/add", { frame: draft.frame, fps: resolved.fps, mark: draft.mark, text: draftText });
    setDraft(null);
    setDraftText("");
    setTab("open");
  };

  const step = useCallback((by: number) => {
    const player = playerRef.current;
    if (!player || !resolved) return;
    player.pause();
    player.seekTo(clamp(player.getCurrentFrame() + by, 0, resolved.durationInFrames - 1));
  }, [resolved]);

  const jumpBeat = (dir: 1 | -1) => {
    const player = playerRef.current;
    if (!player || !resolved) return;
    const frame = player.getCurrentFrame();
    if (!beats.length) return step(dir * resolved.fps);
    const target = dir > 0 ? beats.find((b) => b.from > frame) : [...beats].reverse().find((b) => b.from < frame - resolved.fps / 4);
    if (target) player.seekTo(Math.min(target.from, resolved.durationInFrames - 1));
  };

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const tag = (e.target as HTMLElement).tagName;
      if (e.key === "Escape") return setDraft(null);
      if (tag === "TEXTAREA" || tag === "INPUT" || tag === "SELECT" || !resolved) return;
      if (e.key === " ") {
        e.preventDefault();
        playerRef.current?.toggle();
      } else if (e.key === "ArrowLeft" || e.key === "ArrowRight") {
        e.preventDefault();
        step((e.key === "ArrowLeft" ? -1 : 1) * (e.shiftKey ? resolved.fps : 1));
      } else if (e.key.toLowerCase() === "n") {
        e.preventDefault();
        playerRef.current?.pause();
        setDraft({ frame: playerRef.current?.getCurrentFrame() ?? playhead.frame, mark: null });
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [resolved, step]);

  const before = story && compare ? info?.versions.find((v) => v.file === compare) ?? null : null;
  const latest = info?.versions.length ? info.versions[info.versions.length - 1] : null;
  const hasSound = Boolean(resolved && resolved.durationInFrames > 1);
  const view = panel === "sound" && !hasSound ? "notes" : panel;
  const { ref: stageRef, size } = useFit(resolved?.width ?? 1080, resolved?.height ?? 1920, before ? 2 : 1);
  const by = (status: Status) => notes.filter((n) => n.status === status).sort((a, b) => a.frame - b.frame);
  const shown = by(tab);
  const openCount = by("open").length;
  const idle = by("open").filter((n) => !jobs[`${key}#${n.id}`]);
  const working = openCount - idle.length;
  const match = (i: Item) => i.title.toLowerCase().includes(search.trim().toLowerCase());
  const row = (i: Item) => (
    <button key={i.key} className={`item${i.key === key ? " on" : ""}`} onClick={() => pick(i.key)} title={i.title}>
      <span className="name">{i.title}</span>
      {counts[i.key]?.fixed ? <span className="count check" title="Fixed, waiting for you to check">{counts[i.key].fixed}</span> : null}
      {counts[i.key]?.open ? <span className="count" title="Open notes">{counts[i.key].open}</span> : null}
    </button>
  );

  return (
    <div className="app">
      <Registry onComps={setComps} />
      <aside className="side">
        <div className="brand">Reel <span>Studio</span></div>
        <input className="search" placeholder="Find a reel" value={search} onChange={(e) => setSearch(e.target.value)} />
        <div className="list">
          <div className="eyebrow">Reels</div>
          {items.filter((i) => i.story && match(i)).map(row)}
          <div className="eyebrow">Ads, covers and clips</div>
          {items.filter((i) => !i.story && match(i)).map(row)}
        </div>
        <button className="small tool" onClick={() => setCleanup(true)}>Disk cleanup</button>
      </aside>
      {cleanup ? <Cleanup onClose={() => setCleanup(false)} /> : null}

      <main className="main">
        <div className="top">
          <h1>{item?.title ?? "Content Studio"}</h1>
          {resolved ? (
            <span className="meta">
              {resolved.width}x{resolved.height} · {resolved.durationInFrames === 1 ? "still" : `${resolved.fps} fps · ${timeLabel(resolved.durationInFrames, resolved.fps)}`}
            </span>
          ) : null}
          {info?.cover ? <button className="small" onClick={() => pick(info.cover!)}>Open cover</button> : null}
          {info?.coverOf?.key ? <button className="small" onClick={() => pick(info.coverOf!.key!)}>Back to {info.coverOf.title}</button> : null}
          <span className={`live${problem ? " bad" : ""}`}><i />{problem ? "Needs a fix" : "Live from code, no render"}</span>
        </div>
        {problem ? <div className="problem">{problem}</div> : null}
        <div className="stage" ref={stageRef}>
          {resolved && before ? (
            <CompareVideo src={`/reel-file?key=${encodeURIComponent(resolved.key)}&file=${encodeURIComponent(before.file)}`}
              label={`Before: v${before.n}`} fps={resolved.fps} playing={playing} rate={rate} size={size} />
          ) : null}
          {resolved ? (
            <div className="frame" style={size}>
              <LiveMix.Provider value={liveMix}>
                <Stage key={`${resolved.key}:${mediaStamp}`} resolved={resolved} playerRef={playerRef} rate={rate} onPlaying={setPlaying} />
              </LiveMix.Provider>
              {guides ? <Guides resolved={resolved} /> : null}
              <Overlay resolved={resolved} notes={notes} selected={selected} draft={draft} playerRef={playerRef}
                onDraft={(d) => { setDraft(d); setSelected(null); setPanel("notes"); }} />
              {before ? <span className="tag">After: live</span> : null}
            </div>
          ) : <div className="empty">{item ? "Opening the reel" : "Pick a reel on the left."}</div>}
        </div>
        {resolved ? (
          <>
            <Timeline resolved={resolved} beats={beats} notes={notes} playerRef={playerRef}>
              {mixKey && mix.ready ? (
                <MusicLane resolved={resolved} beats={beats} clips={mix.mix.clips} reel={mix.mix.reel} plays={mixSeen === mixKey} selected={clipId}
                  canUndo={mix.canUndo} onSelect={setClipId} onUndo={mix.undo}
                  onCommit={(clips) => mix.commit({ ...mix.mix, clips })} onPreview={(clips) => mix.preview({ ...mix.mix, clips })}
                  onReel={(reel, done) => (done ? mix.commit : mix.preview)({ ...mix.mix, reel })}
                  onSeek={(frame) => playerRef.current?.seekTo(frame)} onAdd={addMusic} />
              ) : null}
            </Timeline>
            <div className="transport">
              <button className="small" onClick={() => jumpBeat(-1)}>{beats.length ? "Prev beat" : "Back 1 s"}</button>
              <button className="small" onClick={() => step(-1)}>-1 frame</button>
              <button className="primary" onClick={() => playerRef.current?.toggle()}>{playing ? "Pause" : "Play"}</button>
              <button className="small" onClick={() => step(1)}>+1 frame</button>
              <button className="small" onClick={() => jumpBeat(1)}>{beats.length ? "Next beat" : "Forward 1 s"}</button>
              <Clock resolved={resolved} />
              <span className="gap" />
              {latest ? (
                <button className={`small${before ? " primary" : ""}`} onClick={() => setCompare(before ? null : latest.file)}
                  title={`Play v${latest.n} beside the live preview`}>Before / After</button>
              ) : null}
              {resolved.width === 1080 && resolved.height === 1920 ? (
                <button className={`small${guides ? " primary" : ""}`} onClick={() => setGuides(!guides)}
                  title={resolved.durationInFrames === 1 ? "Show the 3:4 grid crop" : "Show Instagram's safe area"}>Guides</button>
              ) : null}
              <select value={rate} onChange={(e) => setRate(Number(e.target.value))} title="Speed">
                {[0.25, 0.5, 1, 1.5, 2].map((r) => <option key={r} value={r}>{r}x</option>)}
              </select>
              <button className="small" onClick={() => {
                if (muted) playerRef.current?.unmute();
                else playerRef.current?.mute();
                setMuted(!muted);
              }}>{muted ? "Sound off" : "Sound on"}</button>
            </div>
            <div className="hint">Click the picture to pin a note, or drag a box. Space plays, arrows step a frame, N adds a note with no pin.</div>
          </>
        ) : null}
      </main>

      <aside className="notes">
        <div className="panels">
          {([["notes", "Notes"], ["sound", "Sound"], ["renders", "Renders"]] as const).map(([id, label]) => (
            id === "sound" && !hasSound ? null : (
              <button key={id} className={view === id ? "on" : ""} onClick={() => setPanel(id)}>
                {label}{id === "renders" && item && renders[item.key] ? ` ${Math.round(renders[item.key].pct * 100)}%` : ""}
              </button>
            )
          ))}
        </div>
        {view === "sound" && item && resolved ? (
          <SoundPanel reelKey={item.key} fps={resolved.fps} stamp={libraryStamp} onAddMusic={addLibraryMusic}
            onSeek={(frame) => { playerRef.current?.pause(); playerRef.current?.seekTo(frame); }} />
        ) : null}
        {view === "renders" && item && resolved ? (
          <RendersPanel title={item.title} isReel={Boolean(story)} isStill={resolved.durationInFrames === 1} info={info}
            job={renders[item.key]} last={lastRender[item.key] ?? null} compare={compare}
            onRender={render} onStop={() => { api("/api/render/stop", { key: item.key }).catch(() => undefined); }} onCompare={setCompare} />
        ) : null}
        {view === "notes" ? (<>
        <header>
          <h2>Notes</h2>
          <div className="tabs">
            {([["open", "Open"], ["fixed", "To check"], ["done", "Done"]] as const).map(([status, label]) => (
              <button key={status} className={tab === status ? "on" : ""} onClick={() => setTab(status)}>{label} {by(status).length}</button>
            ))}
          </div>
        </header>
        {draft && resolved ? (
          <div className="composer">
            <div className="chips">
              <span className="chip t">{timeLabel(draft.frame, resolved.fps)}</span>
              {beats.filter((b) => draft.frame >= b.from && draft.frame < b.to).map((b) => <span key={b.n} className="chip">Beat {b.n}</span>)}
              <span className="chip">{draft.mark ? (draft.mark.w ? "Box" : "Pin") : "Whole frame"}</span>
            </div>
            <textarea autoFocus placeholder="What's wrong here?" value={draftText} onChange={(e) => setDraftText(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter" && !e.shiftKey) {
                  e.preventDefault();
                  saveDraft();
                }
              }} />
            <div className="row">
              <button className="primary small" disabled={!draftText.trim()} onClick={saveDraft}>Save note</button>
              <button className="small" onClick={() => setDraft(null)}>Cancel</button>
            </div>
          </div>
        ) : null}
        <div className="scroll">
          {shown.map((n) => (
            <NoteCard key={n.id} note={n} on={n.id === selected}
              onPick={() => {
                setSelected(n.id);
                playerRef.current?.pause();
                playerRef.current?.seekTo(Math.min(n.frame, (resolved?.durationInFrames ?? 1) - 1));
              }}
              job={jobs[`${key}#${n.id}`]}
              onFix={() => fix([n.id])}
              onStop={() => stopFix(n.id)}
              onPatch={(patch) => change("/api/notes/update", { id: n.id, patch })}
              onDelete={() => change("/api/notes/delete", { id: n.id })} />
          ))}
          {!shown.length && !draft ? (
            <div className="empty" style={{ marginTop: 40 }}>
              {tab === "open" ? "No open notes. Click the picture where something is wrong."
                : tab === "fixed" ? "Nothing to check. Fixes Claude makes show up here." : "Nothing here yet."}
            </div>
          ) : null}
        </div>
        <div className="foot">
          <button className="primary" disabled={!idle.length || !item} onClick={() => fix(idle.map((n) => n.id))}>
            {working ? `Claude is fixing ${working}` : `Fix ${idle.length > 1 ? `all ${idle.length}` : idle.length ? "1 note" : "notes"} with Claude`}
          </button>
          <div className="row" style={{ marginTop: 0 }}>
            <select value={model} title="Which Claude does the fixes" onChange={(e) => {
              setModel(e.target.value);
              localStorage.setItem("fix-model", e.target.value);
            }}>
              {MODELS.map(([id, label]) => <option key={id} value={id}>{label}</option>)}
            </select>
            <button className="small" disabled={!openCount || !item} onClick={() => {
              navigator.clipboard.writeText(`Read my Content Studio notes on "${item?.title}" and fix them.`).then(() => {
                setCopied(true);
                setTimeout(() => setCopied(false), 2500);
              });
            }}>{copied ? "Copied, paste in chat" : "Copy for chat instead"}</button>
          </div>
          <div className="hint">Runs Claude Code on your subscription in the background, one note at a time. The preview reloads when a fix lands.</div>
        </div>
        </>) : null}
      </aside>
    </div>
  );
};

createRoot(document.getElementById("root")!).render(<App />);
