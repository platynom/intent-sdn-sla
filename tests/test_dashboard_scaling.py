"""E17 data provenance, availability, and dashboard integration contracts."""
from __future__ import annotations

import csv
import random
import shutil

import pytest
from fastapi import HTTPException

from experiments.e17_scaling import topologies
from src.dashboard import app as dashboard
from src.dashboard import scaling


def test_scaling_measured_values_and_limits():
    result = scaling.scaling_data()
    assert result["switch_counts"] == [1, 2, 3, 4, 5, 7]
    assert result["host_counts"] == [8, 16, 32, 64]
    phase = result["phase_a"]
    assert phase["4"]["32"]["admitted_intents"]["mean"] == 16.0
    assert phase["2"]["64"]["admitted_intents"]["mean"] == 10.0
    assert phase["2"]["64"]["rejection_rate_pct"]["mean"] == 68.75
    assert result["fault"]["7"]["64"]["fault_recovery_loop_pct"]["mean"] == 0.0
    assert result["fault"]["7"]["8"]["fault_recovery_loop_pct"]["mean"] == 100.0
    assert [result["limits"][str(n)]["max_admitted"] for n in (2, 4, 5)] == [10, 20, 30]
    assert result["limits"]["4"]["survives_link_fault"] is True
    assert result["limits"]["3"]["survives_link_fault"] is False
    assert result["limits"]["2"]["saturation_H"] == 32
    assert result["limits"]["4"]["saturation_H"] == 64


@pytest.mark.parametrize("phase", scaling.CSV_FILES)
def test_scaling_values_come_from_each_csv(phase):
    """A different experiment's metrics must never appear as E17 measurements."""
    with (scaling.DATA_DIR / scaling.CSV_FILES[phase]).open(encoding="utf-8-sig", newline="") as stream:
        source = list(csv.DictReader(stream))
    result = scaling.scaling_data()[phase]
    for row in random.Random(20261129).sample(source, 20):
        actual = result[row["N"]][row["H"]][row["metric"]]
        for field in ("mean", "ci95_low", "ci95_high"):
            expected = None if row[field] == "n/a" else float(row[field])
            assert actual[field] == expected
        if "unit" in row:
            assert actual["unit"] == row["unit"]


def test_scaling_topologies_and_local_switch_values():
    result = scaling.scaling_data()
    for n in topologies.SWITCH_COUNTS:
        actual = result["topologies"][str(n)]
        assert actual["switches"] == list(topologies.switches(n))
        assert {frozenset((edge["a"], edge["b"])) for edge in actual["links"]} == {
            frozenset(edge) for edge in topologies.links(n)
        }
        assert all(edge["bw_mbps"] == 20 and edge["delay_ms"] == 2 for edge in actual["links"])
    assert [result["topologies"][str(n)]["paths"] for n in (1, 2, 3, 4, 5, 7)] == [0, 1, 1, 2, 3, 3]
    assert [result["topologies"][str(n)]["min_cut_mbps"] for n in (1, 2, 3, 4, 5, 7)] == [None, 20, 20, 40, 60, 60]
    assert result["phase_a"]["1"]["8"]["utilisation_pct"]["mean"] is None
    assert result["fault"]["1"]["8"]["fault_recovery_loop_pct"]["mean"] is None
    assert result["limits"]["1"]["saturation_H"] is None


def test_scaling_html_and_parent_tab():
    html = scaling.scaling_page()
    assert "Separate study (E17)" in html
    assert "/api/scaling" in html
    assert "scaling-height" in html
    assert "location.origin" in html
    assert "new URLSearchParams(location.search).get('embed')" in html
    parent = dashboard.dashboard()
    assert 'id="tab-scaling"' in parent
    assert 'data-src="/scaling?embed=1"' in parent
    assert "scaling:['scaling-view','tab-scaling','scaling-frame']" in parent


@pytest.mark.parametrize("filename", scaling.CSV_FILES.values())
def test_missing_scaling_csv_returns_503_even_after_cache_warmed(tmp_path, monkeypatch, filename):
    scaling.scaling_data()
    for name in scaling.CSV_FILES.values():
        if name != filename:
            shutil.copyfile(scaling.DATA_DIR / name, tmp_path / name)
    monkeypatch.setattr(scaling, "DATA_DIR", tmp_path)
    with pytest.raises(HTTPException) as failure:
        scaling.scaling_data()
    assert failure.value.status_code == 503
    assert filename in failure.value.detail


def test_scaling_cache_reloads_changed_csv(tmp_path, monkeypatch):
    for name in scaling.CSV_FILES.values():
        shutil.copyfile(scaling.DATA_DIR / name, tmp_path / name)
    monkeypatch.setattr(scaling, "DATA_DIR", tmp_path)
    initial = scaling.scaling_data()
    assert scaling.scaling_data() is initial
    path = tmp_path / scaling.CSV_FILES["phase_a"]
    text = path.read_text(encoding="utf-8-sig")
    assert "4,32,mean_admission_ms,ms,10," in text
    path.write_text(text.replace("4,32,mean_admission_ms,ms,10,", "4,32,mean_admission_ms,seconds,10,"), encoding="utf8")
    updated = scaling.scaling_data()
    assert updated is not initial
    assert updated["phase_a"]["4"]["32"]["mean_admission_ms"]["unit"] == "seconds"


def test_dashboard_has_v1_v2_version_switch():
    from src.dashboard import app as dashboard_app
    page = dashboard_app.dashboard()
    assert 'id="ver-v1"' in page and 'id="ver-v2"' in page
    for tab in ("tab-monitor", "try-link", "tab-review"):
        assert f'id="{tab}" data-ver="v1"' in page
    assert 'id="tab-scaling" data-ver="v2"' in page
