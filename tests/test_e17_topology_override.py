"""Verify opt-in TEAM16_TOPOLOGY_FILE override on topology.topology_spec."""

from __future__ import annotations

import importlib
import json
import os
from pathlib import Path

import pytest

nx = pytest.importorskip("networkx")

import topology.topology_spec as topology_spec  # noqa: E402 - after importorskip


def test_topology_override_unset_uses_default_seven_switch_graph() -> None:
    """When TEAM16_TOPOLOGY_FILE is unset, build_graph() returns exact 7 switches and 8 links."""
    prior = os.environ.pop("TEAM16_TOPOLOGY_FILE", None)
    try:
        importlib.reload(topology_spec)
        g = topology_spec.build_graph()
        assert len(topology_spec.SWITCHES) == 7
        assert len(topology_spec.LINKS) == 8
        assert len(topology_spec.HOSTS) == 8
        assert g.number_of_nodes() == 7
        assert g.number_of_edges() == 8
        assert set(g.nodes()) == {"s1", "s2", "s3", "s4", "s5", "s6", "s7"}
    finally:
        if prior is not None:
            os.environ["TEAM16_TOPOLOGY_FILE"] = prior
        else:
            os.environ.pop("TEAM16_TOPOLOGY_FILE", None)
        importlib.reload(topology_spec)


def test_topology_override_set_loads_custom_json_and_restores(tmp_path: Path) -> None:
    """When TEAM16_TOPOLOGY_FILE is set, build_graph() reflects the JSON; restoring restores default."""
    topo_json = tmp_path / "small_topo.json"
    topo_json.write_text(
        json.dumps(
            {
                "switches": ["s1", "s2"],
                "links": [{"a": "s1", "b": "s2", "bw_mbps": 20.0, "delay_ms": 2.0}],
                "hosts": [
                    {"name": "h1", "ip": "10.0.0.1", "switch": "s1", "role": "src"},
                    {"name": "h2", "ip": "10.0.0.2", "switch": "s2", "role": "dst"},
                ],
            }
        ),
        encoding="utf-8",
    )
    prior = os.environ.get("TEAM16_TOPOLOGY_FILE")
    try:
        os.environ["TEAM16_TOPOLOGY_FILE"] = str(topo_json)
        importlib.reload(topology_spec)
        g = topology_spec.build_graph()
        assert topology_spec.SWITCHES == ("s1", "s2")
        assert len(topology_spec.LINKS) == 1
        assert len(topology_spec.HOSTS) == 2
        assert g.number_of_nodes() == 2
        assert g.number_of_edges() == 1
        assert g["s1"]["s2"]["bw_mbps"] == 20.0
        assert g["s1"]["s2"]["delay_ms"] == 2.0
    finally:
        if prior is not None:
            os.environ["TEAM16_TOPOLOGY_FILE"] = prior
        else:
            os.environ.pop("TEAM16_TOPOLOGY_FILE", None)
        importlib.reload(topology_spec)
        assert topology_spec.build_graph().number_of_nodes() == 7
        assert topology_spec.build_graph().number_of_edges() == 8
