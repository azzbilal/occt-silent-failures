"""Open the demo in headless Chromium, save screenshots and check controls.

    python demo/shoot.py          (needs playwright and its chromium build)

Writes demo/shots/*.png and prints the keyboard, reduced-motion, 390 px and
console checks. Serves demo/ itself on a free local port.
"""
from __future__ import annotations

import sys, pathlib  # noqa: E401
sys.path.append(str(pathlib.Path(__file__).resolve().parents[1]))
import nopopup  # noqa: E402

nopopup.on()  # L05: no crash popups in unattended runs; before any other import

import http.server
import json
import os
import socket
import threading
import time
from functools import partial

from playwright.sync_api import sync_playwright

HERE = os.path.dirname(os.path.abspath(__file__))
SHOTS = os.path.join(HERE, "shots")


def serve():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    class Quiet(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *args):
            pass

    handler = partial(Quiet, directory=HERE)
    httpd = http.server.ThreadingHTTPServer(("127.0.0.1", port), handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd, f"http://127.0.0.1:{port}/index.html"


def ready(page):
    page.wait_for_function("window.__demo && window.__demo.state.trace", timeout=30000)
    page.wait_for_timeout(600)


def state(page):
    return page.evaluate("({sc: __demo.state.sc, step: __demo.state.step, playing: __demo.state.playing})")


def main():
    os.makedirs(SHOTS, exist_ok=True)
    httpd, url = serve()
    trace = json.load(open(os.path.join(HERE, "data", "trace.json"), encoding="utf-8"))
    report = {}
    with sync_playwright() as pw:
        browser = pw.chromium.launch(args=["--use-angle=swiftshader", "--enable-unsafe-swiftshader"])

        # ---------------------------------------------------------------- desktop, reduced motion for stills
        ctx = browser.new_context(viewport={"width": 1440, "height": 900}, reduced_motion="reduce")
        page = ctx.new_page()
        errors = []
        page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(url)
        ready(page)
        for i, sc in enumerate(trace["scenes"]):
            page.evaluate(f"__demo.setScene({i})")
            page.wait_for_timeout(800)
            page.screenshot(path=os.path.join(SHOTS, f"scene{i + 1}_start.png"))
            fault = next(s["index"] for s in sc["steps"] if s["checks"]["verdict"] == "fault")
            page.evaluate(f"__demo.show({fault})")
            page.wait_for_timeout(1200)
            page.screenshot(path=os.path.join(SHOTS, f"scene{i + 1}_fault.png"))
            for s in sc["steps"]:
                if s["checks"]["verdict"] == "fault" and s["index"] != fault:
                    page.evaluate(f"__demo.show({s['index']})")
                    page.wait_for_timeout(1200)
                    page.screenshot(path=os.path.join(SHOTS, f"scene{i + 1}_step{s['index']}.png"))
            page.evaluate("__demo.show(__demo.summaryIndex())")
            page.wait_for_timeout(1200)
            page.screenshot(path=os.path.join(SHOTS, f"scene{i + 1}_end.png"))

        # keyboard: scene keys, arrows, space, home, end; focus order
        page.evaluate("__demo.setScene(0)")
        page.wait_for_timeout(500)
        page.locator("body").click(position={"x": 5, "y": 5})
        kb = []
        page.keyboard.press("2"); page.wait_for_timeout(500); kb.append(("2", state(page)))
        page.keyboard.press("ArrowRight"); page.wait_for_timeout(500); kb.append(("ArrowRight", state(page)))
        page.keyboard.press("ArrowRight"); page.wait_for_timeout(500); kb.append(("ArrowRight", state(page)))
        page.keyboard.press("ArrowLeft"); page.wait_for_timeout(500); kb.append(("ArrowLeft", state(page)))
        page.keyboard.press("Home"); page.wait_for_timeout(300); kb.append(("Home", state(page)))
        page.keyboard.press("End"); page.wait_for_timeout(300); kb.append(("End", state(page)))
        page.keyboard.press("1"); page.wait_for_timeout(500); kb.append(("1", state(page)))
        page.keyboard.press(" "); page.wait_for_timeout(200); kb.append(("Space", state(page)))
        t0 = time.time()
        page.wait_for_function("!__demo.state.playing", timeout=60000)
        kb.append((f"reduced-motion replay finished in {time.time() - t0:.1f} s", state(page)))
        focus = []
        page.locator("body").click(position={"x": 5, "y": 5})
        for _ in range(6):
            page.keyboard.press("Tab")
            focus.append(page.evaluate("document.activeElement.getAttribute('aria-label') || document.activeElement.textContent.trim().slice(0, 40)"))
        page.keyboard.press("Tab")
        page.screenshot(path=os.path.join(SHOTS, "keyboard_focus.png"))
        report["keyboard"] = kb
        report["tab_order"] = focus
        ctx.close()

        # ---------------------------------------------------------------- desktop, full motion: a frame mid-cut
        ctx = browser.new_context(viewport={"width": 1440, "height": 900}, reduced_motion="no-preference")
        page = ctx.new_page()
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(url)
        ready(page)
        page.evaluate("__demo.show(2)")
        page.wait_for_timeout(900)
        page.evaluate("() => { __demo.show(3, {animate: true}); }")   # do not await the animation
        page.wait_for_timeout(1750)          # camera move done, tool sliding in
        page.screenshot(path=os.path.join(SHOTS, "scene1_cutting.png"))
        page.wait_for_timeout(2500)
        report["full_motion_after_step3"] = state(page)
        ctx.close()

        # ---------------------------------------------------------------- scene 1 step 5: tool hold, then the wipe
        # on the virtual clock, so the frames are the same every run
        for tag, (w, h), q in [("", (1440, 900), "record=1"), ("vertical_", (1080, 1350), "record=1&layout=vertical")]:
            ctx = browser.new_context(viewport={"width": w, "height": h}, reduced_motion="no-preference")
            page = ctx.new_page()
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.goto(url.replace("index.html", "index.html?" + q))
            page.wait_for_function("window.__demo && window.__demo.state.trace", timeout=60000)
            page.evaluate("__demo.setScene(0)")
            page.evaluate("__demo.show(4)")
            page.evaluate("() => { __demo.show(5, {animate: true}); }")
            held = wiped = None
            for _ in range(60 * 8):
                page.evaluate("__advance(17)")
                p = page.evaluate("__demo.probe()")
                if p["hold"] and held is None:
                    for _ in range(18):                   # 0.3 s into the 0.6 s hold
                        page.evaluate("__advance(17)")
                    held = page.evaluate("__demo.probe()")
                    page.screenshot(path=os.path.join(SHOTS, f"{tag}scene1_step5_tool.png"))
                if p["split"] is not None and p["split"] >= 0.5 and wiped is None:
                    wiped = p
                    page.screenshot(path=os.path.join(SHOTS, f"{tag}scene1_step5_wipe.png"))
                if p["split"] == 1 and p["pending"] is None:
                    break
            for _ in range(30):
                page.evaluate("__advance(17)")
            page.screenshot(path=os.path.join(SHOTS, f"{tag}scene1_step5_split.png"))
            page.evaluate("__demo.show(__demo.summaryIndex())")
            for _ in range(60):
                page.evaluate("__advance(17)")
            page.screenshot(path=os.path.join(SHOTS, f"{tag}scene1_end_split.png"))
            report[f"{tag}step5_hold"] = {k: held[k] for k in ("xray", "partDepth", "tool", "callouts")} if held else None
            report[f"{tag}step5_wipe_shot_at"] = wiped and round(wiped["split"], 3)
            ctx.close()

        # reduced motion: no wipe frames, the split appears directly after the hold
        ctx = browser.new_context(viewport={"width": 1440, "height": 900}, reduced_motion="reduce")
        page = ctx.new_page()
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(url.replace("index.html", "index.html?record=1"))
        page.wait_for_function("window.__demo && window.__demo.state.trace", timeout=60000)
        page.evaluate("__demo.setScene(0)")
        page.evaluate("__demo.show(4)")
        page.evaluate("() => { __demo.show(5, {animate: true}); }")
        seen = []
        for _ in range(60 * 4):
            page.evaluate("__advance(17)")
            s = page.evaluate("__demo.state.split")
            if s is not None:
                seen.append(s)
        report["reduced_motion_split_values"] = sorted(set(round(s, 3) for s in seen))
        ctx.close()

        # ---------------------------------------------------------------- 390 px wide
        ctx = browser.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=2,
                                  reduced_motion="reduce", has_touch=True, is_mobile=True)
        page = ctx.new_page()
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(url)
        ready(page)
        page.evaluate("__demo.show(3)")
        page.wait_for_timeout(1200)
        page.screenshot(path=os.path.join(SHOTS, "mobile_390_scene1_fault.png"), full_page=True)
        page.evaluate("__demo.show(5)")
        page.wait_for_timeout(1200)
        page.screenshot(path=os.path.join(SHOTS, "mobile_390_scene1_step5.png"))
        page.evaluate("__demo.setScene(1)")
        page.wait_for_timeout(800)
        page.evaluate("__demo.show(2)")
        page.wait_for_timeout(1200)
        page.screenshot(path=os.path.join(SHOTS, "mobile_390_scene2_fault.png"), full_page=True)
        report["mobile_390"] = page.evaluate("({scrollWidth: document.documentElement.scrollWidth, clientWidth: document.documentElement.clientWidth})")
        page.evaluate("__demo.show(__demo.summaryIndex())")
        page.wait_for_timeout(1000)
        page.screenshot(path=os.path.join(SHOTS, "mobile_390_scene2_end.png"))
        ctx.close()

        # ---------------------------------------------------------------- vertical video layout, 1080 x 1350
        ctx = browser.new_context(viewport={"width": 1080, "height": 1350}, reduced_motion="reduce")
        page = ctx.new_page()
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(url.replace("index.html", "index.html?layout=vertical"))
        ready(page)
        page.evaluate("__demo.setScene(1)")
        page.wait_for_timeout(800)
        page.evaluate("__demo.show(2)")
        page.wait_for_timeout(1200)
        page.screenshot(path=os.path.join(SHOTS, "vertical_scene2_fault.png"))
        ctx.close()
        browser.close()
    httpd.shutdown()
    report["console_errors"] = errors
    print(json.dumps(report, indent=1))


if __name__ == "__main__":
    main()
