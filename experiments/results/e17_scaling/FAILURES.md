# E17 Failures Log

Every failed command, test, or run during E17 (with UTC timestamp, exact error, and remediation).

1. **2026-11-27T18:25:47Z (UTC)** — Initial `pytest tests -q` in `sdn` container before `safe.directory` config:
   - Error: `fatal: detected dubious ownership in repository at '/app'` (`2 failed, 344 passed, 11 skipped`)
   - Action: Ran `docker compose exec -T sdn git config --global --add safe.directory /app`; re-running baseline `pytest tests -q` passed (`346 passed, 11 skipped`).
2. **2026-11-27T18:29:39Z (UTC)** — `experiments/e17_scaling/plots.py` KeyError during Phase A plotting:
   - Error: `KeyError: (7, 2, 'utilisation_pct')` at `plots.py:101` (`for h in ns_links` typo instead of `for n in ns_links`, same typo at line 129).
   - Action: Fixed both list comprehensions in `experiments/e17_scaling/plots.py` to iterate `for n in ns_links` and re-ran `plots.py`.
3. **2026-11-27T18:32:56Z (UTC)** — `experiments/e17_scaling/e17_live.sh` smoke test (`N=4, H=16, r1`):
   - Error: `FileNotFoundError: ... topo_N4_H16.json` because `TEAM16_TOPOLOGY_FILE` was exported before `topologies.to_json(...)` generated the JSON.
   - Action: Moved `export TEAM16_TOPOLOGY_FILE="${TOPO_JSON}"` after `topologies.to_json(...)` and re-ran.
4. **2026-11-27T18:34:20Z (UTC)** — `experiments/e17_scaling/e17_live.sh` smoke test (`N=4, H=16, r1`):
   - Error: `NameError: name 'du' is not defined` inside CPU monitor heredoc (caused by an unquoted `sed -i s/\\r$//` stripping the trailing `r` from `dur`), causing missing `ryu_cpu.json`.
   - Action: Restored `end_t = prev_t + dur` on line 327 of `experiments/e17_scaling/e17_live.sh` and re-ran.
5. **2026-11-27T18:58:52Z (UTC)** — Phase B batch self-check (`check_phase_b.py`) detected 4 race-affected runs at `H=64` (out of 30):
   - Errors:
     - `e17b_N3_H64_r3.csv`: `admitted=13` vs Phase A `s1=10`; `mean_flow_wire_mbps=1.885 < 1.9`; `max_link_reserved_mbps=26.000 > 20.0`
     - `e17b_N3_H64_r5.csv`: `admitted=13` vs Phase A `s1=10`; `mean_flow_wire_mbps=1.885 < 1.9`; `max_link_reserved_mbps=26.000 > 20.0`
     - `e17b_N4_H64_r1.csv`: `admitted=21` vs Phase A `s1=20`; `max_link_reserved_mbps=22.000 > 20.0`
     - `e17b_N4_H64_r3.csv`: `admitted=23` vs Phase A `s1=20`; `max_link_reserved_mbps=24.000 > 20.0`
   - Root cause: When 32 intents were burst-submitted to `api.py` while `ryu-manager` was already polling `_sync_intents_from_db()` every `0.5 s`, `controller.py:201-203` loaded a priority-3 intent `A` (`state='admitted'`), spent ~100 ms installing OVS HTB queues while `api.py` preempted `A` (`state='preempted'`), and then `controller.py` saved its stale in-memory `IntentRecord` with `state='active'`, resurrecting preempted victims (`src/` left unmodified per Hard Rule 2).
   - Action: Moved the 4 CSVs to `raw_live/excluded/*_race.csv` (never deleted/overwritten), reordered `experiments/e17_scaling/e17_live.sh` to start `api.py` and submit all `H/2` intents before launching `ryu-manager` and Mininet, and re-ran only those 4 tags via `run_phase_b.py`.
- **2026-11-27T19:05:30Z** — Phase B run N=4, H=64, tag=r1 attempt 1 failed (rc=1): `FAIL: intents stayed pending/admitted for r1`; moved any partial file to excluded/.
- **2026-11-27T19:07:52Z** — Phase B run N=4, H=64, tag=r1 attempt 2 failed (rc=1): `FAIL: intents stayed pending/admitted for r1`; moved any partial file to excluded/.
  - Root cause: Starting `ryu-manager` before `Mininet.start()` finished allowed Ryu's `_enforcement_loop()` to create OVS HTB qdisc `1:` on `s3-eth2` (`INT-002`) while `Mininet.start()` was still applying `TCLink` `tc` qdiscs on `(s3, s4)`, wiping `parent 1:0` so subsequent intents hit `HTB classes ['1:3']..['1:d'] did not appear on s3-eth2`, compounded by accumulated unreferenced OVSDB `qos`/`queue` rows across runs.
  - Action: Added `ovs-vsctl -- --all destroy qos -- --all destroy queue` to `clean_mininet()` and reordered `e17_live.sh` to start `Mininet` and wait for `mn_ready` before starting `ryu-manager`; re-ran remaining tags via `run_phase_b.py`.

## Corrections after review (28 Nov 2026)
- **Controller defect (entry 5) fixed in code, not only avoided.** `src/enforcement/controller.py` now promotes an intent to `active` only with a compare-and-set on its database state (`pending/admitted/active`); if the API preempted or withdrew it during installation, the just-installed rules are rolled back. `tests/test_controller_preemption_race.py` fails on the previous controller (state ends `active`) and passes on the fix. The 4 `_race.csv` runs stay in `raw_live/excluded/` as the evidence of the defect.
- **Phase A fault metric.** `phase_a.py` measured recovery by re-running admission, which may preempt; the live control loop never preempts, so Phase A overstated recovery at saturation (24-40% vs live 0%). `phase_a_fault.py` recomputes it with the control-loop planning on the same 240 admissions (`raw_fault/`, `summary_phase_a_fault.csv`); the original raw files are unchanged and the admission-based value is kept as a secondary column.
- **Lint.** Three ruff errors in the original commit (`check_phase_a.py` F541, `plots.py` F401, `tests/test_e17_topology_override.py` E402) were fixed so CI passes.
