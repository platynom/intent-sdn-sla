"""E17 STEP 5 Phase A self-checks: prints PASS/FAIL for each invariant."""

from __future__ import annotations

import csv
from collections import defaultdict
from pathlib import Path
from typing import Dict, List, Tuple

from experiments.e17_scaling import phase_a, topologies

ROOT = Path(__file__).resolve().parents[2]
RESULTS_DIR = ROOT / "experiments" / "results" / "e17_scaling"
RAW_DIR = RESULTS_DIR / "raw"
SUMMARY_PATH = RESULTS_DIR / "summary_phase_a.csv"


def _read_raw(path: Path) -> Dict[str, str]:
    with path.open(newline="", encoding="utf-8") as fh:
        return {row["metric"]: row["value"] for row in csv.DictReader(fh)}


def main() -> int:
    failures: List[str] = []

    # 1. 240 raw files exist, none empty
    expected_files = [
        RAW_DIR / f"e17a_N{n}_H{h}_s{seed}.csv"
        for n in topologies.SWITCH_COUNTS
        for h in topologies.HOST_COUNTS
        for seed in phase_a.SEEDS
    ]
    missing_or_empty = [p.name for p in expected_files if not p.exists() or p.stat().st_size == 0]
    if missing_or_empty:
        failures.append(f"raw_files: missing or empty: {missing_or_empty[:5]}")
        print(f"FAIL [raw_files]: {len(missing_or_empty)} missing or empty")
    else:
        print(f"PASS [raw_files]: 240 raw CSV files exist and are non-empty")

    # Load all raw runs and validate invariants
    reconcile_bad: List[str] = []
    cap_bad: List[str] = []
    mbps_bad: List[str] = []
    n1_bad: List[str] = []
    single_path_fault_bad: List[str] = []
    multi_path_fault_vals: Dict[Tuple[int, int], List[float]] = defaultdict(list)
    grouped: Dict[Tuple[int, int, str], List[float]] = defaultdict(list)

    for n in topologies.SWITCH_COUNTS:
        for h in topologies.HOST_COUNTS:
            for seed in phase_a.SEEDS:
                p = RAW_DIR / f"e17a_N{n}_H{h}_s{seed}.csv"
                if not p.exists():
                    continue
                vals = _read_raw(p)
                offered = int(float(vals["offered_intents"]))
                admitted = int(float(vals["admitted_intents"]))
                rejected = int(float(vals["rejected_intents"]))
                preempted = int(float(vals["preempted_intents"]))
                if admitted + rejected + preempted != offered:
                    reconcile_bad.append(f"{p.name}: {admitted}+{rejected}+{preempted}!={offered}")

                admitted_mbps = float(vals["admitted_mbps"])
                if n in (2, 3) and admitted_mbps > 20.0 + 1e-6:
                    mbps_bad.append(f"{p.name}: {admitted_mbps} > 20")
                elif n == 4 and admitted_mbps > 40.0 + 1e-6:
                    mbps_bad.append(f"{p.name}: {admitted_mbps} > 40")
                elif n in (5, 7) and admitted_mbps > 60.0 + 1e-6:
                    mbps_bad.append(f"{p.name}: {admitted_mbps} > 60")

                if n == 1:
                    for fk in (
                        "total_link_capacity_mbps",
                        "utilisation_pct",
                        "max_link_utilisation_pct",
                        "fault_affected_intents",
                        "fault_recovered_intents",
                        "fault_recovery_pct",
                    ):
                        if vals.get(fk) != "n/a":
                            n1_bad.append(f"{p.name}: {fk}={vals.get(fk)!r}")
                else:
                    max_util = float(vals["max_link_utilisation_pct"])
                    if max_util > 100.000 + 1e-6:
                        cap_bad.append(f"{p.name}: max_link_utilisation_pct={max_util}")
                    frec = float(vals["fault_recovery_pct"])
                    if n in (2, 3) and abs(frec - 0.0) > 1e-6:
                        single_path_fault_bad.append(f"{p.name}: fault_recovery_pct={frec}")
                    if n >= 4:
                        multi_path_fault_vals[(n, h)].append(frec)

                for k, v in vals.items():
                    if v != "n/a":
                        grouped[(n, h, k)].append(float(v))

    formula_msg = "admitted_intents + rejected_intents + preempted_intents == offered_intents (preempted tracked separately; rejection_rate_pct = 100 * (rejected_intents + preempted_intents) / offered_intents)"
    if reconcile_bad:
        failures.append(f"reconciliation: {reconcile_bad[:3]}")
        print(f"FAIL [reconciliation]: {formula_msg} -> {reconcile_bad[:3]}")
    else:
        print(f"PASS [reconciliation]: {formula_msg}")

    if cap_bad:
        failures.append(f"capacity_bound: {cap_bad[:3]}")
        print(f"FAIL [capacity_bound]: {cap_bad[:3]}")
    else:
        print("PASS [capacity_bound]: max_link_utilisation_pct <= 100.000 for all N>=2 runs")

    if mbps_bad:
        failures.append(f"admitted_mbps_cut: {mbps_bad[:3]}")
        print(f"FAIL [admitted_mbps_cut]: {mbps_bad[:3]}")
    else:
        print("PASS [admitted_mbps_cut]: N=2,3 <= 20 Mbps; N=4 <= 40 Mbps; N=5,7 <= 60 Mbps")

    if n1_bad:
        failures.append(f"n1_na: {n1_bad[:3]}")
        print(f"FAIL [n1_na]: {n1_bad[:3]}")
    else:
        print("PASS [n1_na]: N=1 link and fault metrics are 'n/a'")

    if single_path_fault_bad:
        failures.append(f"single_path_fault: {single_path_fault_bad[:3]}")
        print(f"FAIL [single_path_fault]: {single_path_fault_bad[:3]}")
    else:
        observed = ", ".join(
            f"N={n},H={h}:{sum(vs)/len(vs):.1f}%"
            for (n, h), vs in sorted(multi_path_fault_vals.items())
        )
        print(f"PASS [fault_recovery]: N=2,3 == 0.0%; observed N>=4 means -> {observed}")

    # Summary recompute comparison
    summary_mismatches: List[str] = []
    seen_rows = 0
    with SUMMARY_PATH.open(newline="", encoding="utf-8") as fh:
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

    if seen_rows != 24 * len(phase_a.METRIC_ORDER) or summary_mismatches:
        failures.append(f"summary_recompute: rows={seen_rows} mismatches={summary_mismatches[:3]}")
        print(f"FAIL [summary_recompute]: rows={seen_rows} mismatches={summary_mismatches[:3]}")
    else:
        print(f"PASS [summary_recompute]: all {seen_rows} rows in summary_phase_a.csv recompute identically from raw CSVs")

    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
