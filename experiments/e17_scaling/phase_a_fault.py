"""E17 Phase A fault metric, recomputed with the production control-loop logic.

The original Phase A fault test (phase_a.py) re-ran *admission* (``assess``) for
every intent on the failed link.  Admission may preempt lower-priority intents,
but the live recovery path (``src.telemetry.loop.ControlLoop.on_violation``)
never preempts: it plans on the residual graph without the intent's own
reservation, removes the intent's current path, applies tenant isolation and
calls ``compute_path``.  Phase B showed the consequence (0% live recovery at
saturation vs 24-40% in Phase A).

This script replays the same 240 admissions (same seeds, same order, so the
admitted set is identical to phase_a.py) and then, after failing the same link,
recovers the affected intents exactly as the control loop does, one after the
other, each new path reserving capacity before the next is planned (as the
loop's in-flight ledger does for concurrent violations).

It also recomputes the admission-based (with preemption) metric on a copy of
the same state, and checks it equals the value already in the Phase A raw file.

Outputs (the original raw/ files are not modified):
  experiments/results/e17_scaling/raw_fault/e17a_fault_N{N}_H{H}_s{seed}.csv
  experiments/results/e17_scaling/summary_phase_a_fault.csv
"""

from __future__ import annotations

import csv
from collections import defaultdict
from typing import Any, Dict, List, Tuple

import src.pathing.compute as compute_mod
from src.admission.feasibility import assess
from src.admission.residual import residual_graph, tenant_paths
from src.common import db as dbm
from src.common.models import IntentRecord, IntentState, Verdict
from src.pathing.compute import compute_path

from experiments.e17_scaling import topologies, workload
from experiments.e17_scaling.phase_a import (
    RAW_DIR,
    RESULTS_DIR,
    SEEDS,
    _fmt_value,
    student_t_summary,
)

FAULT_RAW_DIR = RESULTS_DIR / "raw_fault"
FAULT_SUMMARY = RESULTS_DIR / "summary_phase_a_fault.csv"

METRICS: Tuple[Tuple[str, str], ...] = (
    ("admitted_intents", "count"),
    ("fault_affected_intents", "count"),
    ("fault_recovered_loop_intents", "count"),
    ("fault_recovery_loop_pct", "pct"),
    ("fault_recovered_with_preemption_intents", "count"),
    ("fault_recovery_with_preemption_pct", "pct"),
    ("fault_preemptions", "count"),
)


def _admit(conn, docs, graph) -> None:
    """Replay phase_a.py's admission sequence exactly."""
    for idx, doc in enumerate(docs, start=1):
        rec = IntentRecord.from_document(doc)
        rec.created_at = float(idx)
        rec.updated_at = float(idx)
        rec.state = IntentState.PENDING
        dbm.save_intent(conn, rec)
        decision, plan = assess(conn, rec, graph)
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


def _fault_link(conn, graph) -> str:
    """Same choice as phase_a.py: the link with the most reserved Mbit/s, lexicographic tie-break."""
    reserved = {topologies.canonical_link_name(u, v): 0.0 for u, v in graph.edges}
    for rec in dbm.active_intents(conn):
        plan = dbm.current_path(conn, rec.id)
        if plan is None:
            continue
        bw = dbm.effective_min_bandwidth_mbps(conn, rec)
        for lk in plan.links:
            if lk in reserved:
                reserved[lk] += bw
    return max(sorted(reserved), key=lambda lk: (reserved[lk],))


def _affected(conn, fault_link) -> List[IntentRecord]:
    out = []
    for rec in sorted(dbm.active_intents(conn), key=lambda r: (r.priority, r.created_at, r.id)):
        plan = dbm.current_path(conn, rec.id)
        if plan is not None and fault_link in plan.links:
            out.append(rec)
    return out


def _recover_like_control_loop(conn, fault_graph, affected) -> int:
    """Mirror ControlLoop.on_violation planning: no preemption."""
    recovered = 0
    for rec in affected:
        intent = dbm.load_intent(conn, rec.id)
        if intent is None or intent.state is not IntentState.ACTIVE:
            continue
        current = dbm.current_path(conn, intent.id)
        candidate = residual_graph(conn, fault_graph, exclude_intent_ids={intent.id})
        t_paths = tenant_paths(conn, exclude_intent_ids={intent.id})
        if current is not None:
            candidate.remove_edges_from(zip(current.switches, current.switches[1:]))
        new_plan, _ = compute_path(intent, candidate, t_paths)
        if new_plan is not None:
            dbm.save_path(conn, new_plan)  # reserves capacity before the next intent plans
            recovered += 1
    return recovered


def _recover_with_preemption(conn, fault_graph, affected) -> Tuple[int, int]:
    """phase_a.py's original method (admission, may preempt)."""
    recovered = preemptions = 0
    for rec in affected:
        cur = dbm.load_intent(conn, rec.id)
        if cur is None or cur.state is not IntentState.ACTIVE:
            continue
        dec, new_plan = assess(conn, cur, fault_graph)
        if dec.admitted and new_plan is not None:
            dbm.save_path(conn, new_plan)
            cur.current_path = new_plan
            dbm.save_intent(conn, cur)
            if dec.verdict is Verdict.PREEMPT and dec.preempted_intent_id:
                victim = dbm.load_intent(conn, dec.preempted_intent_id)
                if victim is not None:
                    victim.state = IntentState.PREEMPTED
                    dbm.save_intent(conn, victim)
                    preemptions += 1
            recovered += 1
    return recovered, preemptions


def run_single(n: int, h: int, seed: int) -> Dict[str, Any]:
    docs = workload.build_workload(n, h, seed)
    graph = topologies.build_graph(n)
    orig_hosts = compute_mod.HOSTS
    compute_mod.HOSTS = topologies.host_objects(n, h)
    conn = dbm.connect(":memory:")
    dbm.init_db(conn)
    twin = dbm.connect(":memory:")
    try:
        _admit(conn, docs, graph)
        admitted = len(dbm.active_intents(conn))
        if n == 1:
            return {"admitted_intents": admitted, **{m: "n/a" for m, _ in METRICS[1:]}}
        link = _fault_link(conn, graph)
        a, b = link.split("-")
        fault_graph = graph.copy()
        fault_graph.remove_edge(a, b)
        dbm.set_link_state(conn, link, False)
        conn.commit()
        conn.backup(twin)  # identical state for the preemption-based method
        affected = _affected(conn, link)
        loop_ok = _recover_like_control_loop(conn, fault_graph, affected)
        pre_ok, preemptions = _recover_with_preemption(twin, fault_graph, _affected(twin, link))
        k = len(affected)
        return {
            "admitted_intents": admitted,
            "fault_affected_intents": k,
            "fault_recovered_loop_intents": loop_ok,
            "fault_recovery_loop_pct": 100.0 * loop_ok / k if k else 100.0,
            "fault_recovered_with_preemption_intents": pre_ok,
            "fault_recovery_with_preemption_pct": 100.0 * pre_ok / k if k else 100.0,
            "fault_preemptions": preemptions,
        }
    finally:
        compute_mod.HOSTS = orig_hosts
        conn.close()
        twin.close()


def _original(n: int, h: int, seed: int) -> Dict[str, str]:
    with (RAW_DIR / f"e17a_N{n}_H{h}_s{seed}.csv").open(encoding="utf-8") as fh:
        return {r["metric"]: r["value"] for r in csv.DictReader(fh)}


def run_all() -> None:
    FAULT_RAW_DIR.mkdir(parents=True, exist_ok=True)
    grouped: Dict[Tuple[int, int, str], List[float]] = defaultdict(list)
    mismatches = []
    for n in topologies.SWITCH_COUNTS:
        for h in topologies.HOST_COUNTS:
            for seed in SEEDS:
                vals = run_single(n, h, seed)
                orig = _original(n, h, seed)
                if float(orig["admitted_intents"]) != float(vals["admitted_intents"]):
                    mismatches.append((n, h, seed, "admitted", orig["admitted_intents"], vals["admitted_intents"]))
                if n > 1:
                    for mine, theirs in (("fault_affected_intents", "fault_affected_intents"),
                                         ("fault_recovered_with_preemption_intents", "fault_recovered_intents")):
                        if float(orig[theirs]) != float(vals[mine]):
                            mismatches.append((n, h, seed, mine, orig[theirs], vals[mine]))
                out = FAULT_RAW_DIR / f"e17a_fault_N{n}_H{h}_s{seed}.csv"
                with out.open("w", newline="", encoding="utf-8") as fh:
                    w = csv.writer(fh, lineterminator="\n")
                    w.writerow(["metric", "value", "unit"])
                    for metric, unit in METRICS:
                        w.writerow([metric, _fmt_value(vals[metric]), unit])
                        if isinstance(vals[metric], (int, float)):
                            grouped[(n, h, metric)].append(float(vals[metric]))
    with FAULT_SUMMARY.open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh, lineterminator="\n")
        w.writerow(["N", "H", "metric", "unit", "n", "mean", "stdev", "ci95_low", "ci95_high", "min", "max"])
        for n in topologies.SWITCH_COUNTS:
            for h in topologies.HOST_COUNTS:
                for metric, unit in METRICS:
                    s = student_t_summary(grouped[(n, h, metric)])
                    w.writerow([n, h, metric, unit, s["n"]] + [_fmt_value(s[k]) for k in
                               ("mean", "stdev", "ci95_low", "ci95_high", "min", "max")])
    if mismatches:
        for m in mismatches:
            print("MISMATCH vs phase_a raw:", m)
        raise SystemExit(f"FAIL: {len(mismatches)} mismatches with the original Phase A runs")
    print("PASS: admitted sets and preemption-based fault counts match all 240 original Phase A runs")
    print(f"Wrote {FAULT_RAW_DIR} and {FAULT_SUMMARY}")


if __name__ == "__main__":
    run_all()
