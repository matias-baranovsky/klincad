"""MT-13: validacion integral KlinNode (esquematico -> netlist -> PCB -> DRC
-> exportaciones), roundtrip IO, cota de tiempo y aislamiento del nucleo.

La parte UI usa ``QT_QPA_PLATFORM=offscreen`` + ``pytest.importorskip``.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from examples.klinnode import build_klinnode_project  # noqa: E402
from klincad.core.netlist import extract_netlist  # noqa: E402
from klincad.drc.engine import run_drc  # noqa: E402
from klincad.export.board_hw import (  # noqa: E402
    export_klinbench_bundle, generate_board_hw_h, generate_klinbench_manifest,
)
from klincad.export.bom import export_bom_csv, export_bom_json  # noqa: E402
from klincad.export.fabrication import (  # noqa: E402
    export_drill_report, export_fabrication_summary,
)
from klincad.io.project_io import load_project, save_project  # noqa: E402

EXPECTED_NETS = {
    "ADC_CH0", "CAN_H", "CAN_L", "ENC_A", "ENC_B", "GND", "I2C_SCL",
    "I2C_SDA", "MOTOR_PWM", "TP_VCC_3V3", "VCC_3V3", "VIN_5V",
}
TIME_BUDGET_S = 5.0


def test_case_structure_and_determinism() -> None:
    p1, p2 = build_klinnode_project(), build_klinnode_project()
    refs = sorted(c.ref for c in p1.schematic.components)
    assert refs == ["C1", "DRV1", "J1", "R1", "REG1", "TP1", "U1", "U2"]
    assert p1.board is not None and p1.board.width_mm == 80.0
    assert {t.layer.value for t in p1.board.tracks} == {"F_CU", "B_CU"}
    assert {f.layer.value for f in p1.board.footprints} == {"F_CU", "B_CU"}
    assert len(p1.board.vias) == 3
    assert p1.board.copper_zones[0].net_name == "GND"
    assert save_project(p1, Path("/tmp/_mt13_det_a.json")) is not None
    assert save_project(p2, Path("/tmp/_mt13_det_b.json")) is not None
    assert Path("/tmp/_mt13_det_a.json").read_bytes() == Path("/tmp/_mt13_det_b.json").read_bytes()
    Path("/tmp/_mt13_det_a.json").unlink(missing_ok=True)


def test_full_flow_netlist_drc_exports(tmp_path: Path) -> None:
    project = build_klinnode_project()
    netlist = extract_netlist(project.schematic)
    assert {n.name for n in netlist.nets} == EXPECTED_NETS
    by_name = {n.name: n for n in netlist.nets}
    assert by_name["ADC_CH0"].resolved_role.value == "ADC"
    assert by_name["MOTOR_PWM"].resolved_role.value == "PWM"
    assert by_name["TP_VCC_3V3"].resolved_role.value == "TEST"
    assert ("U1", "3") in {(p.component_ref, p.pin_id) for p in by_name["ADC_CH0"].pins}
    assert ("U2", "3") in {(p.component_ref, p.pin_id) for p in by_name["ADC_CH0"].pins}
    assert [i for i in netlist.issues if i.issue_type.value != "FLOATING_PIN"] == []

    report = run_drc(project)
    assert report.errors == [] and not report.has_errors
    assert {f.code for f in report.warnings} == {"FLOATING_PIN"}

    header = generate_board_hw_h(project, netlist)
    manifest = generate_klinbench_manifest(project, netlist)
    assert "#ifndef KLINCAD_BOARD_H" in header and "KLINCAD_COMP_IDX_U1" in header
    assert "U1" in manifest and '"TP_VCC_3V3"' in manifest
    data = json.loads(manifest)
    assert data["connections"]["net_count"] == len(EXPECTED_NETS)
    assert {tp["component_ref"] for tp in data["test_points"]} == {"TP1"}

    assert "U1" in export_bom_csv(project) and "KLN-MCU-32" in export_bom_csv(project)
    bom = json.loads(export_bom_json(project))
    assert bom["total_components"] == 8

    fab = json.loads(export_fabrication_summary(project))
    assert fab["board_defined"] is True
    for layer in ("F_CU", "B_CU", "EDGE_CUTS", "THRU_HOLE"):
        assert layer in fab["layers"]
    drills = json.loads(export_drill_report(project))
    assert drills["total_holes"] >= 3  # vias + header THT
    assert drills["drill_summary_table"]  # ordenada por diametro

    fragments = export_klinbench_bundle(project, str(tmp_path / "bundle"), netlist)
    assert all(Path(f).is_file() for f in fragments) and fragments[0].endswith("board_hw.h")

    Path("/tmp/_mt13_det_b.json").unlink(missing_ok=True)



def test_save_load_roundtrip(tmp_path: Path) -> None:
    project = build_klinnode_project()
    path = tmp_path / "klinnode.json"
    save_project(project, path)
    loaded = load_project(path)
    assert loaded.name == project.name
    assert sorted(c.ref for c in loaded.schematic.components) == sorted(
        c.ref for c in project.schematic.components)
    assert loaded.board is not None and project.board is not None
    assert loaded.board.width_mm == project.board.width_mm == 80.0
    assert len(loaded.board.tracks) == len(project.board.tracks) == 6
    assert len(loaded.board.vias) == len(project.board.vias) == 3
    assert loaded.board.copper_zones[0].net_name == "GND"
    assert {n.name for n in extract_netlist(loaded.schematic).nets} == EXPECTED_NETS
    path2 = tmp_path / "klinnode2.json"
    save_project(loaded, path2)
    assert path.read_bytes() == path2.read_bytes()


def test_performance_budget() -> None:
    start = time.perf_counter()
    project = build_klinnode_project()
    netlist = extract_netlist(project.schematic)
    run_drc(project)
    generate_board_hw_h(project, netlist)
    generate_klinbench_manifest(project, netlist)
    export_bom_csv(project); export_bom_json(project)
    export_fabrication_summary(project); export_drill_report(project)
    elapsed = time.perf_counter() - start
    assert elapsed < TIME_BUDGET_S, f"flujo completo tardo {elapsed:.2f}s (presupuesto {TIME_BUDGET_S}s)"


def test_core_isolation_no_pyside6() -> None:
    code = (
        "import sys;"
        "import klincad.core.model, klincad.core.netlist, klincad.core.library;"
        "import klincad.io.project_io, klincad.drc.engine, klincad.export.board_hw;"
        "import klincad.export.bom, klincad.export.fabrication, klincad.ai.assistant;"
        "from klincad.cli import main; main(['info']);"
        "bad=[m for m in sys.modules if m=='PySide6' or m.startswith('PySide6.')];"
        "assert not bad, bad"
    )
    proc = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=60)
    assert proc.returncode == 0, proc.stderr


def test_ui_flow_with_klinnode_case() -> None:
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication

    from klincad.ui.main_window import MainWindow

    app = QApplication.instance() or QApplication(sys.argv)
    window = MainWindow(build_klinnode_project())
    window.show()
    app.processEvents()
    try:
        assert window.project.name == "KlinNode-Control-Node"
        assert window.properties_panel.project_name_edit.text() == "KlinNode-Control-Node"
        report = window.run_drc_now()
        assert not report.has_errors
        assert window.drc_panel.table.rowCount() == len(report.findings) > 0
        assert window.drc_panel.summary_label.text().startswith("DRC:")
        window.properties_panel.select_component("U1")
        app.processEvents()
        assert window.properties_panel.selected_component().ref == "U1"
    finally:
        window.close()
        app.processEvents()

