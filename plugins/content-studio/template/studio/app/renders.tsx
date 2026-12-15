// Renders panel: the Render button with progress, the reel's kept versions, and Before / After.
// Cleanup: the disk cleanup window.
import React, { useEffect, useState } from "react";
import { type Info, type RenderJob, api, megabytes } from "./shared";

export const RendersPanel: React.FC<{
  title: string;
  isReel: boolean;
  isStill: boolean;
  info: Info | null;
  job: RenderJob | undefined;
  last: RenderJob | null;
  compare: string | null;
  onRender: () => void;
  onStop: () => void;
  onCompare: (file: string | null) => void;
}> = ({ title, isReel, isStill, info, job, last, compare, onRender, onStop, onCompare }) => {
  const versions = [...(info?.versions ?? [])].reverse();
  const where = isReel
    ? `Saves ${title} v${Math.max(0, ...versions.map((v) => v.n)) + 1}.mp4 in the reel's folder. Earlier versions are kept.`
    : isStill
      ? info?.coverOf ? `Saves ${info.coverOf.title} cover.png in the reel's folder and keeps the one it replaces.` : "Saves a PNG in the out folder."
      : "Saves an mp4 in the out folder.";
  return (
    <div className="scroll">
      <div className="card plain">
        <div className="eyebrow">{isStill ? "Save the picture" : "Render"}</div>
        {job ? (
          <>
            <div className="bar"><i style={{ width: `${Math.round(job.pct * 100)}%` }} /></div>
            <div className="working" style={{ borderTop: 0, paddingTop: 0 }}>
              <i />
              <span className="what">{job.state === "queued" ? "Waiting in line" : job.status}</span>
              <button className="small" onClick={onStop}>Stop</button>
            </div>
          </>
        ) : (
          <>
            <button className="primary" style={{ width: "100%" }} onClick={onRender}>{isStill ? "Save cover PNG" : isReel ? "Render next version" : "Render"}</button>
            <p className="hint" style={{ textAlign: "left" }}>{where} You get a Windows notification when it's done.</p>
          </>
        )}
        {!job && last ? <div className={`reply${last.state === "done" ? "" : " need"}`}>{last.status}</div> : null}
      </div>

      {isReel ? (
        <div className="card plain">
          <div className="eyebrow">Versions</div>
          {versions.map((v) => (
            <div key={v.file} className="version">
              <div className="chips">
                <span className="chip t">v{v.n}</span>
                <span className="chip">{v.at.replace("T", " ").slice(0, 16)}</span>
                <button className={`small${compare === v.file ? " primary" : ""}`} onClick={() => onCompare(compare === v.file ? null : v.file)}>
                  {compare === v.file ? "Hide" : "Before / After"}
                </button>
              </div>
              {v.notes ? <p>{v.notes}</p> : null}
            </div>
          ))}
          {!versions.length ? <p className="hint">No rendered version yet.</p> : null}
        </div>
      ) : null}
    </div>
  );
};

type Group = { reel: string; key: string; files: { path: string; name: string; size: number; kind: "copy" | "footage" }[] };

export const Cleanup: React.FC<{ onClose: () => void }> = ({ onClose }) => {
  const [groups, setGroups] = useState<Group[] | null>(null);
  const [picked, setPicked] = useState<Set<string>>(new Set());
  const [asking, setAsking] = useState(false);
  const [message, setMessage] = useState("");

  const show = (list: Group[]) => {
    setGroups(list);
    // Staged copies are safe to bin (the originals stay in the reel's footage); footage is his call.
    setPicked(new Set(list.flatMap((g) => g.files.filter((f) => f.kind === "copy").map((f) => f.path))));
  };
  useEffect(() => {
    api<{ groups: Group[] }>("/api/cleanup").then((d) => show(d.groups)).catch((err: Error) => setMessage(err.message));
  }, []);

  const all = groups?.flatMap((g) => g.files) ?? [];
  const total = all.filter((f) => picked.has(f.path)).reduce((sum, f) => sum + f.size, 0);
  const toggle = (paths: string[], on: boolean) => {
    const next = new Set(picked);
    for (const p of paths) {
      if (on) next.add(p);
      else next.delete(p);
    }
    setPicked(next);
    setAsking(false);
  };
  const bin = () => {
    setAsking(false);
    api<{ moved: number; groups: Group[] }>("/api/cleanup", { paths: [...picked] })
      .then((d) => {
        show(d.groups);
        setMessage(`Moved ${d.moved} files to the Recycle Bin.`);
      })
      .catch((err: Error) => setMessage(err.message));
  };

  const section = (g: Group, kind: "copy" | "footage", label: string, why: string) => {
    const files = g.files.filter((f) => f.kind === kind);
    if (!files.length) return null;
    const paths = files.map((f) => f.path);
    const on = paths.every((p) => picked.has(p));
    return (
      <details className="clean">
        <summary>
          <input type="checkbox" checked={on} onClick={(e) => e.stopPropagation()} onChange={(e) => toggle(paths, e.target.checked)} />
          <span className="name">{label}: {files.length} files</span>
          <span className="size">{megabytes(files.reduce((sum, f) => sum + f.size, 0))}</span>
        </summary>
        <p className="hint" style={{ textAlign: "left" }}>{why}</p>
        {files.map((f) => (
          <label key={f.path} className="lib">
            <input type="checkbox" checked={picked.has(f.path)} onChange={(e) => toggle([f.path], e.target.checked)} />
            <span className="name" title={f.path}>{f.name}</span>
            <span className="size">{megabytes(f.size)}</span>
          </label>
        ))}
      </details>
    );
  };

  return (
    <div className="modal" onClick={onClose}>
      <div className="sheet" onClick={(e) => e.stopPropagation()}>
        <div className="top">
          <h1>Disk cleanup</h1>
          <span className="meta">{groups ? `${megabytes(all.reduce((sum, f) => sum + f.size, 0))} could go` : "Looking"}</span>
          <button className="small" style={{ marginLeft: "auto" }} onClick={onClose}>Close</button>
        </div>
        {message ? <div className="reply">{message}</div> : null}
        <div className="scroll" style={{ padding: 0 }}>
          {groups?.map((g) => (
            <div key={g.key} className="card plain">
              <div className="eyebrow">{g.reel}</div>
              {section(g, "copy", "Extra copies", "Copies made for rendering that the reel no longer plays. The originals stay in the reel's footage folder.")}
              {section(g, "footage", "Not in the current cut", "Clips and stills the latest cut doesn't use. Rendered versions still play, but re-editing an old version would need them.")}
            </div>
          ))}
          {groups && !groups.length ? <div className="empty" style={{ marginTop: 40 }}>Nothing to clean up.</div> : null}
        </div>
        <div className="foot">
          {asking ? (
            <div className="row" style={{ marginTop: 0 }}>
              <span className="hint" style={{ flex: 1, textAlign: "left" }}>Move {picked.size} files ({megabytes(total)}) to the Recycle Bin?</span>
              <button className="small primary" onClick={bin}>Yes, move them</button>
              <button className="small" onClick={() => setAsking(false)}>Cancel</button>
            </div>
          ) : (
            <button className="primary" disabled={!picked.size} onClick={() => setAsking(true)}>
              Move {picked.size} files to the Recycle Bin ({megabytes(total)})
            </button>
          )}
          <div className="hint">Nothing is deleted outright. You can restore anything from the Windows Recycle Bin.</div>
        </div>
      </div>
    </div>
  );
};
