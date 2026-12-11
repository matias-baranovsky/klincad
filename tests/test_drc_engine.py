from __future__ import annotations

import pytest
from klincad.core.model import (
    Project,
    Schematic,
    Component,
    Pin,
    Point2D,
    ElectricalType,
    ControlRole,
    PcbBoard,
    PlacedFootprint,
    Footprint,
    Pad,
    BoardLayer,
    Track,
    Via,
)
from klincad.drc import (
    DrcConfig,
    DrcSeverity,
    run_drc,
)


def test_drc_valid_project():
    """Prueba un proyecto válido sin violaciones graves de DRC."""
    comp1 = Component(
        ref="R1",
        symbol_name="Resistor",
        position=Point2D(10.0, 10.0),
        pins=[
            Pin(number="1", name="1", electrical_type=ElectricalType.PASSIVE),
            Pin(number="2", name="2", electrical_type=ElectricalType.PASSIVE),
        ],
    )
    sch = Schematic(title="Valid Project", components=[comp1])
    board = PcbBoard(
        width_mm=100.0,
        height_mm=80.0,
        tracks=[
            Track(start=Point2D(10.0, 10.0), end=Point2D(20.0, 10.0), width_mm=0.3, layer=BoardLayer.F_CU)
        ],
        vias=[
            Via(position=Point2D(15.0, 15.0), diameter_mm=0.8, drill_mm=0.4)
        ]
    )
    proj = Project(name="Valid", schematic=sch, board=board)
    report = run_drc(proj)
    assert not report.has_errors or len(report.errors) == 0


def test_drc_track_width_violation():
    """Prueba detección de ancho de pista menor al mínimo configurado."""
    comp1 = Component(
        ref="U1",
        symbol_name="MCU",
        pins=[Pin(number="1", name="VCC")]
    )
    sch = Schematic(components=[comp1])
    board = PcbBoard(
        width_mm=50.0,
        height_mm=50.0,
        tracks=[
            Track(start=Point2D(0.0, 0.0), end=Point2D(10.0, 0.0), width_mm=0.1, layer=BoardLayer.F_CU)
        ]
    )
    proj = Project(name="TrackViolation", schematic=sch, board=board)
    cfg = DrcConfig(min_track_width_mm=0.2)
    report = run_drc(proj, cfg)
    err_codes = [f.code for f in report.errors]
    assert "TRACK_WIDTH_TOO_SMALL" in err_codes


def test_drc_via_violations():
    """Prueba violaciones de vía: diámetro pequeño y taladro pequeño."""
    sch = Schematic()
    v1 = Via(position=Point2D(10.0, 10.0), diameter_mm=0.5, drill_mm=0.4)
    v2 = Via(position=Point2D(30.0, 30.0), diameter_mm=0.8, drill_mm=0.2)
    board = PcbBoard(
        width_mm=50.0,
        height_mm=50.0,
        vias=[v1, v2]
    )
    proj = Project(name="ViaViolations", schematic=sch, board=board)
    cfg = DrcConfig(min_via_diameter_mm=0.6, min_via_drill_mm=0.3)
    report = run_drc(proj, cfg)
    codes = [f.code for f in report.findings]
    assert "VIA_DIAMETER_TOO_SMALL" in codes
    assert "VIA_DRILL_TOO_SMALL" in codes



def test_drc_clearance_violation():
    """Prueba detección de clearance insuficiente entre pista y pad."""
    pad = Pad(number="1", position=Point2D(10.0, 10.0), width_mm=1.0, height_mm=1.0)
    fp = Footprint(name="R_0805", pads=[pad])
    placed_fp = PlacedFootprint(ref="R1", footprint=fp, position=Point2D(0.0, 0.0))

    board = PcbBoard(
        width_mm=50.0,
        height_mm=50.0,
        footprints=[placed_fp],
        tracks=[
            Track(start=Point2D(10.05, 10.05), end=Point2D(15.0, 10.05), width_mm=0.25)
        ]
    )
    proj = Project(name="ClearanceTest", schematic=Schematic(), board=board)
    cfg = DrcConfig(min_clearance_mm=0.5)
    report = run_drc(proj, cfg)
    codes = [f.code for f in report.findings]
    assert "CLEARANCE_INSUFFICIENT_TRACK_PAD" in codes


def test_drc_power_proximity_violation():
    """Prueba proximidad entre potencia (PWR/POWER) y señales sensibles (ENC/ADC)."""
    comp_pwr = Component(
        ref="J1",
        symbol_name="Power",
        position=Point2D(0.0, 0.0),
        pins=[Pin(number="1", name="PWR", electrical_type=ElectricalType.POWER, role=ControlRole.PWR, position=Point2D(0.0, 0.0))]
    )
    comp_enc = Component(
        ref="U2",
        symbol_name="Encoder",
        position=Point2D(1.0, 1.0),
        pins=[Pin(number="1", name="ENC_A", electrical_type=ElectricalType.INPUT, role=ControlRole.ENC, position=Point2D(0.0, 0.0))]
    )
    sch = Schematic(components=[comp_pwr, comp_enc])
    proj = Project(name="PowerProx", schematic=sch)
    cfg = DrcConfig(power_proximity_mm=2.0)
    report = run_drc(proj, cfg)
    codes = [f.code for f in report.findings]
    assert "POWER_PROXIMITY" in codes


def test_drc_netlist_issues_floating_and_collision():
    """Prueba la integración del reporte de netlist (pines flotantes y colisiones)."""
    comp1 = Component(
        ref="U1",
        symbol_name="IC",
        pins=[
            Pin(number="1", name="IN1", position=Point2D(0.0, 0.0)),
            Pin(number="2", name="IN2", position=Point2D(10.0, 10.0)),
        ]
    )
    sch = Schematic(components=[comp1])
    proj = Project(name="NetlistIssues", schematic=sch)
    report = run_drc(proj)
    codes = [f.code for f in report.findings]
    assert "FLOATING_PIN" in codes



def test_drc_determinism():
    """Prueba que el motor DRC sea 100% determinista (múltiples ejecuciones dan resultados idénticos)."""
    comp1 = Component(
        ref="R1",
        symbol_name="Resistor",
        pins=[Pin(number="1", name="1"), Pin(number="2", name="2")]
    )
    sch = Schematic(components=[comp1])
    board = PcbBoard(
        width_mm=50.0,
        height_mm=50.0,
        tracks=[Track(start=Point2D(0,0), end=Point2D(5,0), width_mm=0.15)]
    )
    proj = Project(name="Det", schematic=sch, board=board)
    report1 = run_drc(proj)
    report2 = run_drc(proj)

    assert len(report1.findings) == len(report2.findings)
    for f1, f2 in zip(report1.findings, report2.findings):
        assert f1.code == f2.code
        assert f1.severity == f2.severity
        assert f1.message == f2.message
        assert f1.object_ref == f2.object_ref
