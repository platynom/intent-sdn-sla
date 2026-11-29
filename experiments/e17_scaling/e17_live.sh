#!/usr/bin/env bash
# E17 Phase B: Live Mininet + single Ryu controller + REST API run for one (N, H, tag).
set -euo pipefail

if [ "$#" -lt 3 ]; then
    echo "Usage: $0 <N> <H> <TAG> [DURATION_S]" >&2
    exit 2
fi

N="$1"
H="$2"
TAG="$3"
DURATION="${4:-20}"
REPO_PATH="/app"

TMP_DIR="$(mktemp -d /tmp/team16-e17live.XXXXXX)"
TOPO_JSON="${TMP_DIR}/topo_N${N}_H${H}.json"
export TEAM16_DB_PATH="${TMP_DIR}/state.db"
export PYTHONPATH="${REPO_PATH}"

LOG_DIR="/var/log/team16/e17"
mkdir -p "${LOG_DIR}" /var/run/team16

clean_mininet() {
    pkill -9 -f "ryu-manager" >/dev/null 2>&1 || true
    pkill -9 -f "src.intent_manager.api:app" >/dev/null 2>&1 || true
    pkill -9 -f "Team16Topo" >/dev/null 2>&1 || true
    pkill -9 -f "udp_load.py" >/dev/null 2>&1 || true
    timeout 15s python3.9 /usr/local/bin/mn -c >/dev/null 2>&1 || true
    for switch in s1 s2 s3 s4 s5 s6 s7; do
        if ovs-dpctl show ovs-system 2>/dev/null \
            | grep -Eq "port [0-9]+: ${switch} \\(internal\\)"; then
            ovs-dpctl del-if ovs-system "${switch}" >/dev/null 2>&1 || true
        fi
    done
    ovs-vsctl -- --all destroy qos -- --all destroy queue >/dev/null 2>&1 || true
    rm -f /var/run/team16/*.pid
}

RYU_PID="" API_PID="" TOPO_PID=""
RX_PIDS=() LOAD_PIDS=()
cleanup() {
    for pid in "${LOAD_PIDS[@]:-}" "${RX_PIDS[@]:-}"; do
        if [ -n "${pid}" ] && kill -0 "${pid}" 2>/dev/null; then
            kill -9 "${pid}" 2>/dev/null || true
        fi
    done
    if [ -n "${TOPO_PID}" ] && kill -0 "${TOPO_PID}" 2>/dev/null; then
        printf "stop\n" > "${TMP_DIR}/mn_cmd" 2>/dev/null || true
        sleep 1
        kill "${TOPO_PID}" 2>/dev/null || true
        wait "${TOPO_PID}" 2>/dev/null || true
    fi
    for pid in "${API_PID:-}" "${RYU_PID:-}"; do
        if [ -n "${pid}" ] && kill -0 "${pid}" 2>/dev/null; then
            kill "${pid}" 2>/dev/null || true
            wait "${pid}" 2>/dev/null || true
        fi
    done
    clean_mininet
    rm -rf "${TMP_DIR}"
}
trap cleanup EXIT INT TERM

clean_mininet

# Generate topology JSON first, then export TEAM16_TOPOLOGY_FILE and initialize clean DB
unset TEAM16_TOPOLOGY_FILE
python3.9 -c "
from experiments.e17_scaling import topologies
from src.common import db
topologies.to_json(${N}, ${H}, '${TOPO_JSON}')
conn = db.connect()
db.init_db(conn)
conn.close()
"
export TEAM16_TOPOLOGY_FILE="${TOPO_JSON}"

# Start Intent API and submit H/2 seed-1 intents before starting Ryu, so admission +
# preemption settle atomically in SQLite without controller.py's 0.5 s enforcement
# loop overwriting a freshly preempted intent back to active.
PYTHONPATH="${REPO_PATH}" \
    python3.9 -m uvicorn src.intent_manager.api:app \
    --host 127.0.0.1 --port 8000 >"${LOG_DIR}/api-${TAG}.log" 2>&1 &
API_PID=$!

api_ready=0
for _ in $(seq 1 50); do
    if curl -sf http://127.0.0.1:8000/intents >/dev/null 2>&1; then
        api_ready=1
        break
    fi
    sleep 0.2
done
[ "${api_ready}" = "1" ] || { echo "FAIL: API did not start for ${TAG}"; cat "${LOG_DIR}/api-${TAG}.log"; exit 1; }

# Submit H/2 seed-1 intents via REST API and record admission latencies.
# E17_BURST_AFTER_RYU=1 submits them as a burst while Ryu is already running
# (the condition that exposed the controller preemption race); default 0 keeps
# the original Phase B order (submit before Ryu starts).
submit_intents() {
python3.9 - "${N}" "${H}" "${TMP_DIR}" <<'PY'
import json
import sys
import time
import urllib.request
from pathlib import Path
from experiments.e17_scaling import workload

n = int(sys.argv[1])
h = int(sys.argv[2])
tmp_dir = Path(sys.argv[3])

docs = workload.build_workload(n, h, seed=1)
latencies = []
for doc in docs:
    body = json.dumps(doc).encode("utf-8")
    req = urllib.request.Request(
        "http://127.0.0.1:8000/intent",
        data=body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    t0 = time.perf_counter()
    with urllib.request.urlopen(req, timeout=15) as resp:
        code = resp.status
        resp.read()
    dt_ms = (time.perf_counter() - t0) * 1000.0
    if code != 201:
        raise RuntimeError(f"POST /intent failed: HTTP {code}")
    latencies.append(dt_ms)

(tmp_dir / "api_latencies.json").write_text(json.dumps(latencies))
PY
}
E17_BURST_AFTER_RYU="${E17_BURST_AFTER_RYU:-0}"
if [ "${E17_BURST_AFTER_RYU}" != "1" ]; then
    submit_intents
fi

# Start Mininet first and wait until net.start() finishes configuring all TCLink
# tc/netem qdiscs before Ryu connects and begins installing HTB QoS queues.
python3.9 -u -c "
import time
from pathlib import Path
from mininet.net import Mininet
from mininet.node import RemoteController, OVSSwitch
from mininet.link import TCLink
from topology.team16_topo import Team16Topo

cmd_path = Path('${TMP_DIR}/mn_cmd')
done_path = Path('${TMP_DIR}/mn_cmd.done')

net = Mininet(topo=Team16Topo(), switch=OVSSwitch, link=TCLink,
              controller=None, autoSetMacs=True, autoStaticArp=True)
net.addController('c0', controller=RemoteController, ip='127.0.0.1', port=6653)
net.start()
pid_dir = Path('/var/run/team16')
for host in net.hosts:
    (pid_dir / f'{host.name}.pid').write_text(str(host.pid))
Path('${TMP_DIR}/mn_ready').write_text('1')

deadline = time.time() + 400
while time.time() < deadline:
    if cmd_path.exists():
        cmd = cmd_path.read_text().strip()
        cmd_path.unlink()
        if cmd == 'stop':
            break
        if cmd.startswith('link_down '):
            _, sa, sb = cmd.split()
            t_down = time.time()
            net.configLinkStatus(sa, sb, 'down')
            done_path.write_text(f'{t_down:.6f}')
    time.sleep(0.05)

net.stop()
" >"${LOG_DIR}/topo-${TAG}.log" 2>&1 &
TOPO_PID=$!

mn_ready=0
for _ in $(seq 1 150); do
    if [ -f "${TMP_DIR}/mn_ready" ]; then
        mn_ready=1
        break
    fi
    sleep 0.2
done
[ "${mn_ready}" = "1" ] || { echo "FAIL: Mininet failed to start for ${TAG}"; cat "${LOG_DIR}/topo-${TAG}.log"; exit 1; }

# Start single Ryu controller after Mininet TCLink qdiscs are settled
PYTHONPATH="${REPO_PATH}:/usr/lib/python3/dist-packages" \
    ryu-manager --ofp-tcp-listen-port 6653 \
    "${REPO_PATH}/src/enforcement/controller.py" >"${LOG_DIR}/ryu-${TAG}.log" 2>&1 &
RYU_PID=$!

for _ in $(seq 1 50); do
    if python3.9 -c "import socket; s=socket.socket(); s.settimeout(0.2); s.connect(('127.0.0.1', 6653)); s.close()" 2>/dev/null; then
        break
    fi
    sleep 0.2
done

# Wait until all N switches have table-miss CONTROLLER rule
for sw_idx in $(seq 1 "${N}"); do
    sw="s${sw_idx}"
    ok=0
    for _ in $(seq 1 60); do
        if ovs-ofctl -O OpenFlow13 dump-flows "${sw}" 2>/dev/null | grep -q "CONTROLLER"; then
            ok=1
            break
        fi
        sleep 0.2
    done
    [ "${ok}" = "1" ] || { echo "FAIL: switch ${sw} not ready"; exit 1; }
done
sleep 0.5

if [ "${E17_BURST_AFTER_RYU}" = "1" ]; then
    submit_intents
fi

# Wait for Ryu enforcement loop to activate all admitted intents
ready_active=0
for _ in $(seq 1 240); do
    pending_cnt=$(python3.9 -c "
from src.common import db
c = db.connect()
print(c.execute(\"SELECT COUNT(*) FROM intents WHERE state IN ('pending','admitted')\").fetchone()[0])
c.close()
")
    if [ "${pending_cnt}" = "0" ]; then
        ready_active=1
        break
    fi
    sleep 0.25
done
[ "${ready_active}" = "1" ] || { echo "FAIL: intents stayed pending/admitted for ${TAG}"; exit 1; }
sleep 0.5

# Record OVS OpenFlow13 rule counts per switch
python3.9 - "${N}" "${TMP_DIR}" <<'PY'
import json
import subprocess
import sys
from pathlib import Path

n = int(sys.argv[1])
tmp_dir = Path(sys.argv[2])
total_counts = []
intent_counts = []
for idx in range(1, n + 1):
    sw = f"s{idx}"
    out = subprocess.check_output(["ovs-ofctl", "-O", "OpenFlow13", "dump-flows", sw], text=True)
    lines = [ln.strip() for ln in out.splitlines() if "cookie=" in ln]
    total_counts.append(len(lines))
    intent_lines = [ln for ln in lines if "priority=0 " not in ln and "CONTROLLER" not in ln]
    intent_counts.append(len(intent_lines))

(tmp_dir / "ovs_rules.json").write_text(json.dumps({
    "total_counts": total_counts,
    "intent_counts": intent_counts,
}))
PY

# Start UDP load+probe receivers for every ACTIVE intent
python3.9 - "${TMP_DIR}" <<'PY' > "${TMP_DIR}/active_flows.tsv"
import sys
from pathlib import Path
from src.common import db
from topology.topology_spec import HOSTS

tmp_dir = Path(sys.argv[1])
ip_to_host = {h.ip: h.name for h in HOSTS}
conn = db.connect()
for rec in db.active_intents(conn):
    src_ip = rec.match.src.split("/")[0]
    dst_ip = rec.match.dst.split("/")[0]
    src_host = ip_to_host[src_ip]
    dst_host = ip_to_host[dst_ip]
    src_pid = Path(f"/var/run/team16/{src_host}.pid").read_text().strip()
    dst_pid = Path(f"/var/run/team16/{dst_host}.pid").read_text().strip()
    print(f"{rec.id}\t{src_ip}\t{dst_ip}\t{rec.match.dport}\t{src_pid}\t{dst_pid}")
conn.close()
PY

while IFS=$'\t' read -r iid src_ip dst_ip dport src_pid dst_pid; do
    [ -n "${iid}" ] || continue
    mnexec -da "${dst_pid}" python3.9 -u -c "
import json, socket, time
from pathlib import Path
s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
s.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 8 * 1024 * 1024)
s.bind(('${dst_ip}', ${dport}))
cnt = 0
nbytes = 0
while True:
    data, addr = s.recvfrom(4096)
    if data == b'team16':
        s.sendto(data, addr)
    elif data == b'RESET':
        cnt = 0
        nbytes = 0
    elif data == b'DUMP':
        Path('${TMP_DIR}/rx_${dport}.json').write_text(json.dumps({'count': cnt, 'payload_bytes': nbytes}))
        break
    else:
        cnt += 1
        nbytes += len(data)
" >"${LOG_DIR}/rx-${TAG}-${dport}.log" 2>&1 &
    RX_PIDS+=("$!")
done < "${TMP_DIR}/active_flows.tsv"
sleep 0.5

# Reset receiver counters
while IFS=$'\t' read -r iid src_ip dst_ip dport src_pid dst_pid; do
    [ -n "${iid}" ] || continue
    mnexec -da "${src_pid}" python3.9 -c "
import socket
s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
s.sendto(b'RESET', ('${dst_ip}', ${dport}))
s.close()
"
done < "${TMP_DIR}/active_flows.tsv"
sleep 0.2

# Sample Ryu CPU % every 1 s during the DURATION load window
python3.9 - "${RYU_PID}" "${DURATION}" "${TMP_DIR}/ryu_cpu.json" <<'PY' &
import json, os, sys, time
from pathlib import Path

pid = int(sys.argv[1])
dur = float(sys.argv[2])
out_path = Path(sys.argv[3])
clk = os.sysconf(os.sysconf_names["SC_CLK_TCK"])

def read_ticks():
    parts = Path(f"/proc/{pid}/stat").read_text().split()
    return int(parts[13]) + int(parts[14])

samples = []
prev_ticks = read_ticks()
prev_t = time.monotonic()
end_t = prev_t + dur
while time.monotonic() < end_t:
    time.sleep(1.0)
    try:
        cur_ticks = read_ticks()
    except FileNotFoundError:
        break
    cur_t = time.monotonic()
    dt = max(1e-6, cur_t - prev_t)
    cpu_pct = 100.0 * ((cur_ticks - prev_ticks) / float(clk)) / dt
    samples.append(cpu_pct)
    prev_ticks = cur_ticks
    prev_t = cur_t

out_path.write_text(json.dumps(samples))
PY
CPU_MON_PID=$!

# Start 2 Mbit/s udp_load per active flow concurrently
while IFS=$'\t' read -r iid src_ip dst_ip dport src_pid dst_pid; do
    [ -n "${iid}" ] || continue
    mnexec -da "${src_pid}" python3.9 /app/scripts/udp_load.py "${dst_ip}" "${dport}" 2.0 "${DURATION}" \
        >"${TMP_DIR}/tx_${dport}.log" 2>&1 &
    LOAD_PIDS+=("$!")
done < "${TMP_DIR}/active_flows.tsv"

for pid in "${LOAD_PIDS[@]}"; do
    wait "${pid}" || true
done
LOAD_PIDS=()
wait "${CPU_MON_PID}" || true
sleep 0.5

# Dump counters from receivers
while IFS=$'\t' read -r iid src_ip dst_ip dport src_pid dst_pid; do
    [ -n "${iid}" ] || continue
    mnexec -da "${src_pid}" python3.9 -c "
import socket
s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
s.sendto(b'DUMP', ('${dst_ip}', ${dport}))
s.close()
"
done < "${TMP_DIR}/active_flows.tsv"
sleep 0.3
for pid in "${RX_PIDS[@]}"; do
    wait "${pid}" 2>/dev/null || true
done
RX_PIDS=()

# Link-down fault test on N >= 4
FAULT_INFO_JSON="${TMP_DIR}/fault_result.json"
if [ "${N}" -ge 4 ]; then
    python3.9 - "${TMP_DIR}" > "${TMP_DIR}/fault_target.json" <<'PY'
import json, sys
from collections import defaultdict
from pathlib import Path
from src.common import db
from topology.topology_spec import LINKS

tmp_dir = Path(sys.argv[1])
conn = db.connect()
reserved = {lk.name: 0.0 for lk in LINKS}
affected = []
paths_by_id = {}
for rec in db.active_intents(conn):
    plan = db.current_path(conn, rec.id)
    if plan is None:
        continue
    bw = db.effective_min_bandwidth_mbps(conn, rec)
    for lk in plan.links:
        if lk in reserved:
            reserved[lk] += bw
    paths_by_id[rec.id] = list(plan.links)

fault_link = max(sorted(reserved.keys()), key=lambda lk: (reserved[lk],))
for iid, lks in paths_by_id.items():
    if fault_link in lks:
        affected.append(iid)
conn.close()
print(json.dumps({"fault_link": fault_link, "affected": affected}))
PY

    FAULT_LINK=$(python3.9 -c "import json; print(json.load(open('${TMP_DIR}/fault_target.json'))['fault_link'])")
    FAULT_SA="${FAULT_LINK%-*}"
    FAULT_SB="${FAULT_LINK#*-}"
    printf "link_down %s %s\n" "${FAULT_SA}" "${FAULT_SB}" > "${TMP_DIR}/mn_cmd"

    for _ in $(seq 1 100); do
        [ -f "${TMP_DIR}/mn_cmd.done" ] && break
        sleep 0.05
    done
    T_DOWN=$(cat "${TMP_DIR}/mn_cmd.done")

    # Poll up to 15 s for Ryu/ControlLoop to install new paths for affected flows
    python3.9 - "${TMP_DIR}" "${T_DOWN}" "${FAULT_INFO_JSON}" <<'PY'
import json, sys, time
from pathlib import Path
from src.common import db

tmp_dir = Path(sys.argv[1])
t_down = float(sys.argv[2])
out_path = Path(sys.argv[3])

target = json.loads((tmp_dir / "fault_target.json").read_text())
fault_link = target["fault_link"]
affected = target["affected"]
recovered_times = {}

deadline = time.time() + 15.0
while time.time() < deadline and len(recovered_times) < len(affected):
    conn = db.connect()
    try:
        for iid in affected:
            if iid in recovered_times:
                continue
            plan = db.current_path(conn, iid)
            if plan is not None and fault_link not in plan.links and plan.computed_at >= t_down:
                # Look up PATH_INSTALLED event timestamp if present, else computed_at
                row = conn.execute(
                    "SELECT at FROM events WHERE intent_id = ? AND type = 'path_installed' AND at >= ? ORDER BY at DESC LIMIT 1",
                    (iid, t_down),
                ).fetchone()
                rec_at = float(row["at"]) if row else float(plan.computed_at)
                recovered_times[iid] = max(0.0, (rec_at - t_down) * 1000.0)
    finally:
        conn.close()
    if len(recovered_times) < len(affected):
        time.sleep(0.2)

out_path.write_text(json.dumps({
    "fault_link": fault_link,
    "affected_count": len(affected),
    "recovered_count": len(recovered_times),
    "recovery_times_ms": [recovered_times[i] for i in sorted(recovered_times)],
}))
PY
else
    echo '{"fault_link":"n/a","affected_count":"n/a","recovered_count":"n/a","recovery_times_ms":[]}' > "${FAULT_INFO_JSON}"
fi

# Aggregate and write raw_live CSV
python3.9 - "${N}" "${H}" "${TAG}" "${DURATION}" "${TMP_DIR}" <<'PY'
import csv
import json
import math
import os
import re
import statistics
import sys
from pathlib import Path
from src.common import db
from experiments.e17_scaling import phase_a, topologies

n = int(sys.argv[1])
h = int(sys.argv[2])
tag = sys.argv[3]
dur = float(sys.argv[4])
tmp_dir = Path(sys.argv[5])

conn = db.connect()
offered = h // 2
active_recs = db.active_intents(conn)
rejected_cnt = int(conn.execute("SELECT COUNT(*) FROM intents WHERE state='rejected'").fetchone()[0])
preempted_cnt = int(conn.execute("SELECT COUNT(*) FROM intents WHERE state='preempted'").fetchone()[0])
admitted_cnt = len(active_recs)
admitted_mbps = sum(db.effective_min_bandwidth_mbps(conn, r) for r in active_recs)

# Pre-fault link reserved check (using earliest/non-superseded or current for N=3; wait: fault may have changed current_path for N>=4,
# so read initial paths (first path row per admitted/active intent) for pre-fault max link reserved)
reserved = {topologies.canonical_link_name(u, v): 0.0 for u, v in topologies.links(n)}
for rec in active_recs:
    row = conn.execute(
        "SELECT links_json FROM paths WHERE intent_id = ? ORDER BY id ASC LIMIT 1",
        (rec.id,),
    ).fetchone()
    if row:
        lks = json.loads(row["links_json"])
        bw = db.effective_min_bandwidth_mbps(conn, rec)
        for lk in lks:
            if lk in reserved:
                reserved[lk] += bw
conn.close()

max_link_reserved_mbps = max(reserved.values()) if reserved else 0.0

flow_wire_list = []
flow_loss_list = []
for line in (tmp_dir / "active_flows.tsv").read_text().splitlines():
    if not line.strip():
        continue
    iid, _, _, dport_s, _, _ = line.split("\t")
    dport = int(dport_s)
    tx_text = (tmp_dir / f"tx_{dport}.log").read_text()
    m = re.search(r"sent\s+(\d+)\s+datagrams", tx_text)
    tx_cnt = int(m.group(1)) if m else 0
    rx_data = json.loads((tmp_dir / f"rx_{dport}.json").read_text())
    rx_cnt = int(rx_data["count"])
    wire_mbps = (rx_cnt * 1246 * 8) / dur / 1e6
    loss_pct = (100.0 * max(0, tx_cnt - rx_cnt) / tx_cnt) if tx_cnt > 0 else 100.0
    flow_wire_list.append(wire_mbps)
    flow_loss_list.append(loss_pct)

ovs_rules = json.loads((tmp_dir / "ovs_rules.json").read_text())
ryu_cpu = json.loads((tmp_dir / "ryu_cpu.json").read_text())
api_lats = json.loads((tmp_dir / "api_latencies.json").read_text())
fault_info = json.loads((tmp_dir / "fault_result.json").read_text())

if n < 4:
    f_aff = "n/a"
    f_rec = "n/a"
    f_pct = "n/a"
    f_t_mean = "n/a"
    f_t_max = "n/a"
else:
    f_aff = fault_info["affected_count"]
    f_rec = fault_info["recovered_count"]
    f_pct = f"{(100.0 * f_rec / f_aff) if f_aff > 0 else 100.0:.6f}"
    rtimes = fault_info["recovery_times_ms"]
    f_t_mean = f"{statistics.mean(rtimes):.6f}" if rtimes else "n/a"
    f_t_max = f"{max(rtimes):.6f}" if rtimes else "n/a"

rows = [
    ("offered_intents", offered, "count"),
    ("admitted_intents", admitted_cnt, "count"),
    ("rejected_intents", rejected_cnt, "count"),
    ("preempted_intents", preempted_cnt, "count"),
    ("admitted_mbps", f"{admitted_mbps:.6f}", "Mbps"),
    ("max_link_reserved_mbps", f"{max_link_reserved_mbps:.6f}", "Mbps"),
    ("mean_flow_wire_mbps", f"{statistics.mean(flow_wire_list):.6f}", "Mbps"),
    ("min_flow_wire_mbps", f"{min(flow_wire_list):.6f}", "Mbps"),
    ("total_delivered_wire_mbps", f"{sum(flow_wire_list):.6f}", "Mbps"),
    ("mean_flow_loss_pct", f"{statistics.mean(flow_loss_list):.6f}", "pct"),
    ("ovs_rules_per_switch_mean", f"{statistics.mean(ovs_rules['total_counts']):.6f}", "entries/switch"),
    ("ovs_rules_per_switch_max", max(ovs_rules["total_counts"]), "entries/switch"),
    ("ovs_intent_rules_per_switch_mean", f"{statistics.mean(ovs_rules['intent_counts']):.6f}", "entries/switch"),
    ("ovs_intent_rules_per_switch_max", max(ovs_rules["intent_counts"]), "entries/switch"),
    ("ryu_cpu_pct_mean", f"{statistics.mean(ryu_cpu) if ryu_cpu else 0.0:.6f}", "pct"),
    ("ryu_cpu_pct_max", f"{max(ryu_cpu) if ryu_cpu else 0.0:.6f}", "pct"),
    ("mean_api_admission_ms", f"{statistics.mean(api_lats):.6f}", "ms"),
    ("p95_api_admission_ms", f"{phase_a.percentile_linear(api_lats, 95.0):.6f}", "ms"),
    ("fault_affected_intents", f_aff, "count"),
    ("fault_recovered_intents", f_rec, "count"),
    ("fault_recovery_pct", f_pct, "pct"),
    ("fault_recovery_time_ms_mean", f_t_mean, "ms"),
    ("fault_recovery_time_ms_max", f_t_max, "ms"),
]

out_dir = Path("/app/experiments/results/e17_scaling") / os.environ.get("E17_OUT_SUBDIR", "raw_live")
out_dir.mkdir(parents=True, exist_ok=True)
out_path = out_dir / f"e17b_N{n}_H{h}_{tag}.csv"
with out_path.open("w", newline="", encoding="utf-8") as fh:
    w = csv.writer(fh, lineterminator="\n")
    w.writerow(["metric", "value", "unit"])
    for r in rows:
        w.writerow(r)

print(f"E17-LIVE N={n} H={h} tag={tag}: admitted={admitted_cnt}/{offered} mean_wire={statistics.mean(flow_wire_list):.3f} Mbps ryu_cpu={statistics.mean(ryu_cpu) if ryu_cpu else 0.0:.2f}% fault_pct={f_pct} -> {out_path}")
PY
