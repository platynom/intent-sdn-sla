"""E17 workload generator: H/2 UDP intents (2 Mbit/s, 50 ms) with seed-permuted arrivals."""

from __future__ import annotations

import random
from typing import Any, Dict, List

from src.intent_manager.validator import validate

from experiments.e17_scaling import topologies


def build_workload(n: int, h: int, seed: int) -> List[Dict[str, Any]]:
    """Build and validate H/2 intents for (N, H) in randomized arrival order (seed)."""
    host_list = topologies.hosts(n, h)
    half = h // 2
    docs: List[Dict[str, Any]] = []
    for i in range(1, half + 1):
        _, src_ip, _ = host_list[i - 1]
        _, dst_ip, _ = host_list[half + i - 1]
        priority = 1 if (i % 4 == 0) else 3
        doc: Dict[str, Any] = {
            "intent": {
                "id": f"INT-{i:03d}",
                "tenant": f"e17-flow-{i:03d}",
                "priority": priority,
                "match": {
                    "src": f"{src_ip}/32",
                    "dst": f"{dst_ip}/32",
                    "proto": "udp",
                    "dport": 6000 + i,
                },
                "guarantee": {
                    "min_bandwidth_mbps": 2,
                    "max_latency_ms": 50,
                },
                "consistency": "relaxed",
                "on_violation": "reroute",
            }
        }
        res = validate(doc)
        if not res.ok:
            raise ValueError(
                f"Validation failed for INT-{i:03d} (N={n}, H={h}): {res.report()}"
            )
        docs.append(doc)

    rng = random.Random(seed)
    rng.shuffle(docs)
    return docs
