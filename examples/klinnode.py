"""Caso representativo KlinNode (MT-13): nodo de control/mecatronica determinista.

Construye un ``Project`` completo sin PySide6: esquematico (MCU, regulador,
sensor/ADC, driver PWM, bus I2C, resistencias/capacitor y punto de prueba)
conectado por cables y NetLabels, y PCB de 2 capas (80x60 mm) con footprints
en F_CU/B_CU, pistas en ambas capas, vias y zona de cobre GND en B_CU.

Uso: ``from examples.klinnode import build_klinnode_project`` o ejecutar
``python examples/klinnode.py`` para un resumen por stdout (sin archivos).
"""
from __future__ import annotations

import copy
from pathlib import Path
import sys
from typing import List

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from klincad.core.library import get_footprint, get_symbol  # noqa: E402
from klincad.core.model import (  # noqa: E402
    BoardLayer, Component, ControlRole, CopperZone, NetLabel, PcbBoard,
    PlacedFootprint, Point2D, Project, Schematic, Track, Via, Wire,
)

PROJECT_NAME = "KlinNode-Control-Node"
BOARD_WIDTH_MM = 80.0
BOARD_HEIGHT_MM = 60.0


def _component(ref: str, symbol_name: str, value: str, x: float, y: float,
               footprint: str, mpn: str = "") -> Component:
    symbol = get_symbol(symbol_name)
    attrs = {"MPN": mpn} if mpn else {}
    return Component(
        ref=ref, symbol_name=symbol_name, value=value,
        footprint_name=footprint, position=Point2D(x, y),
        pins=copy.deepcopy(symbol.pins), attributes=attrs,
    )


def _placed(ref: str, footprint_name: str, x: float, y: float,
            layer: BoardLayer = BoardLayer.F_CU,
            rotation_deg: float = 0.0) -> PlacedFootprint:
    # deepcopy: el catalogo devuelve el Footprint compartido; nunca mutarlo.
    return PlacedFootprint(
        ref=ref, footprint=copy.deepcopy(get_footprint(footprint_name)),
        position=Point2D(x, y), rotation_deg=rotation_deg, layer=layer,
    )


def _label(name: str, x: float, y: float,
           role: ControlRole = ControlRole.NET_LABEL) -> NetLabel:
    return NetLabel(name=name, position=Point2D(x, y), role=role)


def build_klinnode_schematic() -> Schematic:
    """Esquematico KlinNode. Pines MCU 9..32 (GPIO sin uso) quedan flotantes
    a proposito: el DRC los reporta como WARNING, sin errores."""
    u1 = _component("U1", "MCU", "KLN-MCU-32", 30.0, 25.0, "LQFP-32", "KLN-MCU-32")
    reg1 = _component("REG1", "PWR", "AP2112-3.3", 15.0, 25.0, "SOT-23", "AP2112K-3.3TR")
    # SENS pin 3 (OUT) en (30, 19.92): coincide con U1.3 ADC_CH0 (conexion
    # directa pin-a-pin). Sus pines NC quedan flotantes a proposito.
    u2 = _component("U2", "SENS", "TMP36", 20.0, 19.92, "SOIC-8", "TMP36GT9Z")
    drv1 = _component("DRV1", "DRV", "TB6612FNG", 45.0, 22.46, "SOIC-8", "TB6612FNG")
    j1 = _component("J1", "J", "Header 1x04", 5.0, 10.0, "PinHeader_1x04", "HDR-1x04")
    # TP lejos del cable VCC (35,25)-(35,30): su pin no debe tocar ese cable.
    tp1 = _component("TP1", "TP", "", 38.0, 30.0, "TP_Pad", "TP-PAD-1MM")
    r1 = _component("R1", "R", "10k", 20.0, 5.0, "R_0805", "RC0805-10K")
    c1 = _component("C1", "C", "100nF", 20.0, 10.0, "R_0805", "CC0805-100N")
    # U2.3 (OUT, x+10) coincide con U1.3 ADC_CH0 (30, 19.92): conexion directa.
    # Nota: en este modelo TODO contacto geometrico une nets, asi que cada
    # cable une exactamente dos pines objetivo (sin tocar otros pines).
    wires = [
        Wire(Point2D(30.0, 17.38), Point2D(45.0, 17.38), net_name="MOTOR_PWM"),
        Wire(Point2D(5.0, 10.0), Point2D(15.0, 25.0), net_name="VIN_5V"),
        # TP1 une por etiqueta TP_VCC_3V3 (rama de prueba propia, rol TEST).
        Wire(Point2D(38.0, 30.0), Point2D(38.0, 35.0), net_name="TP_VCC_3V3"),
    ]
    labels = [
        _label("VCC_3V3", 25.0, 23.73), _label("VCC_3V3", 30.0, 25.0),
        _label("VCC_3V3", 20.0, 19.92), _label("TP_VCC_3V3", 38.0, 30.0, ControlRole.TEST),
        _label("GND", 15.0, 22.46, ControlRole.PWR),
        _label("GND", 30.0, 22.46, ControlRole.PWR),
        _label("GND", 20.0, 17.38, ControlRole.PWR),
        _label("GND", 45.0, 19.92, ControlRole.PWR),
        _label("GND", 5.0, 7.46, ControlRole.PWR),
        _label("ENC_A", 30.0, 14.84, ControlRole.ENC),
        _label("ENC_B", 30.0, 12.30, ControlRole.ENC),
        _label("I2C_SDA", 5.0, 4.92, ControlRole.BUS),
        _label("I2C_SCL", 5.0, 2.38, ControlRole.BUS),
        _label("CAN_H", 30.0, 9.76, ControlRole.BUS),
        _label("CAN_L", 30.0, 7.22, ControlRole.BUS),
        _label("ADC_CH0", 30.0, 19.92, ControlRole.ADC),
        _label("ADC_CH0", 30.0, 5.0), _label("GND", 20.0, 5.0, ControlRole.PWR),
        _label("ADC_CH0", 30.0, 10.0), _label("GND", 20.0, 10.0, ControlRole.PWR),
    ]
    return Schematic(
        title="KlinNode Control Node",
        components=[u1, reg1, u2, drv1, j1, tp1, r1, c1],
        wires=wires, net_labels=labels,
    )



def build_klinnode_board() -> PcbBoard:
    """PCB 80x60 mm: footprints en ambas capas, pistas F_CU/B_CU, vias y GND."""
    footprints = [
        _placed("U1", "LQFP-32", 40.0, 30.0),
        _placed("REG1", "SOT-23", 15.0, 30.0),
        _placed("U2", "SOIC-8", 20.0, 45.0),
        _placed("DRV1", "SOIC-8", 60.0, 45.0, BoardLayer.B_CU),
        _placed("J1", "PinHeader_1x04", 8.0, 12.0),
        _placed("TP1", "TP_Pad", 55.0, 15.0),
        _placed("R1", "R_0805", 25.0, 52.0),
        _placed("C1", "R_0805", 30.0, 52.0),
    ]
    tracks = [
        Track(Point2D(15.0, 30.0), Point2D(40.0, 30.0), 0.5, BoardLayer.F_CU, "VCC_3V3"),
        Track(Point2D(20.0, 45.0), Point2D(40.0, 30.0), 0.25, BoardLayer.F_CU, "ADC_CH0"),
        Track(Point2D(40.0, 30.0), Point2D(60.0, 35.0), 0.3, BoardLayer.F_CU, "MOTOR_PWM"),
        Track(Point2D(8.0, 12.0), Point2D(15.0, 30.0), 0.4, BoardLayer.B_CU, "VIN_5V"),
        Track(Point2D(60.0, 35.0), Point2D(60.0, 45.0), 0.3, BoardLayer.B_CU, "MOTOR_PWM"),
        Track(Point2D(55.0, 15.0), Point2D(40.0, 30.0), 0.25, BoardLayer.B_CU, "VCC_3V3"),
    ]
    vias = [
        Via(Point2D(60.0, 35.0), 0.8, 0.4, "MOTOR_PWM"),
        Via(Point2D(25.0, 45.0), 0.8, 0.4, "GND"),
        Via(Point2D(50.0, 20.0), 0.8, 0.4, "GND"),
    ]
    zone = CopperZone(
        layer=BoardLayer.B_CU,
        points=[Point2D(2.0, 2.0), Point2D(78.0, 2.0),
                Point2D(78.0, 58.0), Point2D(2.0, 58.0)],
        net_name="GND", clearance_mm=0.25,
    )
    return PcbBoard(
        width_mm=BOARD_WIDTH_MM, height_mm=BOARD_HEIGHT_MM,
        footprints=footprints, tracks=tracks, vias=vias, copper_zones=[zone],
    )


def build_klinnode_project() -> Project:
    """Proyecto KlinNode completo y determinista (instancias frescas)."""
    return Project(
        name=PROJECT_NAME, version="0.1.0",
        schematic=build_klinnode_schematic(), board=build_klinnode_board(),
    )


def main() -> int:
    from klincad.core.netlist import extract_netlist
    from klincad.drc.engine import run_drc

    project = build_klinnode_project()
    netlist = extract_netlist(project.schematic)
    report = run_drc(project)
    print(f"KlinNode: {len(project.schematic.components)} componentes, "
          f"{len(netlist.nets)} nets, DRC errors={len(report.errors)} "
          f"warnings={len(report.warnings)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
