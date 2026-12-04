#!/usr/bin/env python3
"""Flag frames a user would see as a flash: near-solid white or black frames inside a recording.

A screenshot can't show a flash after the splash screen: QA once saw a white flash on both platforms
while every piece of our evidence was a PNG. Run this on every recording of a launch, a screen
transition or an animation. Exit 1 when it finds a flash, so a row can't be Pass by accident.

  visual_watch.py <video> [--skip-start 0.0] [--skip-end 0.0] [--min-frames 1] [--max-seconds 0.6]

A flash is short and sits between frames with content: a run of near-solid frames with a non-solid frame
on both sides, no longer than --max-seconds, and a jump in brightness against a neighbour. A screen that
stays plain (a white page with little on it, a blank state) is a screen, not a flash: it is printed as
HOLD and does not fail.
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
        m = re.match(r"lavfi\.signalstats\.(YAVG|YLOW|YHIGH|YDIF)=([\d.]+)", line)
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
    ap.add_argument("--max-seconds", type=float, default=0.6, help="longer plain runs are a screen, not a flash")
    a = ap.parse_args()
    fs = [f for f in frames(a.video) if "YAVG" in f]
    if not fs:
        sys.exit(f"no frames read from {a.video}")
    end = fs[-1]["t"] - a.skip_end

    def solid(f):
        flat = f.get("YHIGH", 255) - f.get("YLOW", 0) < 24
        return "white" if flat and f["YAVG"] > 225 else "black" if flat and f["YAVG"] < 25 else None

    runs, i = [], 0  # [first index, last index, kind]
    while i < len(fs):
        k = solid(fs[i])
        if not k:
            i += 1
            continue
        j = i
        while j + 1 < len(fs) and solid(fs[j + 1]) == k:
            j += 1
        runs.append((i, j, k))
        i = j + 1
    hits, holds = [], []
    for i, j, k in runs:
        if not (a.skip_start <= fs[i]["t"] <= end):
            continue
        before = fs[i - 1] if i > 0 else None
        after = fs[j + 1] if j + 1 < len(fs) else None
        last = after["t"] if after else fs[j]["t"]
        secs = last - fs[i]["t"]
        # how much the picture changes going into and out of the run: YDIF is the mean absolute difference
        # from the previous frame. A white flash between light-themed screens barely moves the average or
        # the 10th/90th percentiles, but every pixel of the content it hides changes
        jump = max([abs(n["YAVG"] - fs[i]["YAVG"]) for n in (before, after) if n] +
                   [fs[i].get("YDIF", 0)] + ([after.get("YDIF", 0)] if after else []))
        r = [(fs[x]["t"], k) for x in range(i, j + 1)]
        if before and after and secs <= a.max_seconds:
            if jump >= 6 and len(r) >= a.min_frames:
                hits.append(r)
            else:
                print(f"CANDIDATE {k} {r[0][0]:.3f}s ({len(r)} frames, change {jump:.1f}): short, between content, "
                      f"too faint or too short to count; look at it")
        else:
            holds.append((r, secs))
    print(f"{a.video}: {len(fs)} frames, {fs[-1]['t']:.2f}s")
    for r in hits:
        print(f"FLASH {r[0][1]} {r[0][0]:.3f}s to {r[-1][0]:.3f}s ({len(r)} frames)")
    for r, secs in holds:
        print(f"HOLD {r[0][1]} {r[0][0]:.3f}s for {secs:.2f}s ({len(r)} frames): a plain screen, not a flash")
    if hits:
        sys.exit(1)
    print("no flash")


if __name__ == "__main__":
    main()
