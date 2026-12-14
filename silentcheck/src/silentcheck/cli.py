"""silentcheck PATH [--json] [--html FILE]: check a STEP file or a CadQuery script for silent OCCT failures.

Exit status: 0 OK, 1 SILENTLY WRONG, 2 REFUSED, 64 usage error, 73 the --html page could not be written.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

EXIT = {"OK": 0, "SILENTLY WRONG": 1, "REFUSED": 2}


def quiet_crashes() -> None:
    """On Windows, a kernel crash ends the process instead of opening an error dialog that waits."""
    if sys.platform == "win32":
        import ctypes
        ctypes.windll.kernel32.SetErrorMode(0x0001 | 0x0002 | 0x8000)


def fmt(v) -> str:
    return "n/a" if v is None else f"{v:,.6g}"


def text(rep) -> str:
    lines = [f"{rep.verdict}: {rep.reason}",
             f"  {rep.mode} {rep.path}; OCP {rep.versions.get('OCP')}, cadquery {rep.versions.get('cadquery')}, "
             f"manifold3d {rep.versions.get('manifold3d')}"]
    for s in rep.steps:
        if s.verdict != "OK":
            err = "n/a" if s.error is None else f"{100 * s.error:+.2f} %"
            lines.append(f"  step {s.n} {s.op}: OCCT volume {fmt(s.occt_volume)}, {s.engine} volume "
                         f"{fmt(s.engine_volume)}, error {err}, valid {s.valid}")
    return "\n".join(lines)


def command_line(argv: list[str]) -> str:
    """The command as typed, with every path cut to its file name (no folder ever reaches the page)."""
    out = ["silentcheck"]
    for tok in argv:
        if tok.startswith("-"):
            opt, eq, val = tok.partition("=")
            out.append(opt + eq + (Path(val).name if eq else ""))
        else:
            out.append(Path(tok).name)
    return " ".join(f'"{t}"' if " " in t else t for t in out)


class Parser(argparse.ArgumentParser):
    def error(self, message):  # Codex r1 #11: 2 means REFUSED here; a bad command line is 64
        self.print_usage(sys.stderr)
        self.exit(64, f"{self.prog}: error: {message}\n")


def main(argv: list[str] | None = None) -> int:
    quiet_crashes()
    ap = Parser(prog="silentcheck", description=__doc__.splitlines()[0])
    ap.add_argument("path", help="a STEP file (.step, .stp) or a CadQuery script (.py)")
    ap.add_argument("--json", action="store_true", help="print the full report as JSON")
    ap.add_argument("--html", metavar="FILE", help="also write the report as one self-contained web page")
    argv = sys.argv[1:] if argv is None else list(argv)
    a = ap.parse_args(argv)
    if a.html and same_file(a.path, a.html):  # Codex r1 (html) P1: never write the page over the checked file
        ap.error("--html would overwrite the file being checked; give another file name")
    from .check import UsageError, check_path
    # OCCT and the checked script print on stdout; send that to stderr so stdout holds only the report
    sys.stdout.flush()
    saved = os.dup(1)
    os.dup2(2, 1)
    html_error = None
    try:
        rep = check_path(a.path)
        if a.html:
            from .report_html import PageTooLarge, write
            try:
                write(rep, a.html, command_line(argv))  # meshes while kernel output still goes to stderr
            except (OSError, PageTooLarge) as e:
                html_error = e
    except UsageError as e:
        print(f"silentcheck: {e}", file=sys.stderr)
        return 64
    finally:
        sys.stdout.flush()
        os.dup2(saved, 1)
        os.close(saved)
    print(json.dumps(rep.to_dict(), indent=1) if a.json else text(rep))
    if html_error is not None:
        # Codex r1 (html) P2: a page that cannot be written is not a verdict (1 and 2 are); 73 = cannot create
        print(f"silentcheck: --html page not written: {html_error}", file=sys.stderr)
        return 73
    return EXIT[rep.verdict]


def same_file(a: str, b: str) -> bool:
    """True when b names the file a (same path, or a link to it)."""
    pa, pb = Path(a), Path(b)
    try:
        if pa.exists() and pb.exists():
            return os.path.samefile(pa, pb)
        return pa.resolve() == pb.resolve()
    except OSError:
        return False
