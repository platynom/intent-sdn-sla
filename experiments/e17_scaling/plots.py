"""E17 Phase A figures -> experiments/figures_e17/ (PNG + PDF, 95% Student-t CI)."""

from __future__ import annotations

import csv
from pathlib import Path
from typing import Dict, Tuple

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

from experiments.e17_scaling import topologies

ROOT = Path(__file__).resolve().parents[2]
SUMMARY_PATH = ROOT / "experiments" / "results" / "e17_scaling" / "summary_phase_a.csv"
FAULT_SUMMARY_PATH = ROOT / "experiments" / "results" / "e17_scaling" / "summary_phase_a_fault.csv"
FIG_DIR = ROOT / "experiments" / "figures_e17"

COLORS = {
    1: "#7f7f7f",
    2: "#d62728",
    3: "#ff7f0e",
    4: "#2ca02c",
    5: "#1f77b4",
    7: "#9467bd",
}
H_COLORS = {
    8: "#1f77b4",
    16: "#2ca02c",
    32: "#ff7f0e",
    64: "#d62728",
}


def _load_summary(path: Path = SUMMARY_PATH) -> Dict[Tuple[int, int, str], dict]:
    data: Dict[Tuple[int, int, str], dict] = {}
    with path.open(newline="", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            n = int(row["N"])
            h = int(row["H"])
            m = row["metric"]
            if row["mean"] == "n/a":
                continue
            mean = float(row["mean"])
            lo = float(row["ci95_low"])
            hi = float(row["ci95_high"])
            data[(n, h, m)] = {
                "mean": mean,
                "err": max(0.0, hi - mean, mean - lo),
            }
    return data


def _save(fig: plt.Figure, stem: str) -> None:
    FIG_DIR.mkdir(parents=True, exist_ok=True)
    fig.tight_layout()
    fig.savefig(FIG_DIR / f"{stem}.png", dpi=200)
    fig.savefig(FIG_DIR / f"{stem}.pdf")
    plt.close(fig)


def generate_all() -> None:
    data = _load_summary()
    ns = list(topologies.SWITCH_COUNTS)
    hs = list(topologies.HOST_COUNTS)

    # 1) Admitted intents vs H (one line per N)
    fig, ax = plt.subplots(figsize=(7.2, 4.5))
    for n in ns:
        ys = [data[(n, h, "admitted_intents")]["mean"] for h in hs]
        es = [data[(n, h, "admitted_intents")]["err"] for h in hs]
        ax.errorbar(hs, ys, yerr=es, marker="o", capsize=3, color=COLORS[n], label=f"N={n}")
    ax.set_xticks(hs)
    ax.set_xlabel("Hosts H (offered intents = H/2)")
    ax.set_ylabel("Admitted intents (count)")
    ax.set_title("E17 Phase A: Admitted intents vs Hosts (95% CI)")
    ax.grid(True, alpha=0.3)
    ax.legend()
    _save(fig, "e17_admitted_vs_H")

    # 2) Rejection rate vs H (one line per N)
    fig, ax = plt.subplots(figsize=(7.2, 4.5))
    for n in ns:
        ys = [data[(n, h, "rejection_rate_pct")]["mean"] for h in hs]
        es = [data[(n, h, "rejection_rate_pct")]["err"] for h in hs]
        ax.errorbar(hs, ys, yerr=es, marker="o", capsize=3, color=COLORS[n], label=f"N={n}")
    ax.set_xticks(hs)
    ax.set_xlabel("Hosts H")
    ax.set_ylabel("Not-admitted rate (%)")
    ax.set_title("E17 Phase A: Rejection / Preemption rate vs Hosts (95% CI)")
    ax.grid(True, alpha=0.3)
    ax.legend()
    _save(fig, "e17_rejection_vs_H")

    # 3) Utilisation % vs N (one line per H, N >= 2)
    ns_links = [n for n in ns if n >= 2]
    fig, ax = plt.subplots(figsize=(7.2, 4.5))
    for h in hs:
        ys = [data[(n, h, "utilisation_pct")]["mean"] for n in ns_links]
        es = [data[(n, h, "utilisation_pct")]["err"] for n in ns_links]
        ax.errorbar(ns_links, ys, yerr=es, marker="s", capsize=3, color=H_COLORS[h], label=f"H={h}")
    ax.set_xticks(ns_links)
    ax.set_xlabel("Switches N (N=1 has no inter-switch links)")
    ax.set_ylabel("Fabric link utilisation (%)")
    ax.set_title("E17 Phase A: Link utilisation vs Switch count (95% CI)")
    ax.grid(True, alpha=0.3)
    ax.legend()
    _save(fig, "e17_utilisation_vs_N")

    # 4) Mbit/s per switch vs N (one line per H)
    fig, ax = plt.subplots(figsize=(7.2, 4.5))
    for h in hs:
        ys = [data[(n, h, "mbps_per_switch")]["mean"] for n in ns]
        es = [data[(n, h, "mbps_per_switch")]["err"] for n in ns]
        ax.errorbar(ns, ys, yerr=es, marker="s", capsize=3, color=H_COLORS[h], label=f"H={h}")
    ax.set_xticks(ns)
    ax.set_xlabel("Switches N")
    ax.set_ylabel("Admitted bandwidth per switch (Mbit/s)")
    ax.set_title("E17 Phase A: Admitted Mbit/s per switch vs Switch count (95% CI)")
    ax.grid(True, alpha=0.3)
    ax.legend()
    _save(fig, "e17_mbps_per_switch_vs_N")

    # 5) Fault recovery % vs N (one line per H, N >= 2).  Solid: the production
    # control loop (reroute without preemption, phase_a_fault.py).  Dashed: the
    # earlier admission-based method, which may preempt (phase_a.py).
    fault = _load_summary(FAULT_SUMMARY_PATH)
    fig, ax = plt.subplots(figsize=(7.2, 4.5))
    for h in hs:
        ys = [fault[(n, h, "fault_recovery_loop_pct")]["mean"] for n in ns_links]
        es = [fault[(n, h, "fault_recovery_loop_pct")]["err"] for n in ns_links]
        ax.errorbar(ns_links, ys, yerr=es, marker="D", capsize=3, color=H_COLORS[h],
                    label=f"H={h} control loop")
        ys = [fault[(n, h, "fault_recovery_with_preemption_pct")]["mean"] for n in ns_links]
        ax.plot(ns_links, ys, linestyle="--", marker="x", alpha=0.55, color=H_COLORS[h],
                label=f"H={h} if preemption allowed")
    ax.set_xticks(ns_links)
    ax.set_ylim(-5, 108)
    ax.set_xlabel("Switches N")
    ax.set_ylabel("Fault recovery of affected flows (%)")
    ax.set_title("E17 Phase A: Single-link fault recovery vs Switch count (95% CI)")
    ax.grid(True, alpha=0.3)
    ax.legend(fontsize=7, ncol=2)
    _save(fig, "e17_fault_recovery_vs_N")

    # 6) Flow rules per switch vs H (one line per N)
    fig, ax = plt.subplots(figsize=(7.2, 4.5))
    for n in ns:
        ys = [data[(n, h, "flow_rules_per_switch_mean")]["mean"] for h in hs]
        es = [data[(n, h, "flow_rules_per_switch_mean")]["err"] for h in hs]
        ax.errorbar(hs, ys, yerr=es, marker="o", capsize=3, color=COLORS[n], label=f"N={n}")
    ax.set_xticks(hs)
    ax.set_xlabel("Hosts H")
    ax.set_ylabel("Mean flow rules per switch (entries)")
    ax.set_title("E17 Phase A: Flow rules per switch vs Hosts (95% CI)")
    ax.grid(True, alpha=0.3)
    ax.legend()
    _save(fig, "e17_flow_rules_vs_H")

    print(f"Generated 6 PNG+PDF figure pairs in {FIG_DIR}")


if __name__ == "__main__":
    generate_all()
