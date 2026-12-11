"""Pruebas unitarias para los exportadores deterministas de BOM y Fabricación (MT-08)."""

from __future__ import annotations

import pytest

from klincad.core.library import get_symbol
from klincad.core.model import (
    BoardLayer,
    Component,
    PcbBoard,
    PlacedFootprint,
    Point2D,
    Project,
    Schematic,
    Via,
)
from klincad.export import (
    export_bom_csv,
    export_bom_json,
    export_drill_report,
    export_fabrication_summary,
    generate_bom_rows,
    generate_drill_report,
    generate_fabrication_summary,
)


def test_bom_grouping_and_determinism() -> None:
    # Crear un proyecto de prueba con componentes de varios valores y footprints
    r_sym = get_symbol("R")
    c_sym = get_symbol("C")

    comp_r1 = Component(ref="R1", symbol_name="R", value="10k", footprint_name="R_0805", pins=r_sym.pins)
    comp_r2 = Component(ref="R2", symbol_name="R", value="10k", footprint_name="R_0805", pins=r_sym.pins)
    comp_r3 = Component(ref="R3", symbol_name="R", value="1k", footprint_name="R_0603", pins=r_sym.pins)
    comp_c1 = Component(ref="C1", symbol_name="C", value="100nF", footprint_name="R_0603", pins=c_sym.pins)

    # Introducir desordenados para verificar orden determinista
    project = Project(
        name="TestBOMProject",
        schematic=Schematic(
            title="BOM Test Schematic",
            components=[comp_r3, comp_r1, comp_c1, comp_r2],
        ),
    )

    rows = generate_bom_rows(project)
    # Debe agrupar R1 y R2 en una fila (qty=2), R3 en otra (qty=1), C1 en otra (qty=1)
    # Ordenados por value, footprint, symbol -> 100nF, 1k, 10k
    assert len(rows) == 3

    # Fila 1: 100nF
    assert rows[0]["value"] == "100nF"
    assert rows[0]["qty"] == 1
    assert rows[0]["references"] == ["C1"]

    # Fila 2: 10k
    assert rows[1]["value"] == "10k"
    assert rows[1]["qty"] == 2
    assert rows[1]["references"] == ["R1", "R2"]

    # Fila 3: 1k
    assert rows[2]["value"] == "1k"
    assert rows[2]["qty"] == 1
    assert rows[2]["references"] == ["R3"]

    # Verificar exportadores CSV y JSON (determinismo byte a byte)
    csv1 = export_bom_csv(project)
    csv2 = export_bom_csv(project)
    assert csv1 == csv2
    assert "References,Quantity,Value,Footprint,Symbol" in csv1
    assert "R1, R2" in csv1

    json1 = export_bom_json(project)
    json2 = export_bom_json(project)
    assert json1 == json2
    assert '"total_components": 4' in json1


def test_bom_empty_project() -> None:
    project = Project(name="EmptyProject", schematic=Schematic(components=[]))
    rows = generate_bom_rows(project)
    assert rows == []

    csv_text = export_bom_csv(project)
    assert "References,Quantity,Value,Footprint,Symbol" in csv_text

    json_text = export_bom_json(project)
    assert '"total_components": 0' in json_text


def test_fabrication_summary_and_drills() -> None:
    r_sym = get_symbol("R")
    j_sym = get_symbol("J")  # Usa PinHeader_1x04 que tiene pads THT con drill_mm=1.0

    comp_j1 = Component(ref="J1", symbol_name="J", value="Conn", footprint_name="PinHeader_1x04", pins=j_sym.pins)
    comp_r1 = Component(ref="R1", symbol_name="R", value="10k", footprint_name="R_0805", pins=r_sym.pins)

    board = PcbBoard(
        width_mm=50.0,
        height_mm=30.0,
        footprints=[
            PlacedFootprint(ref="J1", footprint=get_symbol("J").default_footprint_name and get_symbol("J").default_footprint_name and get_symbol("J").default_footprint_name and __import__("klincad.core.library", fromlist=["get_footprint"]).get_footprint("PinHeader_1x04"), position=Point2D(10.0, 10.0)),
            PlacedFootprint(ref="R1", footprint=__import__("klincad.core.library", fromlist=["get_footprint"]).get_footprint("R_0805"), position=Point2D(25.0, 20.0)),
        ],
        vias=[
            Via(position=Point2D(15.0, 15.0), diameter_mm=0.6, drill_mm=0.3, net_name="GND"),
            Via(position=Point2D(15.0, 18.0), diameter_mm=0.6, drill_mm=0.3, net_name="VCC"),
        ],
    )

    project = Project(
        name="FabProject",
        schematic=Schematic(components=[comp_j1, comp_r1]),
        board=board,
    )

    # Resumen de fabricación
    summary = generate_fabrication_summary(project)
    assert summary["board_defined"] is True
    assert summary["dimensions_mm"]["width"] == 50.0
    assert summary["dimensions_mm"]["height"] == 30.0
    assert "F_CU" in summary["layers"]
    assert "THRU_HOLE" in summary["layers"]
    assert summary["statistics"]["vias"] == 2
    assert summary["statistics"]["placed_footprints"] == 2

    # Reporte de taladros
    drill_rep = generate_drill_report(project)
    # PinHeader_1x04 tiene 4 pines THT con drill 1.0 -> 4 pads con drill
    # Vias tiene 2 vias con drill 0.3 -> 2 vias con drill
    # Total de huecos: 4 + 2 = 6
    assert drill_rep["total_holes"] == 6

    # Tabla resumen de taladros ordenada por diámetro
    summary_table = drill_rep["drill_summary_table"]
    assert len(summary_table) == 2
    assert summary_table[0]["drill_mm"] == 0.3
    assert summary_table[0]["count"] == 2
    assert summary_table[1]["drill_mm"] == 1.0
    assert summary_table[1]["count"] == 4

    # Determinismo byte a byte en salidas JSON de fabricación
    sum_json1 = export_fabrication_summary(project)
    sum_json2 = export_fabrication_summary(project)
    assert sum_json1 == sum_json2

    drill_json1 = export_drill_report(project)
    drill_json2 = export_drill_report(project)
    assert drill_json1 == drill_json2


def test_fabrication_no_board_and_no_drills() -> None:
    project = Project(name="NoBoardProject", schematic=Schematic(components=[]))
    summary = generate_fabrication_summary(project)
    assert summary["board_defined"] is False
    assert summary["statistics"]["vias"] == 0

    drill_rep = generate_drill_report(project)
    assert drill_rep["total_holes"] == 0
    assert drill_rep["drill_summary_table"] == []
    assert drill_rep["drill_holes"] == []
