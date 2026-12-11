"""Completitud KlinNode: símbolos faltantes, DesignRules persistidas, Gerber/Excellon."""
from __future__ import annotations
import json
import pytest
from klincad.core import (Component, ControlRole, DesignRules, ElectricalType,
    Point2D, get_symbol, default_value_for, symbol_category,
    validate_component_footprint_compatibility)
from klincad.core.model import Project, Schematic
from klincad.drc import run_drc
from klincad.export.fabrication import (generate_all_gerbers, generate_excellon,
    export_gerber_bundle)
from klincad.export.board_hw import generate_klinbench_manifest
from klincad.io.project_io import dict_to_project, project_to_dict
from examples.klinnode import build_klinnode_project


def test_new_symbols_typed_and_compatible():
    for name in ("FUSE", "SW_RESET", "SW_USER", "SWD", "J_RS485", "J_ANALOG",
                 "X485", "CAN_XCVR", "USB_UART", "HBRIDGE"):
        sym = get_symbol(name)
        assert sym.pins and sym.default_footprint_name
        comp = Component(ref="X1", symbol_name=name,
                         footprint_name=sym.default_footprint_name, pins=sym.pins)
        ok, _ = validate_component_footprint_compatibility(comp)
        assert ok, name
        assert default_value_for(name)
    # roles criticos
    assert {p.role for p in get_symbol("SWD").pins} >= {ControlRole.BUS, ControlRole.PWR}
    assert {p.role for p in get_symbol("J_ANALOG").pins} >= {ControlRole.ADC}
    assert any(p.role is ControlRole.PWM for p in get_symbol("HBRIDGE").pins)
    assert symbol_category("X485") == "Comunicaciones"
    assert symbol_category("FUSE") == "Protección"


def test_design_rules_roundtrip_and_legacy():
    proj = build_klinnode_project()
    proj.design_rules = DesignRules(min_clearance_mm=0.35, copper_layers=2,
                                    default_via_diameter_mm=0.9, default_via_drill_mm=0.5)
    d = project_to_dict(proj)
    assert d["design_rules"]["min_clearance_mm"] == 0.35
    back = dict_to_project(d)
    assert back.design_rules.min_clearance_mm == 0.35
    assert back.design_rules.default_via_drill_mm == 0.5
    # Proyecto viejo sin clave -> defaults, sin romper
    legacy = dict(d); legacy.pop("design_rules")
    assert dict_to_project(legacy).design_rules.min_clearance_mm == 0.2
    with pytest.raises(ValueError):
        DesignRules(default_via_drill_mm=0.9, default_via_diameter_mm=0.8)


def test_drc_uses_persisted_rules():
    from klincad.core.model import PcbBoard, Track, BoardLayer
    proj = Project(name="R", schematic=Schematic(),
                   board=PcbBoard(width_mm=50, height_mm=50,
                                  tracks=[Track(Point2D(0, 0), Point2D(10, 0), 0.15,
                                                  BoardLayer.F_CU)]),
                   design_rules=DesignRules(min_track_width_mm=0.3))
    assert "TRACK_WIDTH_TOO_SMALL" in [f.code for f in run_drc(proj).findings]
    # config explicita sigue mandando
    from klincad.drc import DrcConfig
    codes = [f.code for f in run_drc(proj, DrcConfig(min_track_width_mm=0.1)).findings]
    assert "TRACK_WIDTH_TOO_SMALL" not in codes


def test_gerber_excellon_deterministic(tmp_path):
    proj = build_klinnode_project()
    g1, g2 = generate_all_gerbers(proj), generate_all_gerbers(proj)
    assert g1 == g2 and set(g1) == {"F_CU", "B_CU"}
    for text in g1.values():
        assert text.startswith("G04") and "%FSLAX43Y43*%" in text and text.rstrip().endswith("M02*")
        assert "D01*" in text and "D03*" in text
    e1 = generate_excellon(proj)
    assert e1 == generate_excellon(proj)
    assert e1.startswith("M48") and "METRIC" in e1 and e1.rstrip().endswith("M30")
    paths = export_gerber_bundle(proj, str(tmp_path / "fab"))
    assert [p.split("/")[-1:] for p in paths] == [["board-F_CU.gtl"], ["board-B_CU.gbl"], ["board.drl"]]
    assert all(__import__("pathlib").Path(p).is_file() for p in paths)
    manifest = json.loads(generate_klinbench_manifest(proj))
    assert manifest["design_rules"]["copper_layers"] == 2
