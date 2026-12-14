"""Summarise results.csv: status per part, hard silent failures by signal and by family."""
from __future__ import annotations

import nopopup

nopopup.on()  # L05: no crash popups in unattended runs; before any other import

import csv
import os
import sys
from collections import Counter, defaultdict

HERE = os.path.dirname(os.path.abspath(__file__))


def truthy(v):
    return str(v).strip() == "True"


def categorise(reason: str) -> str:
    if reason == "invalid":
        return "invalid"
    if reason.startswith("solids="):
        return "solids"
    if reason.startswith("volume "):
        return "volume"
    if reason.startswith("op volume out of bounds") or reason.startswith("check op volume"):
        return "opbounds"
    return "feature"


def main(path=os.path.join(HERE, "results.csv")):
    rows = list(csv.DictReader(open(path, encoding="utf-8")))
    parts = ["manifold", "pump_housing", "bracket"]
    print(f"variants: {len(rows)}")
    print("\n| part | variants | ok (OCCT reported success) | OCCT reported failure | selector failed (harness) | timeout/crash | hard silent | bc fail (ok rows) | bc only |")
    print("|---|---|---|---|---|---|---|---|---|")
    for part in parts:
        rs = [r for r in rows if r["part"] == part]
        st = Counter(r["status"] for r in rs)
        ok = [r for r in rs if r["status"] == "ok"]
        hard = [r for r in ok if truthy(r["silent_hard"])]
        bc = [r for r in ok if truthy(r["bc_fail"])]
        bc_only = [r for r in bc if not truthy(r["silent_hard"])]
        other = sum(v for k, v in st.items() if k.startswith("timeout") or k.startswith("crash"))
        print(f"| {part} | {len(rs)} | {st['ok']} | {st['reported_failure']} | {st['setup_failed']} | {other} | "
              f"{len(hard)} | {len(bc)} | {len(bc_only)} |")
    print("\nHard silent failures by signal (a variant can show several):")
    print("| part | invalid | wrong solid count | volume > 0.1% | op volume out of bounds | feature check (seat / ball) |")
    print("|---|---|---|---|---|---|")
    for part in parts:
        c = Counter()
        for r in rows:
            if r["part"] != part or not truthy(r.get("silent_hard")):
                continue
            cats = {categorise(x) for x in r["silent_reasons"].split("; ")}
            for k in cats:
                c[k] += 1
        print(f"| {part} | {c['invalid']} | {c['solids']} | {c['volume']} | {c['opbounds']} | {c['feature']} |")
    print("\nBy family (families with any hard silent failure, reported failure or exception):")
    print("| part | family | variants | hard silent | reported failure | exception/timeout | bc fail |")
    print("|---|---|---|---|---|---|---|")
    fam = defaultdict(list)
    for r in rows:
        fam[(r["part"], r["family"])].append(r)
    for (part, f), rs in sorted(fam.items(), key=lambda kv: (parts.index(kv[0][0]), kv[0][1])):
        hard = sum(truthy(r["silent_hard"]) for r in rs)
        rep = sum(r["status"] == "reported_failure" for r in rs)
        exc = sum(r["status"] not in ("ok", "reported_failure") for r in rs)
        bc = sum(truthy(r["bc_fail"]) for r in rs if r["status"] == "ok")
        if hard or rep or exc:
            print(f"| {part} | {f} | {len(rs)} | {hard} | {rep} | {exc} | {bc} |")
    print("\nAll hard silent failures:")
    for r in rows:
        if truthy(r.get("silent_hard")):
            print(f"{r['part']}#{r['idx']} {r['family']} {r['overrides'][:90]} -> {r['silent_reasons'][:220]}")


if __name__ == "__main__":
    main(*sys.argv[1:])
