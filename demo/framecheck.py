"""Check a recorded replay for empty or flickering viewport frames.

    python demo/framecheck.py video/scene1_1920x1080.mp4 [--from 15 --to 30] [--fps 10]

Extracts frames with ffmpeg (default 10 fps), crops the 3D viewport and counts
the pixels that belong to geometry: the grey part, red fault marks and outlines,
and the blue tool and truth. The grid and the background are darker than any of
those, so a frame that shows only the grid counts as empty. Labels are DOM boxes
and small; the threshold sits well above what they cover.

The viewport rectangle comes from record.py's sidecar (<video>.json) when it
exists, otherwise from the layout defaults below.
"""
from __future__ import annotations

import sys, pathlib  # noqa: E401
sys.path.append(str(pathlib.Path(__file__).resolve().parents[1]))
import nopopup  # noqa: E402

nopopup.on()  # L05: no crash popups in unattended runs; before any other import

import json
import os
import subprocess
import sys

import imageio_ffmpeg
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
# viewport rectangles measured in the record layouts (x, y, w, h) and the title block to skip
DEFAULT_RECT = {(1920, 1080): ((288, 211, 1216, 807), (1240, 880, 264, 138)),
                (1080, 1350): ((0, 225, 1080, 660), None)}
EMPTY_FRACTION = 0.004          # below 0.4 % geometry pixels the viewport counts as empty


def classify(rgb):
    r, g, b = (rgb[..., k].astype(np.int16) for k in range(3))
    mx = np.maximum(np.maximum(r, g), b)
    grey = (np.abs(r - g) < 22) & (np.abs(g - b) < 26) & (mx >= 85)
    red = (r > 140) & (r - g > 60)
    blue = (b > 150) & (b - r > 25)
    return int(grey.sum()), int(red.sum()), int(blue.sum())


def frames(path, fps, t0, t1):
    ff = imageio_ffmpeg.get_ffmpeg_exe()
    info = subprocess.run([ff, "-i", path], capture_output=True, text=True).stderr
    w, h = next(map(int, tok.split("x")) for line in info.splitlines() if "Video:" in line
                for tok in line.replace(",", " ").split() if tok.count("x") == 1 and tok.split("x")[0].isdigit()
                and tok.split("x")[1].isdigit())
    args = [ff, "-loglevel", "error"]
    if t0 is not None:
        args += ["-ss", str(t0)]
    args += ["-i", path]
    if t1 is not None:
        args += ["-t", str(t1 - (t0 or 0))]
    args += ["-vf", f"fps={fps}", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"]
    p = subprocess.Popen(args, stdout=subprocess.PIPE)
    n = 0
    while True:
        buf = p.stdout.read(w * h * 3)
        if len(buf) < w * h * 3:
            break
        yield n, (t0 or 0) + n / fps, np.frombuffer(buf, np.uint8).reshape(h, w, 3), (w, h)
        n += 1
    p.wait()


def check(path, fps=10, t0=None, t1=None, quiet=False):
    side = os.path.splitext(path)[0] + ".json"
    meta = json.load(open(side)) if os.path.exists(side) else None
    rows = []
    for n, t, img, (w, h) in frames(path, fps, t0, t1):
        if meta:
            k = min(int(round(t * meta["fps"])), len(meta["frames"]) - 1)
            fr = meta["frames"][k]
            x, y, rw, rh = (int(round(v)) for v in fr["viewport"])
            skip = fr.get("skip")
            step = fr["step"]
        else:
            (x, y, rw, rh), skip = DEFAULT_RECT[(w, h)]
            step = None
        crop = img[y:y + rh, x:x + rw].copy()
        if skip:
            sx, sy, sw, sh = (int(round(v)) for v in skip)
            crop[max(sy - y, 0):sy - y + sh, max(sx - x, 0):sx - x + sw] = 0
        g, r, b = classify(crop)
        frac = (g + r + b) / crop[..., 0].size
        rows.append({"frame": n, "t": round(t, 2), "step": step, "grey": g, "red": r, "blue": b,
                     "fraction": round(frac, 4), "empty": frac < EMPTY_FRACTION})
    if not quiet:
        for row in rows:
            print(f"{row['frame']:4d} t={row['t']:6.2f}s step={row['step']} grey={row['grey']:7d} red={row['red']:6d} "
                  f"blue={row['blue']:6d} geometry={row['fraction'] * 100:5.2f}%{'  EMPTY' if row['empty'] else ''}")
    return rows


def main():
    a = sys.argv[1:]
    path = a[0] if os.path.isabs(a[0]) else os.path.join(HERE, a[0])
    opt = lambda k, d=None: float(a[a.index(k) + 1]) if k in a else d
    rows = check(path, fps=opt("--fps", 10), t0=opt("--from"), t1=opt("--to"))
    empty = [r["frame"] for r in rows if r["empty"]]
    print(f"{len(rows)} frames checked, {len(empty)} empty: {empty}")


if __name__ == "__main__":
    main()
