"""Record each scene's full replay as MP4 (H.264), frame-exact at 60 fps.

    python demo/record.py                 (needs playwright, chromium and imageio-ffmpeg)
    python demo/record.py --scenes 2      (one scene)

Writes demo/video/scene<N>_1920x1080.mp4 and scene<N>_1080x1350.mp4. The page
is opened with ?record=1: all its timers and tweens then run on a virtual
clock, and this script advances that clock by exactly 1/60 s per frame
(17, 17, 16 ms), draws, and pipes a screenshot to ffmpeg. Wall-clock render
speed therefore does not affect timing.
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
import time

import imageio_ffmpeg
from playwright.sync_api import sync_playwright

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from shoot import serve  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "video")
FPS = 60
STEPS_MS = (17, 17, 16)                 # 50 ms per 3 frames = 60 fps
TAIL_MS = 3000                          # end card held this long
LAYOUTS = {"1920x1080": ((1920, 1080), "record=1"), "1080x1350": ((1080, 1350), "record=1&layout=vertical")}


def record(browser, url, scene, layout):
    (w, h), query = LAYOUTS[layout]
    ctx = browser.new_context(viewport={"width": w, "height": h}, reduced_motion="no-preference")
    page = ctx.new_page()
    page.goto(url.replace("index.html", "index.html?" + query))
    page.wait_for_function("window.__demo && window.__demo.state.trace", timeout=60000)
    page.evaluate(f"__demo.setScene({scene})")
    page.evaluate("document.fonts.ready.then(() => true)")
    os.makedirs(OUT, exist_ok=True)
    path = os.path.join(OUT, f"scene{scene + 1}_{layout}.mp4")
    ff = subprocess.Popen([imageio_ffmpeg.get_ffmpeg_exe(), "-y", "-loglevel", "error",
                           "-f", "image2pipe", "-framerate", str(FPS), "-c:v", "mjpeg", "-i", "-",
                           # JPEG frames are full range; convert to the standard limited-range yuv420p
                           "-vf", "scale=in_range=full:out_range=tv,format=yuv420p", "-color_range", "tv",
                           "-c:v", "libx264", "-preset", "veryfast", "-crf", "18",
                           "-movflags", "+faststart", path], stdin=subprocess.PIPE)
    log, blank, look = [], [], []

    def shoot():
        # every frame: the page must have geometry on screen (the part, the expected result of
        # the split, or the outline of a dropped part), the part's front layer must be depth-tested
        # (no inner faces drawn over outer ones), and while the tool holds before an empty-result
        # cut the part must be opaque, not x-ray
        p = page.evaluate("__demo.probe()")
        if max(p["part"], p["expected"], p["gone"]) <= 0.05:
            blank.append(len(log))
        if not p["partDepth"] or (p["hold"] and p["xray"] > 0):
            look.append(len(log))
        log.append(p)
        ff.stdin.write(page.screenshot(type="jpeg", quality=92))

    for _ in range(30):                  # half a second on the start state
        page.evaluate("__advance(17)")
        shoot()
    frames, tail, i = 30, None, 0
    page.evaluate("() => { __demo.play(); }")
    t0 = time.time()
    while True:
        page.evaluate(f"__advance({STEPS_MS[i % 3]})")
        i += 1
        shoot()
        frames += 1
        if tail is None and page.evaluate("__demo.state.step === __demo.summaryIndex() && !__demo.state.playing"):
            tail = frames + int(TAIL_MS / 1000 * FPS)
        if tail is not None and frames >= tail:
            break
        if frames > 120 * FPS:
            raise RuntimeError("replay did not reach the end card within 120 s of page time")
    ff.stdin.close()
    ff.wait()
    ctx.close()
    # sidecar for framecheck.py: viewport rectangle and state of every frame
    with open(os.path.splitext(path)[0] + ".json", "w") as fh:
        json.dump({"fps": FPS, "frames": log}, fh, separators=(",", ":"))
    if blank:
        raise RuntimeError(f"{path}: no geometry on screen in frames {blank[:20]}")
    if look:
        raise RuntimeError(f"{path}: part drawn without depth, or x-ray during the tool hold, in frames {look[:20]}")
    size = os.path.getsize(path)
    print(f"{os.path.relpath(path, HERE)}: {frames} frames, {frames / FPS:.2f} s, {size / 1e6:.1f} MB, "
          f"recorded in {time.time() - t0:.0f} s", flush=True)
    return path


def main():
    scenes = [0, 1]
    if "--scenes" in sys.argv:
        scenes = [int(s) - 1 for s in sys.argv[sys.argv.index("--scenes") + 1].split(",")]
    httpd, url = serve()
    with sync_playwright() as pw:
        browser = pw.chromium.launch(args=["--use-angle=swiftshader", "--enable-unsafe-swiftshader"])
        for scene in scenes:
            for layout in LAYOUTS:
                record(browser, url, scene, layout)
        browser.close()
    httpd.shutdown()


if __name__ == "__main__":
    main()
