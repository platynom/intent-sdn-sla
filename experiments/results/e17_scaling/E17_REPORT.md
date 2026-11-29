# E17: Switches-vs-Hosts Scaling Study Report

## 1. Purpose

This study addresses the faculty review question: **what happens when a single-controller SDN fabric uses fewer switches than hosts (`N < H`) under scarce link capacity (`20 Mbit/s` per inter-switch link)?** Specifically, as switch count `N` shrinks and host count `H` grows, we measure admission capacity, link utilisation, bandwidth efficiency per switch (`Mbit/s/switch`), OpenFlow rule footprint, admission latency, single Ryu controller CPU load, and single-link fault survival—to identify scalability limits and the most resource-efficient fabric design. Poor fault survival at small switch counts is an expected empirical finding, not an error.

---

## 2. Topology Family

Every topology connects `H/2` source hosts (`h1..h(H/2)`, `10.0.0.1..10.0.0.{H/2}`) `[configured]` to ingress switch `s1` and `H/2` sink hosts (`h(H/2+1)..hH`, `10.0.0.{H/2+1}..10.0.0.{H}`) `[configured]` to egress switch `sN` (all hosts on `s1` when `N = 1`). All inter-switch links have capacity `20 Mbit/s` `[configured]` and one-way delay `2 ms` `[configured]`.

| `N` (Switches) | Inter-Switch Links | Disjoint `s1 -> sN` Paths | Total Fabric Capacity (`Mbit/s`) | Min-Cut Capacity (`Mbit/s`) | Tested Hosts `H` |
|---:|---|---:|---:|---:|---|
| 1 `[configured]` | *(none — single switch)* | Degenerate (local `s1`) | `n/a` | Local switch | 8, 16, 32, 64 `[configured]` |
| 2 `[configured]` | `s1-s2` (1 link) | 1 `[configured]` | 20 `[configured]` | 20 `[configured]` | 8, 16, 32, 64 `[configured]` |
| 3 `[configured]` | `s1-s2`, `s2-s3` (2 links) | 1 `[configured]` | 40 `[configured]` | 20 `[configured]` | 8, 16, 32, 64 `[configured]` |
| 4 `[configured]` | `s1-s2`, `s2-s4`, `s1-s3`, `s3-s4` (4 links, ring) | 2 `[configured]` | 80 `[configured]` | 40 `[configured]` | 8, 16, 32, 64 `[configured]` |
| 5 `[configured]` | `s1-s2-s5`, `s1-s3-s5`, `s1-s4-s5` (6 links) | 3 `[configured]` | 120 `[configured]` | 60 `[configured]` | 8, 16, 32, 64 `[configured]` |
| 7 `[configured]` | `s1-s2-s3-s7`, `s1-s4-s5-s7`, `s1-s6-s7` (8 links) | 3 `[configured]` | 160 `[configured]` | 60 `[configured]` | 8, 16, 32, 64 `[configured]` |

---

## 3. Workload

For each `(N, H)` cell:
- **Offered intents**: `H/2` intents (`4, 8, 16, 32` for `H in {8, 16, 32, 64}`) `[configured]`.
- **Flow pairing**: intent `i` (`1..H/2`) routes from source `h{i}` to sink `h{H/2 + i}`, `proto = udp`, `dport = 6000 + i` `[configured]`.
- **SLA guarantees**: `min_bandwidth_mbps = 2` `[configured]`, `max_latency_ms = 50` `[configured]`, `consistency = relaxed` `[configured]`, `on_violation = reroute` `[configured]`.
- **Priority mix**: every 4th intent (`i % 4 == 0`) has `priority = 1` `[configured]`; all others have `priority = 3` `[configured]`.
- **Arrival order**: randomized permutation with `seed = 1..10` (`n = 10` per cell in Phase A; `seed = 1` across `n = 5` live runs per cell in Phase B) `[configured]`. All generated documents pass `src.intent_manager.validator.validate`.

---

## 4. KPI Definitions

- **Intent reconciliation**: `admitted_intents + rejected_intents + preempted_intents == offered_intents` (`preempted_intents` tracked separately from initial rejections; `rejection_rate_pct = 100 * (rejected_intents + preempted_intents) / offered_intents`, so `rejection_rate_pct == 100 * (1 - admitted_intents / offered_intents)`).
- **`admitted_mbps`**: sum of `min_bandwidth_mbps` across active intents (`2 Mbit/s` × `admitted_intents`).
- **`utilisation_pct`**: `100 * sum(reserved_mbps across inter-switch links) / sum(capacity_mbps across inter-switch links)` (`n/a` for `N = 1`).
- **`mbps_per_switch`**: `admitted_mbps / N`.
- **`flow_rules_per_switch_mean`** (Phase A): mean across `s1..sN` of `2` OpenFlow rules (forward + reverse) per active intent traversing each switch. Phase B additionally measures actual OVS entries via `ovs-ofctl -O OpenFlow13 dump-flows` (total entries including 1 table-miss entry per switch, plus intent-only entries).
- **`mean_admission_ms`** / **`p95_admission_ms`** (Phase A): `time.perf_counter()` around production `src.admission.feasibility.assess(conn, rec, graph)`. Phase B reports HTTP `POST /intent` latency (`mean_api_admission_ms`, `p95_api_admission_ms`).
- **Fault recovery (Phase A)**: after failing the inter-switch link with the highest reserved Mbit/s, the share of affected active intents that get a new path. **Primary metric, `fault_recovery_loop_pct`** (`phase_a_fault.py`, added 28 Nov 2026): replays the production control-loop planning (`ControlLoop.on_violation`: residual graph without the intent's own reservation, current path removed, tenant isolation, `compute_path`, **no preemption**), each recovered path reserving capacity before the next intent plans. **Secondary, `fault_recovery_with_preemption_pct`**: the original Phase A method (`assess()`, which may preempt lower-priority intents); this is *not* what the live system does, and it overstated recovery at saturation (see Section 7, finding 5). Phase B measures live recovery through `OFPPortStatus` -> `ControlLoop.on_violation`.
- **Phase B data-plane & CPU metrics**: 20 s concurrent `udp_load.py` (`2 Mbit/s` per active flow) measured at sink host namespaces (`mean_flow_wire_mbps`, `mean_flow_loss_pct`, using `1246` bytes/datagram on-wire) and Ryu CPU % sampled every `1 s` via `/proc/<RYU_PID>/stat`.

---

## 5. Phase A Results (240 Control-Plane Runs: 24 Cells × 10 Seeds)

All values below are `[measured]` means across `n = 10` seeds; `[lo, hi]` shows two-sided 95% Student's t confidence intervals (`df = 9`, `t_0.975,9 = 2.262`). Cells with zero variance across seeds report exact deterministic values without redundant `[x, x]` repetition.

| `N` | `H` | Admitted `[95% CI]` | Rejection / Preempted (%) | Utilisation (%) | Mbit/s per Switch | Fault Recovery, control loop (%) `[95% CI]` | Fault Recovery if preemption allowed (%) | Rules / Switch (mean) | Mean Admission (ms) `[95% CI]` |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | 8 | 4.00 † | 0.00 | n/a | 8.00 † | n/a | n/a | 8.00 | 0.370 [0.336, 0.405] |
| 1 | 16 | 8.00 † | 0.00 | n/a | 16.00 † | n/a | n/a | 16.00 | 0.485 [0.456, 0.513] |
| 1 | 32 | 16.00 † | 0.00 | n/a | 32.00 † | n/a | n/a | 32.00 | 0.814 [0.676, 0.952] |
| 1 | 64 | 32.00 † | 0.00 | n/a | 64.00 † | n/a | n/a | 64.00 | 1.577 [1.384, 1.771] |
| 2 | 8 | 4.00 | 0.00 | 40.00 | 4.00 | 0.00 | 0.00 | 8.00 | 0.464 [0.398, 0.529] |
| 2 | 16 | 8.00 | 0.00 | 80.00 | 8.00 | 0.00 | 0.00 | 16.00 | 0.627 [0.564, 0.690] |
| 2 | 32 | 10.00 | 37.50 | 100.00 | 10.00 | 0.00 | 0.00 | 20.00 | 0.946 [0.902, 0.991] |
| 2 | 64 | 10.00 | 68.75 | 100.00 | 10.00 | 0.00 | 0.00 | 20.00 | 1.086 [0.996, 1.176] |
| 3 | 8 | 4.00 | 0.00 | 40.00 | 2.67 | 0.00 | 0.00 | 8.00 | 0.428 [0.386, 0.469] |
| 3 | 16 | 8.00 | 0.00 | 80.00 | 5.33 | 0.00 | 0.00 | 16.00 | 0.575 [0.549, 0.602] |
| 3 | 32 | 10.00 | 37.50 | 100.00 | 6.67 | 0.00 | 0.00 | 20.00 | 0.880 [0.822, 0.939] |
| 3 | 64 | 10.00 | 68.75 | 100.00 | 6.67 | 0.00 | 0.00 | 20.00 | 1.166 [1.120, 1.212] |
| 4 | 8 | 4.00 | 0.00 | 20.00 | 2.00 | 100.00 | 100.00 | 6.00 | 0.653 [0.524, 0.783] |
| 4 | 16 | 8.00 | 0.00 | 40.00 | 4.00 | 100.00 | 100.00 | 12.00 | 0.671 [0.608, 0.733] |
| 4 | 32 | 16.00 | 0.00 | 80.00 | 8.00 | 25.00 | 27.50 [23.73, 31.27] | 24.00 | 1.073 [0.761, 1.385] |
| 4 | 64 | 20.00 | 37.50 | 100.00 | 10.00 | 0.00 | 40.00 [33.26, 46.74] | 30.00 | 1.564 [1.481, 1.647] |
| 5 | 8 | 4.00 | 0.00 | 13.33 | 1.60 | 100.00 | 100.00 | 4.80 | 0.573 [0.547, 0.599] |
| 5 | 16 | 8.00 | 0.00 | 26.67 | 3.20 | 100.00 | 100.00 | 9.60 | 0.830 [0.768, 0.891] |
| 5 | 32 | 16.00 | 0.00 | 53.33 | 6.40 | 100.00 | 100.00 | 19.20 | 0.981 [0.925, 1.037] |
| 5 | 64 | 30.00 | 6.25 | 100.00 | 12.00 | 0.00 | 23.00 [15.42, 30.58] | 36.00 | 1.639 [1.604, 1.673] |
| 7 | 8 | 4.00 | 0.00 | 12.50 | 1.14 | 100.00 | 100.00 | 4.00 | 0.699 [0.651, 0.748] |
| 7 | 16 | 8.00 | 0.00 | 26.25 | 2.29 | 100.00 | 100.00 | 8.29 | 0.874 [0.837, 0.912] |
| 7 | 32 | 16.00 | 0.00 | 52.50 | 4.57 | 100.00 | 100.00 | 16.57 | 1.142 [1.068, 1.216] |
| 7 | 64 | 30.00 | 6.25 | 100.00 | 8.57 | 0.00 | 24.00 [16.31, 31.69] | 31.43 | 2.153 [2.005, 2.301] |

† `N = 1` has no inter-switch link, so admission is unconstrained and every offered intent is admitted; its admitted count and Mbit/s per switch are not capacity results and are excluded from the comparisons in Section 7.

Figures (PNG + PDF) are saved in `experiments/figures_e17/`: `e17_admitted_vs_H`, `e17_rejection_vs_H`, `e17_utilisation_vs_N`, `e17_mbps_per_switch_vs_N`, `e17_fault_recovery_vs_N`, `e17_flow_rules_vs_H`.

---

## 6. Phase B Results (30 Live Mininet + OVS + Ryu Runs: 6 Cells × 5 Runs)

All values below are `[measured]` across `n = 5` live runs per cell (`95%` Student's t CI, `df = 4`, `t_0.975,4 = 2.776`).

| `N` | `H` | Admitted / Offered | Mean Wire Throughput (Mbit/s) `[95% CI]` | Mean Loss (%) | OVS Intent Rules / Switch (mean / max) | Ryu CPU (%) `[95% CI]` | Mean API Admission (ms) `[95% CI]` | Live Fault Recovery (%) | Mean Fault Recovery (ms) `[95% CI]` |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 3 | 16 | 8 / 8 | 1.9996 | 0.000 | 16.0 / 16 | 0.50 [0.40, 0.60] | 6.34 [3.28, 9.41] | n/a | n/a |
| 3 | 64 | 10 / 32 | 1.9996 | 0.000 | 20.0 / 20 | 0.63 [0.35, 0.91] | 10.64 [3.85, 17.42] | n/a | n/a |
| 4 | 16 | 8 / 8 | 1.9996 | 0.000 | 12.0 / 16 | 0.53 [0.50, 0.56] | 5.73 [5.05, 6.42] | 100.00 | 222.7 [187.1, 258.3] |
| 4 | 64 | 20 / 32 | 1.9996 [1.9996, 1.9996] | 0.000 | 30.0 / 40 | 1.11 [0.78, 1.43] | 13.87 [3.97, 23.78] | 0.00 | n/a |
| 7 | 16 | 8 / 8 | 1.9996 [1.9995, 1.9996] | 0.000 | 8.29 / 16 | 0.77 [0.48, 1.06] | 8.74 [2.88, 14.60] | 100.00 | 422.1 [189.2, 655.1] |
| 7 | 64 | 30 / 32 | 1.9995 [1.9994, 1.9996] | 0.000 | 31.43 / 60 | 1.77 [1.16, 2.37] | 13.35 [3.11, 23.59] | 0.00 | n/a |

*(Total OVS table entries per switch = intent rules + 1 OpenFlow table-miss entry per switch, e.g., `32.43` mean / `61` max at `N=7, H=64` `[measured]`.)*

---

## 7. Key Findings

1. **Where capacity rejections begin**: Under `20 Mbit/s` `[configured]` inter-switch links and `2 Mbit/s` `[configured]` intents, single-path fabrics (`N = 2` and `N = 3`, min-cut `20 Mbit/s`) saturate at `10` `[measured]` active intents and begin rejecting/preempting at `H = 32` (`37.50%` `[measured]` not admitted), climbing to `68.75%` `[measured]` at `H = 64`. Doubling the min-cut via the 2-path `N = 4` ring pushes zero-rejection capacity to `H = 32` (`16/16` admitted `[measured]`), with rejections starting only at `H = 64` (`37.50%` `[measured]`, `20/32` active). Expanding to 3 disjoint paths (`N = 5` and `N = 7`, `60 Mbit/s` cut) cuts `H = 64` rejection to just `6.25%` (`30/32` active `[measured]`).
2. **Most switch-efficient topology (`Mbit/s/switch`)**: Excluding the degenerate single-switch case `N = 1` (which uses zero inter-switch links and delivers `64.00 Mbit/s/switch` `[measured]` locally at `H = 64`), **`N = 5` achieves the highest bandwidth per switch at `12.00 Mbit/s/switch`** (`60.0 Mbit/s` across `5` switches `[measured]`), outperforming the 7-switch project topology (`N = 7`, `8.57 Mbit/s/switch` `[measured]`) by `+40.0%` while preserving identical admitted capacity (`30/32` intents) and eliminating `2` redundant transit switches (`s3`, `s6` equivalents). Conversely, `N = 3` is strictly dominated by `N = 2` (same `10`-intent cap, lower `6.67` vs `10.00 Mbit/s/switch`). *Scope:* this holds for the E17 family, where every link is `20 Mbit/s`, so `N = 5` and `N = 7` have the same `60 Mbit/s` min-cut; it is not a statement about the project's original 7-switch topology (`100/50/40 Mbit/s` routes).
3. **Minimum fault-tolerant switch count**: **`N = 4` (ring) is the smallest switch count capable of surviving a single inter-switch link failure**, achieving `100.00%` `[measured]` recovery at `H = 8` (`2/2` flows) and `H = 16` (`4/4` flows) in both Phase A and Phase B (live `mean = 222.7 ms` `[187.1, 258.3 ms]` `[measured]`, faster than `N = 7`'s `422.1 ms` `[189.2, 655.1 ms]`). At `N = 2` and `N = 3`, single-link fault recovery is `0.00%` `[measured]` because any core link failure partitions `s1` from `sN`. Even with multi-path `N >= 4`, once surviving paths approach saturation, control-loop recovery collapses: `25.00%` at `N = 4, H = 32` and `0.00%` at `H = 64` for `N = 4, 5, 7` `[measured, phase_a_fault.py]`, matching the live `0.00%` in Phase B. Allowing preemption during recovery would raise this to `23.0%–40.0%` at `H = 64`, but the production control loop does not preempt.
4. **Control-plane scaling (flow rules, admission time, Ryu CPU)**:
   - OpenFlow rules concentrate at ingress/egress (`s1`, `sN`), peaking at `60` intent rules (`61` total with table-miss `[measured]`) on `s1`/`s4`/`s7` at `N = 5, 7, H = 64`.
   - Phase A per-intent admission latency grows smoothly from `0.370 ms` (`N=1, H=8`) to `2.153 ms` (`N=7, H=64`, `[2.005, 2.301 ms]` `[measured]`); live HTTP `POST /intent` times stay around `5.73–13.87 ms` `[measured]`.
   - Single-controller Ryu CPU during active `20 s` forwarding stays low across all live runs, rising monotonically with `N` and `H` from `0.50%` (`N=3, H=16`) to `1.77%` (`N=7, H=64`, peak `1 s` sample `3.99%` `[measured]`).
5. **Phase A vs. Phase B behavioral findings**:
   - Across all 30 verified live runs, data-plane enforcement delivers full guaranteed rates (`1.9995–1.9996 Mbit/s` per flow, `0.000%` loss `[measured]`) without exceeding the `20 Mbit/s` link cap.
   - At `H = 64` saturation (`N = 4` and `N = 7`), Phase B observed **`0.00%` `[measured]` live fault recovery**. The control-loop Phase A metric gives the same `0.00%`; the earlier Phase A figure (`40.00%` / `24.00%`) came from re-running admission, which may preempt, while `ControlLoop.on_violation()` reroutes without preemption. Phase A and Phase B now agree in every live cell (`N = 4, 7`; `H = 16` 100%, `H = 64` 0%).
   - **Controller defect found and fixed.** During the first Phase B runs (`FAILURES.md`), burst-submitting `32` intents while Ryu was already polling every `0.5 s` let `src/enforcement/controller.py` overwrite a just-preempted intent with its stale in-memory `ACTIVE` record after a slow HTB queue install, resurrecting the victim: up to `26 Mbit/s` of guarantees on a `20 Mbit/s` link (`raw_live/excluded/*_race.csv`, 4 runs). The 30 Phase B runs avoided it by submitting before Ryu started. On 28 Nov 2026 the controller was fixed (compare-and-set: promote to `ACTIVE` only if the database still says `pending/admitted/active`, otherwise roll back the just-installed rules); `tests/test_controller_preemption_race.py` reproduces the defect on the old code and passes on the fix. **Live confirmation (29 Nov 2026, 10 runs):** the same burst order (`E17_BURST_AFTER_RYU=1`, `N = 3` and `N = 4`, `H = 64`, 5 runs each) on the fixed controller admitted exactly the Phase A count in every run (`10/32` and `20/32` `[measured]`) while `5`–`6` intents per run were preempted during installation; no preempted intent was resurrected, maximum reserved load was `20.0/20 Mbit/s` on every link (vs `22`–`26 Mbit/s` in the 4 pre-fix runs), and every admitted flow received `1.9996 Mbit/s` with `0.000%` loss `[measured]` (`raw_live_burst/`, `summary_phase_b_burst.csv`, `check_burst.py`: ALL PASS).

---

## 8. Limitations

- **Emulated environment**: All Phase B measurements ran on Mininet + Open vSwitch (`linux-htb` + `netem`) inside one Linux container rather than hardware TCAM/P4 switches.
- **Single Ryu controller**: No controller clustering or multi-domain control plane was evaluated; CPU headroom remains high only up to `N = 7`, `H = 64`.
- **Uniform synthetic topology & workload**: All inter-switch links were fixed at `20 Mbit/s` `[configured]` and `2 ms` `[configured]`, and all flows were uniform `2 Mbit/s` `[configured]` UDP streams between `s1` and `sN` (`50 ms` delay bound `[configured]`, relaxed update consistency `[configured]`).
- **Submission order in Phase B**: the 30 reported live runs submit the intent batch before Ryu starts (the workaround used before the controller fix). The burst-while-running order was re-run after the fix (`E17_BURST_AFTER_RYU=1`, 10 runs, all pass; `raw_live_burst/`).

---

## 9. Complete File Inventory

### Code (`experiments/e17_scaling/`)
- `experiments/e17_scaling/phase_a_fault.py` (control-loop fault metric, 28 Nov 2026)
- `experiments/e17_scaling/check_burst.py` (live burst re-run checks)
- `experiments/e17_scaling/__init__.py`
- `experiments/e17_scaling/topologies.py`
- `experiments/e17_scaling/workload.py`
- `experiments/e17_scaling/phase_a.py`
- `experiments/e17_scaling/plots.py`
- `experiments/e17_scaling/check_phase_a.py`
- `experiments/e17_scaling/e17_live.sh`
- `experiments/e17_scaling/run_phase_b.py`
- `experiments/e17_scaling/check_phase_b.py`

### Topology Override & Unit Test
- `topology/topology_spec.py` (added opt-in `_apply_topology_override()` block at end of file)
- `tests/test_e17_topology_override.py`

### Data, Figures, & Documentation
- `experiments/results/e17_scaling/raw/e17a_N{N}_H{H}_s{1..10}.csv` (`240` files)
- `experiments/results/e17_scaling/summary_phase_a.csv` (`432` summary rows)
- `experiments/results/e17_scaling/raw_live/e17b_N{3,4,7}_H{16,64}_r{1..5}.csv` (`30` clean live CSVs)
- `experiments/results/e17_scaling/raw_live/excluded/e17b_N{3,4}_H64_r{1,3,5}_race.csv` (`4` race-affected runs preserved in `excluded/`)
- `experiments/results/e17_scaling/summary_phase_b.csv` (`138` summary rows)
- `experiments/results/e17_scaling/raw_fault/e17a_fault_N{N}_H{H}_s{1..10}.csv` (`240` files) and `summary_phase_a_fault.csv`
- `src/enforcement/controller.py` (compare-and-set fix) and `tests/test_controller_preemption_race.py`
- `experiments/results/e17_scaling/raw_live_burst/e17b_N{3,4}_H64_burst_r{1..5}.csv` (`10` live burst re-runs on the fixed controller) and `summary_phase_b_burst.csv`
- `experiments/results/e17_scaling/E17_REPORT.md`
- `experiments/results/e17_scaling/FAILURES.md`
- `experiments/figures_e17/e17_{admitted_vs_H,rejection_vs_H,utilisation_vs_N,mbps_per_switch_vs_N,fault_recovery_vs_N,flow_rules_vs_H}.{png,pdf}` (`12` figure files)
