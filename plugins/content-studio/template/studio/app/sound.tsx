// Sound panel: the sound library (uploads and ElevenLabs sound effects) for every reel, and for a
// Content Studio reel its levels and one-shot sound effects. Music goes on the lane under the
// timeline (music.tsx); "Add to timeline" here puts a library sound there at the playhead.
// Every change saves at once and the preview replays it.
import React, { useCallback, useEffect, useRef, useState } from "react";
import { type LibrarySound, type Sound, api, megabytes, playhead, timeLabel } from "./shared";

/** `sound` is null on a reel that isn't a Content Studio reel: it has the library and the lane, no levels. */
type State = { sound: Sound | null; library: LibrarySound[]; eleven: boolean };

/** A 0-200% level. It shows the number while dragging and saves when let go. */
const Level: React.FC<{ label: string; value: number; onSave: (value: number) => void }> = ({ label, value, onSave }) => {
  const [live, setLive] = useState(value);
  useEffect(() => setLive(value), [value]);
  const commit = () => live !== value && onSave(live);
  return (
    <label className="level">
      <span>{label}</span>
      <input type="range" min={0} max={2} step={0.01} value={live} onChange={(e) => setLive(Number(e.target.value))}
        onPointerUp={commit} onKeyUp={commit} onBlur={commit} />
      <b>{Math.round(live * 100)}%</b>
    </label>
  );
};

export const SoundPanel: React.FC<{
  reelKey: string;
  fps: number;
  /** Changes when the music lane added a file to the library. */
  stamp: number;
  onSeek: (frame: number) => void;
  onAddMusic: (file: string) => void;
}> = ({ reelKey, fps, stamp, onSeek, onAddMusic }) => {
  const [state, setState] = useState<State | null>(null);
  const [error, setError] = useState("");
  const [prompt, setPrompt] = useState("");
  const [seconds, setSeconds] = useState(0);
  const [making, setMaking] = useState(false);
  const [playing, setPlaying] = useState("");
  const audio = useRef<HTMLAudioElement | null>(null);

  useEffect(() => {
    setState(null);
    api<State>(`/api/sound?key=${encodeURIComponent(reelKey)}`).then(setState).catch((err: Error) => setError(err.message));
    return () => audio.current?.pause();
  }, [reelKey]);
  useEffect(() => {
    if (!stamp) return;
    api<State>(`/api/sound?key=${encodeURIComponent(reelKey)}`).then((d) => setState((old) => (old ? { ...old, library: d.library } : old))).catch(() => undefined);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [stamp]);

  const save = useCallback((sound: Sound) => {
    setState((old) => (old ? { ...old, sound } : old));
    api<{ sound: Sound; library: LibrarySound[] }>("/api/sound", { key: reelKey, sound })
      .then((d) => setState((old) => (old ? { ...old, ...d } : old)))
      .catch((err: Error) => setError(err.message));
  }, [reelKey]);

  if (!state) return <div className="scroll"><div className="empty" style={{ marginTop: 40 }}>{error || "Opening the sound settings"}</div></div>;
  const { sound, library, eleven } = state;

  const listen = (file: string) => {
    audio.current?.pause();
    if (playing === file) return setPlaying("");
    const player = new Audio(`/studio/sounds/${encodeURIComponent(file)}`);
    player.onended = () => setPlaying("");
    player.play().catch(() => setPlaying(""));
    audio.current = player;
    setPlaying(file);
  };

  const generate = () => {
    setMaking(true);
    setError("");
    api<{ file: string; library: LibrarySound[] }>("/api/sound/generate", { text: prompt, seconds })
      .then((d) => {
        setState((old) => (old ? { ...old, library: d.library } : old));
        listen(d.file);
      })
      .catch((err: Error) => setError(err.message))
      .finally(() => setMaking(false));
  };

  const upload = (file: File | undefined) => {
    if (!file) return;
    setError("");
    fetch(`/api/sound/upload?name=${encodeURIComponent(file.name)}`, { method: "POST", body: file })
      .then(async (res) => {
        const data = await res.json();
        if (!res.ok) throw new Error(data.error);
        setState((old) => (old ? { ...old, library: data.library } : old));
      })
      .catch((err: Error) => setError(err.message));
  };

  const remove = (file: string) => {
    api<{ library: LibrarySound[] }>("/api/sound/remove", { file })
      .then((d) => setState((old) => (old ? { ...old, library: d.library } : old)))
      .catch((err: Error) => setError(err.message));
  };

  return (
    <div className="scroll">
      {error ? <div className="problem">{error}</div> : null}

      {sound ? (
      <div className="card plain">
        <div className="eyebrow">Levels</div>
        <Level label="Voiceover" value={sound.vo} onSave={(vo) => save({ ...sound, vo })} />
        <Level label="Card pops" value={sound.pops} onSave={(pops) => save({ ...sound, pops })} />
        {sound.music ? <Level label="Music bed" value={sound.music.volume} onSave={(volume) => save({ ...sound, music: { ...sound.music!, volume } })} /> : null}
        <p className="hint">Music on the lane under the timeline has its own volume: click a clip there.</p>
      </div>
      ) : null}

      {sound?.music ? (
      <div className="card plain">
        <div className="eyebrow">Music bed (under the whole reel)</div>
          <>
            <p className="file">{sound.music.file}</p>
            <label className="level">
              <span>Start at</span>
              <input type="number" min={0} step={0.5} defaultValue={sound.music.in} key={sound.music.file}
                onBlur={(e) => save({ ...sound, music: { ...sound.music!, in: Math.max(0, Number(e.target.value) || 0) } })} />
              <b>sec</b>
            </label>
            <div className="row">
              <button className="small" onClick={() => listen(sound.music!.file)}>{playing === sound.music.file ? "Stop" : "Listen"}</button>
              <button className="small" onClick={() => save({ ...sound, music: null })}>Take off</button>
            </div>
          </>
      </div>
      ) : null}

      {sound ? (
      <div className="card plain">
        <div className="eyebrow">Sound effects on this reel</div>
        {sound.sfx.length ? sound.sfx.map((s, i) => (
          <div key={`${s.file}-${s.at}-${i}`} className="sfx">
            <button className="chip t" onClick={() => onSeek(s.at)}>{timeLabel(s.at, fps)}</button>
            <span className="name" title={s.file}>{s.file}</span>
            <input type="range" min={0} max={2} step={0.05} defaultValue={s.volume} title="Volume"
              onPointerUp={(e) => save({ ...sound, sfx: sound.sfx.map((x, j) => (j === i ? { ...x, volume: Number((e.target as HTMLInputElement).value) } : x)) })} />
            <button className="small" onClick={() => save({ ...sound, sfx: sound.sfx.filter((_, j) => j !== i) })}>Remove</button>
          </div>
        )) : <p className="hint">None. Move the playhead to the moment, then press Effect here on a library sound.</p>}
      </div>
      ) : null}

      {eleven ? (
      <div className="card plain">
        <div className="eyebrow">Make a sound effect with ElevenLabs</div>
            <textarea placeholder="Describe it: short cinematic whoosh, deep bass hit, soft paper slide" value={prompt} onChange={(e) => setPrompt(e.target.value)} />
            <div className="row">
              <select value={seconds} onChange={(e) => setSeconds(Number(e.target.value))} title="Length">
                <option value={0}>Auto length</option>
                {[0.5, 1, 2, 3, 5, 10, 20, 30].map((s) => <option key={s} value={s}>{s} sec</option>)}
              </select>
              <button className="small primary" disabled={making || !prompt.trim()} onClick={generate}>{making ? "Making it" : "Generate"}</button>
            </div>
            <p className="hint">Uses your ElevenLabs credits. It lands in the library below and plays once.</p>
      </div>
      ) : null}

      <div className="card plain">
        <div className="eyebrow">Sound library</div>
        <label className="upload">
          <input type="file" accept="audio/*,.mp3,.wav,.m4a" onChange={(e) => { upload(e.target.files?.[0]); e.target.value = ""; }} />
          <span>Add a sound from this computer</span>
        </label>
        {library.map((s) => (
          <div key={s.file} className="lib">
            <span className="name" title={s.file}>{s.file}</span>
            <span className="size">{megabytes(s.size)}</span>
            <div className="row">
              <button className="small" onClick={() => listen(s.file)}>{playing === s.file ? "Stop" : "Listen"}</button>
              <button className="small primary" title="Put it on the music lane, starting at the playhead" onClick={() => onAddMusic(s.file)}>Add to timeline</button>
              {sound ? (
                <button className="small" title="Play it once from the playhead, at full length"
                  onClick={() => save({ ...sound, sfx: [...sound.sfx, { file: s.file, at: playhead.frame, volume: 1 }] })}>Effect here</button>
              ) : null}
              <button className="small" onClick={() => remove(s.file)}>Bin</button>
            </div>
          </div>
        ))}
        {!library.length ? <p className="hint">Empty. Generate a sound above or add one from this computer.</p> : null}
      </div>
    </div>
  );
};
