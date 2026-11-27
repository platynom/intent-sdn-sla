"""E17 STEP 6c Phase B self-checks: prints PASS/FAIL for each invariant."""

from __future__ import annotations

import csv
from collections import defaultdict
from pathlib import Path
from typing import Dict, List, Tuple

from experiments.e17_scaling import phase_a, run_phase_b

ROOT = Path(__file__).resolve().parents[2]
RESULTS_DIR = ROOT / "experiments" / "results" / "e17_scaling"
RAW_A_DIR = RESULTS_DIR / "raw"
RAW_B_DIR = RESULTS_DIR / "raw_live"
SUMMARY_B_PATH = RESULTS_DIR / "summary_phase_b.csv"


def _read_raw(path: Path) -> Dict[str, str]:
    with path.open(newline="", encoding="utf-8") as fh:
        return {row["metric"]: row["value"] for row in csv.DictReader(fh)}


def main() -> int:
    failures: List[str] = []

    expected_files = [
        RAW_B_DIR / f"e17b_N{n}_H{h}_{tag}.csv"
        for n in run_phase_b.LIVE_SWITCH_COUNTS
        for h in run_phase_b.LIVE_HOST_COUNTS
        for tag in run_phase_b.RUN_TAGS
    ]
    missing_or_empty = [p.name for p in expected_files if not p.exists() or p.stat().st_size == 0]
    if missing_or_empty:
        failures.append(f"raw_live_files: missing/empty {missing_or_empty[:5]}")
        print(f"FAIL [raw_live_files]: {len(missing_or_empty)} missing or empty")
    else:
        print("PASS [raw_live_files]: 30 live CSV files exist and are non-empty")

    admit_mismatch: List[str] = []
    throughput_bad: List[str] = []
    cap_bad: List[str] = []
    grouped: Dict[Tuple[int, int, str], List[float]] = defaultdict(list)

    for n in run_phase_b.LIVE_SWITCH_COUNTS:
        for h in run_phase_b.LIVE_HOST_COUNTS:
            a_vals = _read_raw(RAW_A_DIR / f"e17a_N{n}_H{h}_s1.csv")
            expected_admitted = int(float(a_vals["admitted_intents"]))
            for tag in run_phase_b.RUN_TAGS:
                p = RAW_B_DIR / f"e17b_N{n}_H{h}_{tag}.csv"
                if not p.exists():
                    continue
                vals = _read_raw(p)
                live_admitted = int(float(vals["admitted_intents"]))
                if live_admitted != expected_admitted:
                    admit_mismatch.append(
                        f"{p.name}: live={live_admitted} vs phase_a_s1={expected_admitted}"
                    )
                mean_wire = float(vals["mean_flow_wire_mbps"])
                if mean_wire < 1.9:
                    throughput_bad.append(f"{p.name}: mean_flow_wire_mbps={mean_wire:.3f} < 1.9")
                max_res = float(vals["max_link_reserved_mbps"])
                if max_res > 20.0 + 1e-6:
                    cap_bad.append(f"{p.name}: max_link_reserved_mbps={max_res:.3f} > 20.0")

                for k, v in vals.items():
                    if v != "n/a":
                        grouped[(n, h, k)].append(float(v))

    if admit_mismatch:
        failures.append(f"admitted_match_phase_a: {admit_mismatch[:5]}")
        print(f"FAIL [admitted_match_phase_a]: {admit_mismatch}")
    else:
        print("PASS [admitted_match_phase_a]: all 30 runs match Phase A seed-1 admitted count")

    if throughput_bad:
        failures.append(f"flow_throughput: {throughput_bad[:5]}")
        print(f"FAIL [flow_throughput]: {throughput_bad[:5]}")
    else:
        print("PASS [flow_throughput]: all 30 runs have mean_flow_wire_mbps >= 1.9 Mbit/s")

    if cap_bad:
        failures.append(f"link_capacity_cap: {cap_bad[:5]}")
        print(f"FAIL [link_capacity_cap]: {cap_bad[:5]}")
    else:
        print("PASS [link_capacity_cap]: all 30 runs have max_link_reserved_mbps <= 20.0 Mbit/s")

    # Summary recompute check
    summary_mismatches: List[str] = []
    seen_rows = 0
    if SUMMARY_B_PATH.exists():
        with SUMMARY_B_PATH.open(newline="", encoding="utf-8") as fh:
            for row in csv.DictReader(fh):
                seen_rows += 1
                n = int(row["N"])
                h = int(row["H"])
                m = row["metric"]
                expected = phase_a.student_t_summary(grouped[(n, h, m)])
                if str(expected["n"]) != row["n"]:
                    summary_mismatches.append(f"N={n},H={h},{m}: n {expected['n']} != {row['n']}")
                    continue
                for col in ("mean", "stdev", "ci95_low", "ci95_high", "min", "max"):
                    ev = expected[col]
                    rv = row[col]
                    if ev == "n/a":
                        if rv != "n/a":
                            summary_mismatches.append(f"N={n},H={h},{m},{col}: expected n/a got {rv}")
                    else:
                        if rv == "n/a" or abs(float(ev) - float(rv)) > 1e-5:
                            summary_mismatches.append(f"N={n},H={h},{m},{col}: {ev} != {rv}")
    else:
        summary_mismatches.append("summary_phase_b.csv missing")

    if seen_rows != 6 * len(run_phase_b.METRIC_ORDER_B) or summary_mismatches:
        failures.append(f"summary_phase_b: rows={seen_rows} mismatches={summary_mismatches[:3]}")
        print(f"FAIL [summary_phase_b]: rows={seen_rows} mismatches={summary_mismatches[:3]}")
    else:
        print(f"PASS [summary_phase_b]: all {seen_rows} rows recompute identically from raw live CSVs")

    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
