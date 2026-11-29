"""Orchestrate E17 Phase B (30 live Mininet runs: N in {3,4,7} x H in {16,64} x 5 runs)."""

from __future__ import annotations

import csv
import shutil
import subprocess
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Tuple

from experiments.e17_scaling import phase_a

LIVE_SWITCH_COUNTS: Tuple[int, ...] = (3, 4, 7)
LIVE_HOST_COUNTS: Tuple[int, ...] = (16, 64)
RUN_TAGS: Tuple[str, ...] = ("r1", "r2", "r3", "r4", "r5")

ROOT = Path(__file__).resolve().parents[2]
RESULTS_DIR = ROOT / "experiments" / "results" / "e17_scaling"
RAW_LIVE_DIR = RESULTS_DIR / "raw_live"
EXCLUDED_DIR = RAW_LIVE_DIR / "excluded"
SUMMARY_B_PATH = RESULTS_DIR / "summary_phase_b.csv"
FAILURES_PATH = RESULTS_DIR / "FAILURES.md"

METRIC_ORDER_B: Tuple[Tuple[str, str], ...] = (
    ("offered_intents", "count"),
    ("admitted_intents", "count"),
    ("rejected_intents", "count"),
    ("preempted_intents", "count"),
    ("admitted_mbps", "Mbps"),
    ("max_link_reserved_mbps", "Mbps"),
    ("mean_flow_wire_mbps", "Mbps"),
    ("min_flow_wire_mbps", "Mbps"),
    ("total_delivered_wire_mbps", "Mbps"),
    ("mean_flow_loss_pct", "pct"),
    ("ovs_rules_per_switch_mean", "entries/switch"),
    ("ovs_rules_per_switch_max", "entries/switch"),
    ("ovs_intent_rules_per_switch_mean", "entries/switch"),
    ("ovs_intent_rules_per_switch_max", "entries/switch"),
    ("ryu_cpu_pct_mean", "pct"),
    ("ryu_cpu_pct_max", "pct"),
    ("mean_api_admission_ms", "ms"),
    ("p95_api_admission_ms", "ms"),
    ("fault_affected_intents", "count"),
    ("fault_recovered_intents", "count"),
    ("fault_recovery_pct", "pct"),
    ("fault_recovery_time_ms_mean", "ms"),
    ("fault_recovery_time_ms_max", "ms"),
)


def _append_failure(note: str) -> None:
    ts = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    with FAILURES_PATH.open("a", encoding="utf-8") as fh:
        fh.write(f"- **{ts}** — {note}\n")


def _summarize() -> None:
    grouped: Dict[Tuple[int, int, str], List[float]] = defaultdict(list)
    units: Dict[Tuple[int, int, str], str] = {}
    for n in LIVE_SWITCH_COUNTS:
        for h in LIVE_HOST_COUNTS:
            for tag in RUN_TAGS:
                p = RAW_LIVE_DIR / f"e17b_N{n}_H{h}_{tag}.csv"
                if not p.exists():
                    continue
                with p.open(newline="", encoding="utf-8") as fh:
                    for row in csv.DictReader(fh):
                        m = row["metric"]
                        units[(n, h, m)] = row["unit"]
                        if row["value"] != "n/a":
                            grouped[(n, h, m)].append(float(row["value"]))

    with SUMMARY_B_PATH.open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh, lineterminator="\n")
        w.writerow(
            ["N", "H", "metric", "unit", "n", "mean", "stdev", "ci95_low", "ci95_high", "min", "max"]
        )
        for n in LIVE_SWITCH_COUNTS:
            for h in LIVE_HOST_COUNTS:
                for metric, unit in METRIC_ORDER_B:
                    stats = phase_a.student_t_summary(grouped[(n, h, metric)])
                    w.writerow([
                        n,
                        h,
                        metric,
                        units.get((n, h, metric), unit),
                        stats["n"],
                        phase_a._fmt_value(stats["mean"]),
                        phase_a._fmt_value(stats["stdev"]),
                        phase_a._fmt_value(stats["ci95_low"]),
                        phase_a._fmt_value(stats["ci95_high"]),
                        phase_a._fmt_value(stats["min"]),
                        phase_a._fmt_value(stats["max"]),
                    ])
    print(f"Wrote Phase B summary to {SUMMARY_B_PATH}")


def main() -> int:
    RAW_LIVE_DIR.mkdir(parents=True, exist_ok=True)
    EXCLUDED_DIR.mkdir(parents=True, exist_ok=True)
    script = str(ROOT / "experiments" / "e17_scaling" / "e17_live.sh")

    for n in LIVE_SWITCH_COUNTS:
        for h in LIVE_HOST_COUNTS:
            for tag in RUN_TAGS:
                out_csv = RAW_LIVE_DIR / f"e17b_N{n}_H{h}_{tag}.csv"
                if out_csv.exists() and out_csv.stat().st_size > 0:
                    print(f"Skipping existing {out_csv.name}")
                    continue
                ok = False
                for attempt in (1, 2):
                    res = subprocess.run(
                        ["bash", script, str(n), str(h), tag],
                        capture_output=True,
                        text=True,
                    )
                    if res.returncode == 0 and out_csv.exists() and out_csv.stat().st_size > 0:
                        print(res.stdout.strip())
                        ok = True
                        break
                    if out_csv.exists():
                        dest = EXCLUDED_DIR / f"{out_csv.stem}_attempt{attempt}.csv"
                        shutil.move(str(out_csv), str(dest))
                    err_snippet = (res.stderr or res.stdout or "").strip().replace("\n", " | ")[:400]
                    _append_failure(
                        f"Phase B run N={n}, H={h}, tag={tag} attempt {attempt} failed (rc={res.returncode}): `{err_snippet}`; moved any partial file to excluded/."
                    )
                if not ok:
                    print(f"ERROR: Phase B failed after 2 attempts for N={n}, H={h}, tag={tag}")
                    return 1

    _summarize()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
