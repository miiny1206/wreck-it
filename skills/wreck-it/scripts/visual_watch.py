#!/usr/bin/env python3
"""Flag frames a user would see as a flash: near-solid white or black frames inside a recording.

A screenshot can't show a flash after the splash screen: QA once saw a white flash on both platforms
while every piece of our evidence was a PNG. Run this on every recording of a launch, a screen
transition or an animation. Exit 1 when it finds a flash, so a row can't be Pass by accident.

  visual_watch.py <video> [--skip-start 0.0] [--skip-end 0.0] [--min-frames 1]
"""
import argparse
import re
import subprocess
import sys


def frames(video):
    cmd = ["ffmpeg", "-hide_banner", "-nostats", "-i", video, "-vf",
           "signalstats,metadata=print:file=-", "-f", "null", "-"]
    out = subprocess.run(cmd, capture_output=True, text=True).stdout
    cur = {}
    for line in out.splitlines():
        m = re.match(r"frame:\s*\d+\s+pts:\s*\S+\s+pts_time:([\d.]+)", line)
        if m:
            if cur:
                yield cur
            cur = {"t": float(m.group(1))}
            continue
        m = re.match(r"lavfi\.signalstats\.(YAVG|YLOW|YHIGH)=([\d.]+)", line)
        if m:
            cur[m.group(1)] = float(m.group(2))
    if cur:
        yield cur


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("video")
    ap.add_argument("--skip-start", type=float, default=0.0, help="seconds to ignore at the start (e.g. home screen before tap)")
    ap.add_argument("--skip-end", type=float, default=0.0)
    ap.add_argument("--min-frames", type=int, default=1)
    a = ap.parse_args()
    fs = [f for f in frames(a.video) if "YAVG" in f]
    if not fs:
        sys.exit(f"no frames read from {a.video}")
    end = fs[-1]["t"] - a.skip_end
    hits, run = [], []
    for f in fs:
        flat = f.get("YHIGH", 255) - f.get("YLOW", 0) < 24
        kind = "white" if flat and f["YAVG"] > 225 else "black" if flat and f["YAVG"] < 25 else None
        if kind and a.skip_start <= f["t"] <= end:
            if run and run[-1][1] != kind:
                hits.append(run)
                run = []
            run.append((f["t"], kind))
        elif run:
            hits.append(run)
            run = []
    if run:
        hits.append(run)
    hits = [r for r in hits if len(r) >= a.min_frames]
    print(f"{a.video}: {len(fs)} frames, {fs[-1]['t']:.2f}s")
    for r in hits:
        print(f"FLASH {r[0][1]} {r[0][0]:.3f}s to {r[-1][0]:.3f}s ({len(r)} frames)")
    if hits:
        sys.exit(1)
    print("no flash")


if __name__ == "__main__":
    main()
