"""Record format of run_one.py records (Codex #3 P2: a cache or an analysis must not mix formats).

Format 2 (5,000 plan, fixes 1 to 3): GProp and mesh volumes side by side on every boolean and
state, STEP body counts, method-tagged flags. The pilot's records (runs/, runs_mesh/) are format 1.
Records written before the "schema" field (runs_v2, runs5000) are read by their content: format 2
if every state carries volume_mesh and every boolean va_mesh (the key, even when its value is None
after a measurement error), else 1. A record with no state and no boolean (unsupported, an early
replay_error, a crash before the replay) carries nothing a verdict reads: format None.
"""
from __future__ import annotations

SCHEMA = 2


def schema(rec: dict) -> int | None:
    if "schema" in rec:
        return rec["schema"]
    states, bools = rec.get("occt_states") or [], rec.get("booleans") or []
    if not states and not bools:
        return None
    return 2 if all("volume_mesh" in s for s in states) and all("va_mesh" in b for b in bools) else 1


def compatible(rec: dict) -> bool:
    """True if the record can sit beside format-SCHEMA records in one cache or analysis."""
    return schema(rec) in (SCHEMA, None)


# replay.py's join participation rule (Codex review of d14a008: a cache or point evidence must not
# mix rules, since the rule changes which booleans run and their numbers). 2: bodies the tool
# overlaps, decided before any fuse (L24). 1: bodies touching the growing merged shape; records
# written before the field (runs, runs_v2, runs5000) are rule 1.
REPLAY_RULE = 2


def reached_replay(rec: dict) -> bool:
    """True if the attempt got to the OCCT replay: it saved booleans (even none), or a worker killed
    it in phase occt or later. Load-time records (unsupported at load, a crash before any phase)
    never replayed, so no rule changed them."""
    return "booleans" in rec or rec.get("crashed_in", "load") not in ("start", "load")


def same_replay(rec: dict) -> bool:
    """True if the record was replayed under REPLAY_RULE, or never reached the replay. A failure in
    the replay with no saved measurement still needs the rule (Codex review of a0d5578: runs5000's
    resource_limit records in phase occt carry no booleans, and the rule changes the work done)."""
    return rec.get("replay_rule", 1) == REPLAY_RULE or not reached_replay(rec)
