// The music lane under the timeline: drop sound files on it, drag a clip to move it, drag its
// ends to trim, set its volume and fades, and set the level of the reel's own audio beside it.
// Works on every reel. The mix is saved by studio/sound.mjs (saveMix) and played by the reel
// itself (src/reel-kit/StudioMix.tsx), so the preview and the render carry the same sound.
import React, { useCallback, useEffect, useRef, useState } from "react";
import { type Beat, type Clip, type Resolved, api, clamp, playhead, timeLabel, useFrame } from "./shared";

const ROW = 30;
const SNAP_PX = 7;
const PEAKS = 40; // waveform points per second
const AUDIO = /\.(mp3|wav|m4a|aac|ogg|flac)$/i;
export const soundUrl = (file: string) => `/studio/sounds/${encodeURIComponent(file)}`;
const round3 = (v: number) => Math.round(v * 1000) / 1000;
const newId = () => crypto.randomUUID().replace(/-/g, "").slice(0, 8);

// ------------------------------------------------------------------ waves ---

type Wave = { seconds: number; peaks: Float32Array };
const waves = new Map<string, Promise<Wave>>();
/** Lengths of the files decoded so far, for trimming without waiting. */
const lengths = new Map<string, number>();

/** A library sound's length and outline, decoded once in the browser. */
const waveOf = (file: string) => {
  let wave = waves.get(file);
  if (!wave) {
    wave = (async () => {
      const res = await fetch(soundUrl(file));
      if (!res.ok) throw new Error(`${file} is not in the sound library any more.`);
      const audio = await new OfflineAudioContext(1, 1, 44100).decodeAudioData(await res.arrayBuffer());
      const count = Math.max(1, Math.ceil(audio.duration * PEAKS));
      const peaks = new Float32Array(count);
      const step = audio.length / count;
      for (let ch = 0; ch < audio.numberOfChannels; ch++) {
        const data = audio.getChannelData(ch);
        for (let i = 0; i < count; i++) {
          const end = Math.min(data.length, Math.floor((i + 1) * step));
          let max = peaks[i];
          for (let j = Math.floor(i * step); j < end; j += 8) {
            const v = Math.abs(data[j]);
            if (v > max) max = v;
          }
          peaks[i] = max;
        }
      }
      lengths.set(file, audio.duration);
      return { seconds: audio.duration, peaks };
    })();
    wave.catch(() => waves.delete(file));
    waves.set(file, wave);
  }
  return wave;
};

// ---------------------------------------------------------------- the mix ---

/** A reel's studio sound: the level of its own audio (1 = as mixed) and the clips on the lane. */
export type Mix = { reel: number; clips: Clip[] };
const NO_MIX: Mix = { reel: 1, clips: [] };

/** One reel's mix: loaded when the reel opens, saved on every change, with undo. */
export const useMix = (key: string | null, onProblem: (message: string) => void) => {
  const [mix, setMix] = useState<Mix>(NO_MIX);
  const [ready, setReady] = useState(false);
  const [undos, setUndos] = useState(0);
  const saved = useRef<Mix>(NO_MIX);
  const past = useRef<Mix[]>([]);
  const saving = useRef<Promise<unknown>>(Promise.resolve());

  useEffect(() => {
    saved.current = NO_MIX;
    past.current = [];
    setMix(NO_MIX);
    setReady(false);
    setUndos(0);
    if (!key) return;
    let stale = false;
    api<Mix>(`/api/mix?key=${encodeURIComponent(key)}`).then((d) => {
      if (stale) return;
      saved.current = d;
      setMix(d);
      setReady(true);
    }).catch((err: Error) => !stale && onProblem(err.message));
    return () => {
      stale = true;
    };
  }, [key, onProblem]);

  const put = useCallback((next: Mix) => {
    saved.current = next;
    setMix(next);
    // One save at a time, in order.
    saving.current = saving.current
      .then(() => api("/api/mix", { key, ...next }))
      .catch((err: Error) => onProblem(`The sound didn't save: ${err.message}`));
  }, [key, onProblem]);

  /** A finished change: saved, and one step back with Undo. */
  const commit = useCallback((next: Mix) => {
    if (JSON.stringify(next) === JSON.stringify(saved.current)) return;
    past.current = [...past.current.slice(-49), saved.current];
    setUndos(past.current.length);
    put(next);
  }, [put]);

  /** Heard at once but not saved yet (a slider on its way). */
  const preview = useCallback((next: Mix) => setMix(next), []);

  const undo = useCallback(() => {
    const last = past.current.pop();
    if (!last) return;
    setUndos(past.current.length);
    put(last);
  }, [put]);

  return { mix, ready, commit, preview, undo, canUndo: undos > 0, current: () => saved.current };
};

/** A library sound as a new clip at `at`. A song starts quiet with fades; a short effect plays as it is. */
export const newClip = async (file: string, at: number, resolved: Resolved): Promise<Clip> => {
  const wave = await waveOf(file).catch(() => null);
  const seconds = wave?.seconds ?? 10;
  const effect = seconds < 5;
  const start = clamp(Math.round(at), 0, Math.max(0, resolved.durationInFrames - 2));
  return {
    id: newId(),
    file,
    at: start,
    in: 0,
    len: clamp(Math.round(seconds * resolved.fps), 1, Math.max(1, resolved.durationInFrames - start)),
    volume: effect ? 1 : 0.1,
    fadeIn: effect ? 0 : Math.round(resolved.fps / 2),
    fadeOut: effect ? 0 : resolved.fps,
  };
};

/** Put a file from this computer in the sound library; returns its library name. */
export const uploadSound = async (file: File): Promise<string> => {
  if (!AUDIO.test(file.name)) throw new Error(`${file.name} isn't a sound file (mp3, wav, m4a, aac, ogg or flac).`);
  const res = await fetch(`/api/sound/upload?name=${encodeURIComponent(file.name)}`, { method: "POST", body: file });
  const data = await res.json();
  if (!res.ok) throw new Error(data.error || "The file didn't upload.");
  return data.file as string;
};

// ---------------------------------------------------------------- the lane ---

/** Clips that overlap go on rows of their own. */
const rowsOf = (clips: Clip[]) => {
  const ends: number[] = [];
  const row = new Map<string, number>();
  for (const c of [...clips].sort((a, b) => a.at - b.at)) {
    let r = ends.findIndex((end) => end <= c.at);
    if (r < 0) r = ends.length;
    ends[r] = c.at + c.len;
    row.set(c.id, r);
  }
  return { row, count: Math.max(1, ends.length) };
};

const envelope = (f: number, c: Clip) =>
  Math.max(0, Math.min(1, c.fadeIn > 0 ? f / c.fadeIn : 1, c.fadeOut > 0 ? (c.len - f) / c.fadeOut : 1));

/** The part of the file the clip plays, drawn with its fades. */
const WaveShape: React.FC<{ clip: Clip; fps: number; width: number }> = ({ clip, fps, width }) => {
  const ref = useRef<HTMLCanvasElement>(null);
  const [wave, setWave] = useState<Wave | null>(null);
  const [missing, setMissing] = useState(false);
  useEffect(() => {
    let stale = false;
    setWave(null);
    setMissing(false);
    waveOf(clip.file).then((w) => !stale && setWave(w)).catch(() => !stale && setMissing(true));
    return () => {
      stale = true;
    };
  }, [clip.file]);
  useEffect(() => {
    const canvas = ref.current;
    const g = canvas?.getContext("2d");
    if (!canvas || !g) return;
    const w = Math.max(1, Math.round(width));
    const h = ROW - 6;
    const dpr = window.devicePixelRatio || 1;
    canvas.width = w * dpr;
    canvas.height = h * dpr;
    g.scale(dpr, dpr);
    g.clearRect(0, 0, w, h);
    if (!wave) return;
    g.fillStyle = "rgba(241, 241, 241, 0.8)";
    const secs = clip.len / fps;
    for (let x = 0; x < w; x++) {
      const a = Math.floor((clip.in + (x / w) * secs) * PEAKS);
      const b = Math.max(a + 1, Math.floor((clip.in + ((x + 1) / w) * secs) * PEAKS));
      let peak = 0;
      for (let i = a; i < b && i < wave.peaks.length; i++) peak = Math.max(peak, wave.peaks[i]);
      const bar = Math.max(1, peak * envelope((x / w) * clip.len, clip) * (h - 2));
      g.fillRect(x, (h - bar) / 2, 1, bar);
    }
  }, [wave, clip, fps, width]);
  return (
    <>
      <canvas ref={ref} />
      {missing ? <span className="gone">File missing</span> : null}
    </>
  );
};

const LaneHead: React.FC<{ last: number }> = ({ last }) => {
  const frame = useFrame();
  return <div className="head" style={{ left: `${clamp(frame / last, 0, 1) * 100}%` }} />;
};

/** Cuts the selected clip in two at the playhead. */
const SplitButton: React.FC<{ clip: Clip; fps: number; onSplit: (a: Clip, b: Clip) => void }> = ({ clip, fps, onSplit }) => {
  const frame = useFrame();
  const inside = frame > clip.at && frame < clip.at + clip.len;
  return (
    <button className="small" disabled={!inside} title="Cut this clip in two at the playhead"
      onClick={() => onSplit(
        { ...clip, len: frame - clip.at, fadeOut: 0 },
        { ...clip, id: newId(), at: frame, in: round3(clip.in + (frame - clip.at) / fps), len: clip.at + clip.len - frame, fadeIn: 0 },
      )}>Split</button>
  );
};

// The slider is squared, so the quiet end (where music under a voice sits) has room.
const toSlider = (volume: number) => Math.sqrt(clamp(volume, 0, 2) / 2) * 100;
const fromSlider = (s: number) => round3(2 * (s / 100) ** 2);

type Drag = { mode: "move" | "left" | "right"; x: number; from: Clip; clip: Clip; moved: boolean };

export const MusicLane: React.FC<{
  resolved: Resolved;
  beats: Beat[];
  clips: Clip[];
  /** Level of the reel's own audio, 1 = as mixed. */
  reel: number;
  /** False when this reel's code does not play the mix (it was not registered through reel-kit's Composition). */
  plays: boolean;
  selected: string | null;
  canUndo: boolean;
  onSelect: (id: string | null) => void;
  onCommit: (clips: Clip[]) => void;
  onPreview: (clips: Clip[]) => void;
  /** The reel-audio slider: heard while it moves, saved when `done`. */
  onReel: (level: number, done: boolean) => void;
  onUndo: () => void;
  onSeek: (frame: number) => void;
  onAdd: (files: File[], at: number) => void;
}> = ({ resolved, beats, clips, reel, plays, selected, canUndo, onSelect, onCommit, onPreview, onReel, onUndo, onSeek, onAdd }) => {
  const lane = useRef<HTMLDivElement>(null);
  /** The clips as they were when the Music slider was grabbed, so their balance holds while it moves. */
  const balance = useRef<Clip[] | null>(null);
  const picker = useRef<HTMLInputElement>(null);
  const scrubbing = useRef(false);
  const [width, setWidth] = useState(0);
  const [drag, setDrag] = useState<Drag | null>(null);
  const [over, setOver] = useState(false);
  const [late, setLate] = useState(false);
  const { fps, durationInFrames } = resolved;
  const last = Math.max(1, durationInFrames - 1);
  const shown = drag ? clips.map((c) => (c.id === drag.from.id ? drag.clip : c)) : clips;
  const { row, count } = rowsOf(shown);
  const sel = shown.find((c) => c.id === selected) ?? null;

  useEffect(() => {
    const el = lane.current;
    if (!el) return;
    const measure = () => setWidth(el.clientWidth);
    measure();
    const watcher = new ResizeObserver(measure);
    watcher.observe(el);
    return () => watcher.disconnect();
  }, []);

  // Give the reel a moment to say it plays the mix before warning that it doesn't.
  useEffect(() => {
    setLate(false);
    const timer = setTimeout(() => setLate(true), 2500);
    return () => clearTimeout(timer);
  }, [resolved.key]);

  // A file dropped beside the lane must not replace the page with the file.
  useEffect(() => {
    const stop = (e: DragEvent) => e.preventDefault();
    window.addEventListener("dragover", stop);
    window.addEventListener("drop", stop);
    return () => {
      window.removeEventListener("dragover", stop);
      window.removeEventListener("drop", stop);
    };
  }, []);

  const change = useCallback((id: string, patch: Partial<Clip>) => clips.map((c) => (c.id === id ? { ...c, ...patch } : c)), [clips]);
  // One Music slider: the selected clip, or every clip together (louder and quieter in step).
  const musicLevel = sel ? sel.volume : clips.reduce((max, c) => Math.max(max, c.volume), 0);
  const withMusic = (volume: number) => {
    if (sel) return change(sel.id, { volume });
    const from = balance.current ?? clips;
    const top = from.reduce((max, c) => Math.max(max, c.volume), 0);
    return clips.map((c) => {
      const was = from.find((f) => f.id === c.id) ?? c;
      return { ...c, volume: top > 0 ? round3(clamp((was.volume / top) * volume, 0, 2)) : volume };
    });
  };
  const remove = useCallback((id: string) => {
    onCommit(clips.filter((c) => c.id !== id));
    onSelect(null);
  }, [clips, onCommit, onSelect]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const tag = (e.target as HTMLElement).tagName;
      if (tag === "TEXTAREA" || tag === "INPUT" || tag === "SELECT") return;
      if ((e.key === "Delete" || e.key === "Backspace") && selected) {
        e.preventDefault();
        remove(selected);
      } else if (e.key.toLowerCase() === "z" && (e.ctrlKey || e.metaKey) && canUndo) {
        e.preventDefault();
        onUndo();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [selected, remove, canUndo, onUndo]);

  const frameAt = (clientX: number) => {
    const r = lane.current!.getBoundingClientRect();
    return Math.round(clamp((clientX - r.left) / r.width, 0, 1) * last);
  };

  const dragTo = (e: React.PointerEvent) => {
    if (!drag || !width) return;
    const dx = e.clientX - drag.x;
    if (!drag.moved && Math.abs(dx) < 3) return;
    const by = Math.round((dx / width) * last);
    const reach = (SNAP_PX / width) * last;
    const marks = [0, durationInFrames, playhead.frame, ...beats.map((b) => b.from),
      ...clips.filter((c) => c.id !== drag.from.id).flatMap((c) => [c.at, c.at + c.len])];
    /** The nearest mark within reach, and how far it is (Infinity when none is). */
    const snap = (f: number) => {
      let best = f;
      let gap = Infinity;
      for (const m of marks) {
        const g = Math.abs(m - f);
        if (g <= reach && g < gap) {
          gap = g;
          best = m;
        }
      }
      return { to: best, gap };
    };
    const o = drag.from;
    const least = Math.max(2, Math.round(fps / 10));
    let clip: Clip;
    if (drag.mode === "move") {
      const head = snap(o.at + by);
      const tail = snap(o.at + o.len + by);
      const at = head.gap <= tail.gap ? head.to : tail.to - o.len;
      clip = { ...o, at: clamp(at, 0, durationInFrames - 1) };
    } else if (drag.mode === "left") {
      const at = clamp(snap(o.at + by).to, Math.max(0, o.at - Math.floor(o.in * fps)), o.at + o.len - least);
      const moved = at - o.at;
      clip = { ...o, at, in: round3(Math.max(0, o.in + moved / fps)), len: o.len - moved };
    } else {
      const seconds = lengths.get(o.file);
      const room = seconds === undefined ? Infinity : Math.floor((seconds - o.in) * fps);
      const end = clamp(snap(o.at + o.len + by).to, o.at + least, Math.min(o.at + room, durationInFrames));
      clip = { ...o, len: Math.max(1, end - o.at) };
    }
    setDrag({ ...drag, clip, moved: true });
  };

  const drop = () => {
    if (!drag) return;
    setDrag(null);
    const { from, clip } = drag;
    if (drag.moved && (clip.at !== from.at || clip.len !== from.len || clip.in !== from.in)) onCommit(change(from.id, clip));
  };

  return (
    <div className="music">
      <div className="mixbar">
        <span className="eyebrow">Music</span>
        <button className="small" onClick={() => picker.current?.click()} title="Add a sound file from this computer at the playhead">Add music</button>
        <input ref={picker} type="file" multiple accept="audio/*,.mp3,.wav,.m4a,.aac,.ogg,.flac" style={{ display: "none" }}
          onChange={(e) => {
            const files = [...(e.target.files ?? [])];
            e.target.value = "";
            if (files.length) onAdd(files, playhead.frame);
          }} />
        <label title="The reel's own sound: voiceover, pops, effects. 100% is the reel as it was mixed.">
          Reel audio
          <input type="range" min={0} max={2} step={0.01} value={reel}
            onChange={(e) => onReel(Number(e.target.value), false)}
            onPointerUp={(e) => {
              onReel(reel, true);
              e.currentTarget.blur();
            }}
            onKeyUp={() => onReel(reel, true)} />
          <b>{Math.round(reel * 100)}%</b>
        </label>
        <label title={sel ? "How loud this clip plays" : "How loud the music plays (every clip on the lane together). Under a voiceover it sits near 10%."}>
          {sel ? "This clip" : "Music"}
          <input type="range" min={0} max={100} step={0.5} value={toSlider(musicLevel)} disabled={!clips.length}
            onPointerDown={() => (balance.current = clips)}
            onChange={(e) => onPreview(withMusic(fromSlider(Number(e.target.value))))}
            onPointerUp={(e) => {
              balance.current = null;
              onCommit(clips);
              e.currentTarget.blur();
            }}
            onKeyUp={() => onCommit(clips)} />
          <b>{Math.round(musicLevel * 100)}%</b>
        </label>
        {sel ? (
          <>
            <span className="name" title={sel.file}>{sel.file.replace(/\.[^.]+$/, "")}</span>
            <span className="chip t" title="Where it starts on the reel">{timeLabel(sel.at, fps)}</span>
            {(["fadeIn", "fadeOut"] as const).map((side) => (
              <label key={side} title={side === "fadeIn" ? "Seconds to rise from silence" : "Seconds to fall to silence"}>
                {side === "fadeIn" ? "Fade in" : "Fade out"}
                <input type="number" min={0} step={0.1} key={`${sel.id}-${sel[side]}`} defaultValue={round3(sel[side] / fps)}
                  onKeyDown={(e) => e.key === "Enter" && e.currentTarget.blur()}
                  onBlur={(e) => {
                    const frames = clamp(Math.round((Number(e.target.value) || 0) * fps), 0, sel.len);
                    if (frames !== sel[side]) onCommit(change(sel.id, { [side]: frames }));
                  }} />
                s
              </label>
            ))}
            <SplitButton clip={sel} fps={fps} onSplit={(a, b) => onCommit(clips.flatMap((c) => (c.id === sel.id ? [a, b] : [c])))} />
            <button className="small" onClick={() => remove(sel.id)}>Remove</button>
          </>
        ) : (
          <span className="tip">
            {clips.length ? "Click a clip for its own volume and fades. Drag it to move it, drag its ends to trim." : "Drop a music file on the lane, or press Add music."}
          </span>
        )}
        <span className="gap" />
        <button className="small" disabled={!canUndo} onClick={onUndo} title="Ctrl+Z">Undo</button>
      </div>

      <div
        ref={lane}
        className={`lane${over ? " over" : ""}`}
        style={{ height: count * ROW + 4 }}
        onPointerDown={(e) => {
          scrubbing.current = true;
          e.currentTarget.setPointerCapture(e.pointerId);
          onSelect(null);
          onSeek(frameAt(e.clientX));
        }}
        onPointerMove={(e) => scrubbing.current && onSeek(frameAt(e.clientX))}
        onPointerUp={() => (scrubbing.current = false)}
        onDragOver={(e) => {
          if (![...e.dataTransfer.types].includes("Files")) return;
          e.preventDefault();
          e.dataTransfer.dropEffect = "copy";
          setOver(true);
        }}
        onDragLeave={() => setOver(false)}
        onDrop={(e) => {
          e.preventDefault();
          setOver(false);
          onAdd([...e.dataTransfer.files], frameAt(e.clientX));
        }}
      >
        {!shown.length ? <span className="blank">{over ? "Let go to add it here" : "No music yet"}</span> : null}
        {shown.map((c) => (
          <div
            key={c.id}
            className={`clip${c.id === selected ? " on" : ""}${drag?.from.id === c.id && drag.moved ? " moving" : ""}`}
            title={`${c.file}\n${timeLabel(c.at, fps)} to ${timeLabel(c.at + c.len, fps)}, ${Math.round(c.volume * 100)}%`}
            style={{ left: `${(c.at / last) * 100}%`, width: `${(c.len / last) * 100}%`, top: 2 + (row.get(c.id) ?? 0) * ROW }}
            onPointerDown={(e) => {
              e.stopPropagation();
              e.currentTarget.setPointerCapture(e.pointerId);
              onSelect(c.id);
              const grip = (e.target as HTMLElement).dataset.grip as Drag["mode"] | undefined;
              setDrag({ mode: grip ?? "move", x: e.clientX, from: c, clip: c, moved: false });
            }}
            onPointerMove={dragTo}
            onPointerUp={drop}
            onPointerCancel={drop}
          >
            <WaveShape clip={c} fps={fps} width={(c.len / last) * width} />
            <span className="label">{c.file.replace(/\.[^.]+$/, "")}</span>
            <i className="grip" data-grip="left" />
            <i className="grip r" data-grip="right" />
          </div>
        ))}
        <LaneHead last={last} />
      </div>
      {late && !plays ? (
        <div className="problem">This reel's code doesn't play studio music yet, so music placed here won't be in the preview or the render. Ask Claude to register it through reel-kit's Composition.</div>
      ) : null}
    </div>
  );
};
