"""L05: no Windows crash or error popups in this process or the processes it starts.

A crash in an unattended run must end the process, not open a dialog that waits
for a click. Same call as cad-spec's kernel_defect_suite.py. Child processes
inherit the error mode, so the pool workers are covered too.

Every runner (any script with a __main__ block, except the standalone repros)
calls on() before its other imports; nopopup_selftest.py enforces that.
"""
import sys

SEM_FAILCRITICALERRORS = 0x0001
SEM_NOGPFAULTERRORBOX = 0x0002
SEM_NOOPENFILEERRORBOX = 0x8000
FLAGS = SEM_FAILCRITICALERRORS | SEM_NOGPFAULTERRORBOX | SEM_NOOPENFILEERRORBOX


def on() -> int:
    """Set the flags, keep any already set; return the new mode (0 off Windows)."""
    if sys.platform != "win32":
        return 0
    import ctypes

    k = ctypes.windll.kernel32
    k.SetErrorMode(k.GetErrorMode() | FLAGS)
    return k.GetErrorMode()
