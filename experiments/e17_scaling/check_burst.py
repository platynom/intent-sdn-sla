"""E17 burst re-run checks: the controller preemption-race fix, verified live.

The 4 excluded Phase B runs (raw_live/excluded/*_race.csv) submitted 32 intents
while Ryu was already running and showed preempted intents resurrected
(admitted above the Phase A count, up to 26 Mbit/s reserved on a 20 Mbit/s
link).  After the compare-and-set fix in src/enforcement/controller.py the same
burst order (E17_BURST_AFTER_RYU=1) must give exactly the Phase A admission,
no link above capacity, and full rate for every admitted flow.

Reads experiments/results/e17_scaling/raw_live_burst/e17b_N{N}_H64_burst_r{1..5}.csv,
prints PASS/FAIL per check and writes summary_phase_b_burst.csv.
"""

from __future__ import annotations

import csv
import sys
from collections import defaultdict
from pathlib import Path

from experiments.e17_scaling.phase_a import _fmt_value, student_t_summary

RESULTS = Path(__file__).resolve().parents[2] / "experiments" / "results" / "e17_scaling"
BURST_DIR = RESULTS / "raw_live_burst"
CELLS = ((3, 64), (4, 64))
TAGS = tuple(f"burst_r{i}" for i in range(1, 6))
CAPACITY_MBPS = 20.0


def _read(path: Path) -> dict:
    with path.open(newline="", encoding="utf-8") as fh:
        return {r["metric"]: r["value"] for r in csv.DictReader(fh)}


def main() -> int:
    fails = 0
    grouped = defaultdict(list)
    for n, h in CELLS:
        expected = float(_read(RESULTS / "raw" / f"e17a_N{n}_H{h}_s1.csv")["admitted_intents"])
        for tag in TAGS:
            path = BURST_DIR / f"e17b_N{n}_H{h}_{tag}.csv"
            if not path.exists() or path.stat().st_size == 0:
                print(f"FAIL [{path.name}]: missing or empty")
                fails += 1
                continue
            row = _read(path)
            admitted = float(row["admitted_intents"])
            reserved = float(row["max_link_reserved_mbps"])
            wire = float(row["mean_flow_wire_mbps"])
            ok = admitted == expected and reserved <= CAPACITY_MBPS + 1e-9 and wire >= 1.9
            print(f"{'PASS' if ok else 'FAIL'} [{path.name}]: admitted {admitted:g} (Phase A {expected:g}), "
                  f"max link reserved {reserved:.1f}/{CAPACITY_MBPS:g} Mbit/s, mean flow {wire:.4f} Mbit/s")
            fails += 0 if ok else 1
            for k, v in row.items():
                try:
                    grouped[(n, h, k)].append(float(v))
                except ValueError:
                    pass
    out = RESULTS / "summary_phase_b_burst.csv"
    with out.open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh, lineterminator="\n")
        w.writerow(["N", "H", "metric", "n", "mean", "stdev", "ci95_low", "ci95_high", "min", "max"])
        for (n, h, m), vals in sorted(grouped.items()):
            s = student_t_summary(vals)
            w.writerow([n, h, m, s["n"]] + [_fmt_value(s[k]) for k in
                       ("mean", "stdev", "ci95_low", "ci95_high", "min", "max")])
    print(("ALL PASS" if not fails else f"{fails} FAILED") + f"; summary written to {out}")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
