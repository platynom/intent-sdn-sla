"""E17 Phase A: Control-plane scaling sweep across 24 (N, H) cells x 10 seeds = 240 runs."""

from __future__ import annotations

import csv
import math
import statistics
import time
from collections import defaultdict
from pathlib import Path
from typing import Any, Dict, List, Sequence, Tuple

import src.pathing.compute as compute_mod
from src.admission.feasibility import assess
from src.common import db as dbm
from src.common.models import IntentRecord, IntentState, Verdict

from experiments.e17_scaling import topologies, workload

SEEDS: Tuple[int, ...] = tuple(range(1, 11))
ROOT = Path(__file__).resolve().parents[2]
RESULTS_DIR = ROOT / "experiments" / "results" / "e17_scaling"
RAW_DIR = RESULTS_DIR / "raw"
SUMMARY_PATH = RESULTS_DIR / "summary_phase_a.csv"

# Exact two-sided Student's t critical values at alpha = 0.05 (95% CI), df = 1..30.
T95_TABLE: Dict[int, float] = {
    1: 12.706204736432095,
    2: 4.302652729911275,
    3: 3.182446305284263,
    4: 2.7764451051977987,
    5: 2.5705818366147395,
    6: 2.4469118487916806,
    7: 2.3646242510102993,
    8: 2.3060041350333704,
    9: 2.2621571627409915,
    10: 2.2281388519649385,
    15: 2.131449545559323,
    20: 2.0859634472658364,
    29: 2.045229642132703,
    30: 2.0422724563012373,
}

METRIC_ORDER: Tuple[Tuple[str, str], ...] = (
    ("offered_intents", "count"),
    ("admitted_intents", "count"),
    ("rejected_intents", "count"),
    ("preempted_intents", "count"),
    ("rejection_rate_pct", "pct"),
    ("admitted_mbps", "Mbps"),
    ("total_link_capacity_mbps", "Mbps"),
    ("utilisation_pct", "pct"),
    ("max_link_utilisation_pct", "pct"),
    ("mbps_per_switch", "Mbps/switch"),
    ("intents_per_switch", "intents/switch"),
    ("mean_admission_ms", "ms"),
    ("p95_admission_ms", "ms"),
    ("flow_rules_per_switch_mean", "entries/switch"),
    ("flow_rules_per_switch_max", "entries/switch"),
    ("fault_affected_intents", "count"),
    ("fault_recovered_intents", "count"),
    ("fault_recovery_pct", "pct"),
)


def percentile_linear(values: Sequence[float], pct: float) -> float:
    """Linearly interpolated percentile (0..100)."""
    ordered = sorted(values)
    if not ordered:
        return 0.0
    if len(ordered) == 1:
        return float(ordered[0])
    pos = (pct / 100.0) * (len(ordered) - 1)
    lo = int(math.floor(pos))
    hi = int(math.ceil(pos))
    if lo == hi:
        return float(ordered[lo])
    frac = pos - lo
    return float(ordered[lo] * (1.0 - frac) + ordered[hi] * frac)


def student_t_summary(values: Sequence[float]) -> Dict[str, Any]:
    """Compute n, mean, stdev, 95% Student-t CI, min, max."""
    n = len(values)
    if n == 0:
        return {
            "n": 0,
            "mean": "n/a",
            "stdev": "n/a",
            "ci95_low": "n/a",
            "ci95_high": "n/a",
            "min": "n/a",
            "max": "n/a",
        }
    mean = statistics.mean(values)
    stdev = statistics.stdev(values) if n > 1 else 0.0
    if n > 1:
        t_crit = T95_TABLE.get(n - 1, 1.959963984540054)
        half = t_crit * stdev / math.sqrt(n)
        low, high = mean - half, mean + half
    else:
        low = high = mean
    return {
        "n": n,
        "mean": mean,
        "stdev": stdev,
        "ci95_low": low,
        "ci95_high": high,
        "min": min(values),
        "max": max(values),
    }


def _fmt_value(val: Any) -> str:
    if isinstance(val, str):
        return val
    if isinstance(val, int):
        return str(val)
    return f"{float(val):.6f}"


def run_single(n: int, h: int, seed: int) -> List[Tuple[str, Any, str]]:
    """Run one (N, H, seed) Phase A control-plane sweep and return ordered metric rows."""
    docs = workload.build_workload(n, h, seed)
    offered = len(docs)
    graph = topologies.build_graph(n)
    variant_hosts = topologies.host_objects(n, h)

    conn = dbm.connect(":memory:")
    dbm.init_db(conn)
    orig_hosts = compute_mod.HOSTS
    compute_mod.HOSTS = variant_hosts

    admission_latencies_ms: List[float] = []
    try:
        for idx, doc in enumerate(docs, start=1):
            rec = IntentRecord.from_document(doc)
            rec.created_at = float(idx)
            rec.updated_at = float(idx)
            rec.state = IntentState.PENDING
            dbm.save_intent(conn, rec)

            t0 = time.perf_counter()
            decision, plan = assess(conn, rec, graph)
            elapsed_ms = (time.perf_counter() - t0) * 1000.0
            admission_latencies_ms.append(elapsed_ms)

            if decision.admitted and plan is not None:
                rec.state = IntentState.ACTIVE
                rec.current_path = plan
                dbm.save_intent(conn, rec)
                dbm.save_path(conn, plan)
                if decision.verdict is Verdict.PREEMPT and decision.preempted_intent_id:
                    victim = dbm.load_intent(conn, decision.preempted_intent_id)
                    if victim is not None:
                        victim.state = IntentState.PREEMPTED
                        victim.updated_at = float(idx)
                        dbm.save_intent(conn, victim)
            else:
                rec.state = IntentState.REJECTED
                dbm.save_intent(conn, rec)

        active_recs = dbm.active_intents(conn)
        rejected_cnt = int(
            conn.execute("SELECT COUNT(*) FROM intents WHERE state = 'rejected'").fetchone()[0]
        )
        preempted_cnt = int(
            conn.execute("SELECT COUNT(*) FROM intents WHERE state = 'preempted'").fetchone()[0]
        )
        admitted_cnt = len(active_recs)
        if admitted_cnt + rejected_cnt + preempted_cnt != offered:
            raise AssertionError(
                f"Reconciliation mismatch for N={n}, H={h}, seed={seed}: "
                f"{admitted_cnt}+{rejected_cnt}+{preempted_cnt} != {offered}"
            )

        # Preemption replaces a lower-priority flow, leaving (rejected + preempted) not active.
        rejection_rate_pct = 100.0 * (rejected_cnt + preempted_cnt) / offered
        admitted_mbps = sum(dbm.effective_min_bandwidth_mbps(conn, r) for r in active_recs)
        mbps_per_switch = admitted_mbps / float(n)
        intents_per_switch = admitted_cnt / float(n)
        mean_adm_ms = statistics.mean(admission_latencies_ms) if admission_latencies_ms else 0.0
        p95_adm_ms = percentile_linear(admission_latencies_ms, 95.0)

        rules_by_sw: Dict[str, int] = {sw: 0 for sw in topologies.switches(n)}
        link_reserved: Dict[str, float] = {
            topologies.canonical_link_name(u, v): 0.0 for u, v in topologies.links(n)
        }
        link_capacity: Dict[str, float] = {
            topologies.canonical_link_name(u, v): float(graph[u][v]["bw_mbps"])
            for u, v in topologies.links(n)
        }

        for rec in active_recs:
            plan = dbm.current_path(conn, rec.id)
            if plan is None:
                continue
            for sw in plan.switches:
                rules_by_sw[sw] += 2
            bw = dbm.effective_min_bandwidth_mbps(conn, rec)
            for lk in plan.links:
                if lk in link_reserved:
                    link_reserved[lk] += bw

        rules_mean = sum(rules_by_sw.values()) / float(n)
        rules_max = max(rules_by_sw.values()) if rules_by_sw else 0

        if n == 1:
            total_cap: Any = "n/a"
            util_pct: Any = "n/a"
            max_link_util_pct: Any = "n/a"
            fault_affected: Any = "n/a"
            fault_recovered: Any = "n/a"
            fault_recovery_pct: Any = "n/a"
        else:
            total_cap = sum(link_capacity.values())
            total_res = sum(link_reserved.values())
            util_pct = (100.0 * total_res / total_cap) if total_cap > 0 else 0.0
            max_link_util_pct = max(
                (100.0 * link_reserved[lk] / link_capacity[lk]) for lk in link_capacity
            )

            # Remove the inter-switch link with highest reserved Mbps (lexicographical tie-break).
            fault_link = max(
                sorted(link_reserved.keys()),
                key=lambda lk: (link_reserved[lk],),
            )
            sw_a, sw_b = fault_link.split("-")
            fault_graph = graph.copy()
            fault_graph.remove_edge(sw_a, sw_b)
            dbm.set_link_state(conn, fault_link, False)

            affected: List[IntentRecord] = []
            for rec in sorted(active_recs, key=lambda r: (r.priority, r.created_at, r.id)):
                plan = dbm.current_path(conn, rec.id)
                if plan is not None and fault_link in plan.links:
                    affected.append(rec)

            recovered = 0
            for rec in affected:
                cur_rec = dbm.load_intent(conn, rec.id)
                if cur_rec is None or cur_rec.state is not IntentState.ACTIVE:
                    continue
                dec, new_plan = assess(conn, cur_rec, fault_graph)
                if dec.admitted and new_plan is not None:
                    dbm.save_path(conn, new_plan)
                    cur_rec.current_path = new_plan
                    dbm.save_intent(conn, cur_rec)
                    if dec.verdict is Verdict.PREEMPT and dec.preempted_intent_id:
                        victim = dbm.load_intent(conn, dec.preempted_intent_id)
                        if victim is not None:
                            victim.state = IntentState.PREEMPTED
                            dbm.save_intent(conn, victim)
                    recovered += 1

            fault_affected = len(affected)
            fault_recovered = recovered
            fault_recovery_pct = (
                (100.0 * recovered / len(affected)) if affected else 100.0
            )
    finally:
        compute_mod.HOSTS = orig_hosts
        conn.close()

    values_map: Dict[str, Any] = {
        "offered_intents": offered,
        "admitted_intents": admitted_cnt,
        "rejected_intents": rejected_cnt,
        "preempted_intents": preempted_cnt,
        "rejection_rate_pct": rejection_rate_pct,
        "admitted_mbps": admitted_mbps,
        "total_link_capacity_mbps": total_cap,
        "utilisation_pct": util_pct,
        "max_link_utilisation_pct": max_link_util_pct,
        "mbps_per_switch": mbps_per_switch,
        "intents_per_switch": intents_per_switch,
        "mean_admission_ms": mean_adm_ms,
        "p95_admission_ms": p95_adm_ms,
        "flow_rules_per_switch_mean": rules_mean,
        "flow_rules_per_switch_max": rules_max,
        "fault_affected_intents": fault_affected,
        "fault_recovered_intents": fault_recovered,
        "fault_recovery_pct": fault_recovery_pct,
    }
    return [(name, values_map[name], unit) for name, unit in METRIC_ORDER]


def write_raw_csv(n: int, h: int, seed: int, rows: Sequence[Tuple[str, Any, str]]) -> Path:
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    out_path = RAW_DIR / f"e17a_N{n}_H{h}_s{seed}.csv"
    with out_path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh, lineterminator="\n")
        writer.writerow(["metric", "value", "unit"])
        for metric, value, unit in rows:
            writer.writerow([metric, _fmt_value(value), unit])
    return out_path


def run_all() -> None:
    """Execute all 240 Phase A runs and write raw CSVs plus summary_phase_a.csv."""
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    grouped: Dict[Tuple[int, int, str], List[float]] = defaultdict(list)
    units: Dict[Tuple[int, int, str], str] = {}

    for n in topologies.SWITCH_COUNTS:
        for h in topologies.HOST_COUNTS:
            for seed in SEEDS:
                rows = run_single(n, h, seed)
                write_raw_csv(n, h, seed, rows)
                for metric, value, unit in rows:
                    units[(n, h, metric)] = unit
                    if isinstance(value, (int, float)):
                        grouped[(n, h, metric)].append(float(value))

    with SUMMARY_PATH.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh, lineterminator="\n")
        writer.writerow(
            ["N", "H", "metric", "unit", "n", "mean", "stdev", "ci95_low", "ci95_high", "min", "max"]
        )
        for n in topologies.SWITCH_COUNTS:
            for h in topologies.HOST_COUNTS:
                for metric, unit in METRIC_ORDER:
                    stats = student_t_summary(grouped[(n, h, metric)])
                    writer.writerow([
                        n,
                        h,
                        metric,
                        units[(n, h, metric)],
                        stats["n"],
                        _fmt_value(stats["mean"]),
                        _fmt_value(stats["stdev"]),
                        _fmt_value(stats["ci95_low"]),
                        _fmt_value(stats["ci95_high"]),
                        _fmt_value(stats["min"]),
                        _fmt_value(stats["max"]),
                    ])

    print(f"Phase A complete: wrote 240 raw CSVs to {RAW_DIR} and summary to {SUMMARY_PATH}")


if __name__ == "__main__":
    run_all()
