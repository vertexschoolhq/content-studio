"""Tighten a Shorts voiceover: shrink pauses, speed up slightly, set loudness.

Usage: python tighten_vo.py IN.mp3 OUT.mp3 [--tempo 1.08] [--long 0.40] [--short 0.22]
       [--payoff 0.6] [--split 0.6] [--noise -35] [--min 0.25] [--lufs -14] [--no-payoff]
"""
import argparse, re, subprocess

def run(cmd):
    return subprocess.run(cmd, capture_output=True, text=True)

def duration(path):
    return float(run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                      "-of", "csv=p=0", path]).stdout.strip())

def silences(path, noise, min_d):
    log = run(["ffmpeg", "-hide_banner", "-i", path, "-af",
               f"silencedetect=noise={noise}dB:d={min_d}", "-f", "null", "-"]).stderr
    starts = [float(x) for x in re.findall(r"silence_start: ([\d.]+)", log)]
    ends = [float(x) for x in re.findall(r"silence_end: ([\d.]+)", log)]
    return list(zip(starts, ends))

def main():
    p = argparse.ArgumentParser()
    p.add_argument("src"); p.add_argument("out")
    p.add_argument("--tempo", type=float, default=1.08)
    p.add_argument("--long", type=float, default=0.40, help="pause kept at sentence ends")
    p.add_argument("--short", type=float, default=0.22, help="pause kept at commas")
    p.add_argument("--payoff", type=float, default=0.6, help="pause kept before the last line")
    p.add_argument("--split", type=float, default=0.6, help="original pauses this long or longer count as sentence ends")
    p.add_argument("--noise", type=float, default=-35)
    p.add_argument("--min", type=float, default=0.25, help="shortest pause to touch")
    p.add_argument("--lufs", type=float, default=-14)
    p.add_argument("--no-payoff", action="store_true", help="treat the last pause like any other")
    a = p.parse_args()

    total = duration(a.src)
    allsil = silences(a.src, a.noise, a.min)
    # Silence touching the file edges is trimmed: the voice starts right away (the creator, Hades 3D,
    # 2026-11-04: "it needs to start immediately") and ends with a short tail.
    lead = next((e for s, e in allsil if s <= 0.05), 0.0)
    tail = next((s for s, e in allsil if e >= total - 0.05 and s > lead), total)
    start, end = max(0.0, lead - 0.05), min(total, tail + 0.15)
    sil = [(s, e) for s, e in allsil if s > 0.05 and e < total - 0.05]

    cuts, pos, kinds = [], start, {"sentence": 0, "comma": 0, "payoff": 0}
    for i, (s, e) in enumerate(sil):
        d = e - s
        if i == len(sil) - 1 and not a.no_payoff:
            keep, k = a.payoff, "payoff"
        elif d >= a.split:
            keep, k = a.long, "sentence"
        else:
            keep, k = a.short, "comma"
        keep = min(keep, d)
        kinds[k] += 1
        cuts.append((pos, s + keep / 2)); pos = e - keep / 2
    cuts.append((pos, end))

    parts = [f"[0:a]atrim={x:.4f}:{y:.4f},asetpts=PTS-STARTPTS[p{i}]" for i, (x, y) in enumerate(cuts)]
    chain = "".join(f"[p{i}]" for i in range(len(cuts)))
    graph = (";".join(parts) + f";{chain}concat=n={len(cuts)}:v=0:a=1,"
             f"atempo={a.tempo},loudnorm=I={a.lufs}:TP=-1.5:LRA=11[o]")
    r = run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", a.src,
             "-filter_complex", graph, "-map", "[o]", "-ar", "44100", "-b:a", "192k", a.out])
    if r.returncode:
        raise SystemExit(r.stderr)

    removed = sum(e - s for s, e in sil)
    print(f"in:  {total:.1f} s, {len(sil)} pauses ({removed:.1f} s of silence)")
    print(f"     {kinds['sentence']} sentence ends -> {a.long}s, {kinds['comma']} commas -> {a.short}s, "
          f"{kinds['payoff']} payoff -> {a.payoff}s")
    print(f"out: {duration(a.out):.1f} s at {a.tempo}x, {a.lufs} LUFS -> {a.out}")

if __name__ == "__main__":
    main()
