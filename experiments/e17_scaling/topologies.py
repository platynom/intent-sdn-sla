"""E17 topology family: shrinking switches (N in {1,2,3,4,5,7}) vs growing hosts (H in {8,16,32,64})."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Dict, List, Tuple

import networkx as nx

from topology.topology_spec import Host

SWITCH_COUNTS: Tuple[int, ...] = (1, 2, 3, 4, 5, 7)
HOST_COUNTS: Tuple[int, ...] = (8, 16, 32, 64)

LINK_BW_MBPS: float = 20.0
LINK_DELAY_MS: float = 2.0

_TOPOLOGY_EDGES: Dict[int, Tuple[Tuple[str, str], ...]] = {
    1: (),
    2: (("s1", "s2"),),
    3: (("s1", "s2"), ("s2", "s3")),
    4: (("s1", "s2"), ("s2", "s4"), ("s1", "s3"), ("s3", "s4")),
    5: (
        ("s1", "s2"), ("s2", "s5"),
        ("s1", "s3"), ("s3", "s5"),
        ("s1", "s4"), ("s4", "s5"),
    ),
    7: (
        ("s1", "s2"), ("s2", "s3"), ("s3", "s7"),
        ("s1", "s4"), ("s4", "s5"), ("s5", "s7"),
        ("s1", "s6"), ("s6", "s7"),
    ),
}


def switches(n: int) -> Tuple[str, ...]:
    """Return ordered switch names s1..sN for a valid N."""
    if n not in _TOPOLOGY_EDGES:
        raise ValueError(f"Unsupported switch count N={n}; expected one of {SWITCH_COUNTS}")
    return tuple(f"s{i}" for i in range(1, n + 1))


def links(n: int) -> Tuple[Tuple[str, str], ...]:
    """Return inter-switch edges (u, v) for switch count N."""
    if n not in _TOPOLOGY_EDGES:
        raise ValueError(f"Unsupported switch count N={n}; expected one of {SWITCH_COUNTS}")
    return _TOPOLOGY_EDGES[n]


def canonical_link_name(a: str, b: str) -> str:
    """Return lower-numbered-switch-first canonical edge name."""
    lo, hi = sorted((a, b), key=lambda s: int(s[1:]))
    return f"{lo}-{hi}"


def build_graph(n: int) -> nx.Graph:
    """Build NetworkX graph for topology N with uniform 20 Mbit/s, 2 ms links."""
    g = nx.Graph()
    g.add_nodes_from(switches(n))
    for u, v in links(n):
        g.add_edge(
            u,
            v,
            name=canonical_link_name(u, v),
            bw_mbps=LINK_BW_MBPS,
            delay_ms=LINK_DELAY_MS,
            inferred=False,
        )
    return g


def hosts(n: int, h: int) -> List[Tuple[str, str, str]]:
    """Return list of (name, ip, switch) for H hosts on N switches.

    h1..h(H/2) attach to s1; h(H/2+1)..hH attach to sN (also s1 when N=1).
    Uses unique IPs 10.0.0.1..10.0.0.H so Mininet /24 hosts are L2-reachable.
    """
    if n not in _TOPOLOGY_EDGES:
        raise ValueError(f"Unsupported switch count N={n}; expected one of {SWITCH_COUNTS}")
    if h not in HOST_COUNTS or h % 2 != 0:
        raise ValueError(f"Unsupported host count H={h}; expected one of {HOST_COUNTS}")
    half = h // 2
    egress = f"s{n}"
    out: List[Tuple[str, str, str]] = []
    for idx in range(1, h + 1):
        sw = "s1" if idx <= half else egress
        out.append((f"h{idx}", f"10.0.0.{idx}", sw))
    return out


def host_objects(n: int, h: int) -> Tuple[Host, ...]:
    """Return tuple of topology_spec.Host instances for (N, H)."""
    half = h // 2
    result: List[Host] = []
    for idx, (name, ip, sw) in enumerate(hosts(n, h), start=1):
        role = "e17-source" if idx <= half else "e17-sink"
        result.append(Host(name=name, ip=ip, switch=sw, role=role))
    return tuple(result)


def to_json(n: int, h: int, path: str | Path) -> Path:
    """Write JSON topology file for TEAM16_TOPOLOGY_FILE override in Phase B."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "switches": list(switches(n)),
        "links": [
            {
                "a": u,
                "b": v,
                "bw_mbps": LINK_BW_MBPS,
                "delay_ms": LINK_DELAY_MS,
            }
            for u, v in links(n)
        ],
        "hosts": [
            {
                "name": h_obj.name,
                "ip": h_obj.ip,
                "switch": h_obj.switch,
                "role": h_obj.role,
            }
            for h_obj in host_objects(n, h)
        ],
    }
    target.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    return target
