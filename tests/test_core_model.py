import math
import pytest
from klincad.core.model import (
    BoardLayer,
    Component,
    ControlRole,
    CopperZone,
    ElectricalType,
    Footprint,
    NetLabel,
    Pad,
    PcbBoard,
    Pin,
    PlacedFootprint,
    Point2D,
    Project,
    Schematic,
    Track,
    Via,
    Wire,
)


def test_point2d_valid_and_invalid():
    p = Point2D(10.5, -5.2)
    assert p.x == 10.5
    assert p.y == -5.2

    with pytest.raises(ValueError, match="número finito"):
        Point2D(float("nan"), 0.0)

    with pytest.raises(ValueError, match="número finito"):
        Point2D(0.0, float("inf"))


def test_pad_validations():
    # Pad válido SMD
    p1 = Pad(number="1", position=Point2D(0.0, 0.0), width_mm=1.5, height_mm=0.8)
    assert p1.number == "1"
    assert p1.drill_mm is None

    # Pad válido THT
    p2 = Pad(number="2", position=Point2D(2.54, 0.0), width_mm=1.6, height_mm=1.6, drill_mm=0.8)
    assert p2.drill_mm == 0.8

    # Identificador vacío
    with pytest.raises(ValueError, match="no puede estar vacío"):
        Pad(number="", position=Point2D(0.0, 0.0), width_mm=1.0, height_mm=1.0)

    # Dimensiones no positivas
    with pytest.raises(ValueError, match="width_mm.*debe ser > 0"):
        Pad(number="1", position=Point2D(0.0, 0.0), width_mm=0.0, height_mm=1.0)

    with pytest.raises(ValueError, match="height_mm.*debe ser > 0"):
        Pad(number="1", position=Point2D(0.0, 0.0), width_mm=1.0, height_mm=-0.5)

    # Drill inválido (drill >= dimensión)
    with pytest.raises(ValueError, match="debe ser menor"):
        Pad(number="1", position=Point2D(0.0, 0.0), width_mm=1.0, height_mm=1.0, drill_mm=1.0)

    with pytest.raises(ValueError, match="drill_mm.*debe ser > 0"):
        Pad(number="1", position=Point2D(0.0, 0.0), width_mm=1.0, height_mm=1.0, drill_mm=0.0)


def test_footprint_and_placed_footprint():
    pad1 = Pad(number="1", position=Point2D(-1.0, 0.0), width_mm=1.0, height_mm=1.0)
    pad2 = Pad(number="2", position=Point2D(1.0, 0.0), width_mm=1.0, height_mm=1.0)

    fp = Footprint(name="R_0805", description="Resistor SMD 0805", pads=[pad1, pad2])
    assert fp.name == "R_0805"
    assert len(fp.pads) == 2

    # Nombre vacío
    with pytest.raises(ValueError, match="no puede estar vacío"):
        Footprint(name="")

    # Pads duplicados
    with pytest.raises(ValueError, match="Pad con número duplicado '1'"):
        Footprint(name="Bad_FP", pads=[pad1, pad1])

    # Placed footprint
    placed = PlacedFootprint(ref="R1", footprint=fp, position=Point2D(10.0, 20.0), rotation_deg=90.0)
    assert placed.ref == "R1"
    assert placed.rotation_deg == 90.0

    with pytest.raises(ValueError, match="ref.*no puede estar vacía"):
        PlacedFootprint(ref="", footprint=fp)

    with pytest.raises(ValueError, match="debe ser F_CU o B_CU"):
        PlacedFootprint(ref="R1", footprint=fp, layer=BoardLayer.EDGE_CUTS)


def test_component_and_pin_validations():
    pin1 = Pin(number="1", name="IN", electrical_type=ElectricalType.INPUT, role=ControlRole.ADC)
    pin2 = Pin(number="2", name="GND", electrical_type=ElectricalType.POWER, role=ControlRole.PWR)

    comp = Component(ref="U1", symbol_name="MCU_ADC", pins=[pin1, pin2])
    assert comp.ref == "U1"
    assert len(comp.pins) == 2

    # Pin vacío
    with pytest.raises(ValueError, match="identificador 'number' del Pin"):
        Pin(number="", name="BAD")

    # Componente vacío
    with pytest.raises(ValueError, match="referencia 'ref' del Component"):
        Component(ref="", symbol_name="SYM")

    with pytest.raises(ValueError, match="symbol_name.*no puede estar vacío"):
        Component(ref="U1", symbol_name="")

    # Pines duplicados
    with pytest.raises(ValueError, match="Pin con número duplicado '1'"):
        Component(ref="U1", symbol_name="SYM", pins=[pin1, pin1])


def test_wire_and_net_label():
    w = Wire(start=Point2D(0.0, 0.0), end=Point2D(10.0, 0.0), net_name="SIG")
    assert w.net_name == "SIG"

    # Wire de longitud 0
    with pytest.raises(ValueError, match="longitud cero"):
        Wire(start=Point2D(5.0, 5.0), end=Point2D(5.0, 5.0))

    label = NetLabel(name="PWM_OUT", position=Point2D(10.0, 5.0), role=ControlRole.PWM)
    assert label.name == "PWM_OUT"
    assert label.role == ControlRole.PWM

    with pytest.raises(ValueError, match="nombre 'name' de NetLabel"):
        NetLabel(name="   ", position=Point2D(0.0, 0.0))


def test_schematic_validations():
    c1 = Component(ref="R1", symbol_name="Resistor")
    c2 = Component(ref="R2", symbol_name="Resistor")
    sch = Schematic(title="Test Schematic", components=[c1, c2])
    assert len(sch.components) == 2

    with pytest.raises(ValueError, match="ref.*duplicado en Schematic: 'R1'"):
        Schematic(components=[c1, c1])


def test_track_and_via():
    t = Track(start=Point2D(0.0, 0.0), end=Point2D(15.0, 0.0), width_mm=0.25, layer=BoardLayer.F_CU)
    assert t.width_mm == 0.25

    with pytest.raises(ValueError, match="longitud cero"):
        Track(start=Point2D(1.0, 1.0), end=Point2D(1.0, 1.0), width_mm=0.2)

    with pytest.raises(ValueError, match="width_mm.*debe ser > 0"):
        Track(start=Point2D(0.0, 0.0), end=Point2D(5.0, 0.0), width_mm=0.0)

    with pytest.raises(ValueError, match="capa de cobre"):
        Track(start=Point2D(0.0, 0.0), end=Point2D(5.0, 0.0), width_mm=0.2, layer=BoardLayer.EDGE_CUTS)

    v = Via(position=Point2D(10.0, 10.0), diameter_mm=0.8, drill_mm=0.4, net_name="GND")
    assert v.diameter_mm == 0.8
    assert v.drill_mm == 0.4

    with pytest.raises(ValueError, match="diameter_mm.*debe ser > 0"):
        Via(position=Point2D(0.0, 0.0), diameter_mm=-0.5, drill_mm=0.3)

    with pytest.raises(ValueError, match="debe ser estrictamente menor"):
        Via(position=Point2D(0.0, 0.0), diameter_mm=0.6, drill_mm=0.6)


def test_copper_zone():
    polygon = [
        Point2D(0.0, 0.0),
        Point2D(50.0, 0.0),
        Point2D(50.0, 50.0),
        Point2D(0.0, 50.0),
    ]
    zone = CopperZone(layer=BoardLayer.B_CU, points=polygon, net_name="GND", clearance_mm=0.3)
    assert zone.net_name == "GND"
    assert zone.layer == BoardLayer.B_CU

    with pytest.raises(ValueError, match="net_name.*no puede estar vacío"):
        CopperZone(layer=BoardLayer.F_CU, points=polygon, net_name="")

    with pytest.raises(ValueError, match="requiere al menos 3 vértices"):
        CopperZone(layer=BoardLayer.F_CU, points=[Point2D(0.0, 0.0), Point2D(1.0, 1.0)], net_name="GND")

    collinear = [Point2D(0.0, 0.0), Point2D(1.0, 1.0), Point2D(2.0, 2.0)]
    with pytest.raises(ValueError, match="degenerado"):
        CopperZone(layer=BoardLayer.F_CU, points=collinear, net_name="GND")


def test_full_project_hierarchy():
    # Símbolo y componente con roles de control KlinNode
    pin_enc_a = Pin(number="1", name="ENC_A", electrical_type=ElectricalType.INPUT, role=ControlRole.ENC)
    pin_enc_b = Pin(number="2", name="ENC_B", electrical_type=ElectricalType.INPUT, role=ControlRole.ENC)
    pin_pwr = Pin(number="3", name="3V3", electrical_type=ElectricalType.POWER, role=ControlRole.PWR)
    pin_gnd = Pin(number="4", name="GND", electrical_type=ElectricalType.POWER, role=ControlRole.PWR)

    encoder_comp = Component(
        ref="U1",
        symbol_name="KlinNode_OpticalEncoder",
        value="AS5048A",
        footprint_name="SOIC-14",
        pins=[pin_enc_a, pin_enc_b, pin_pwr, pin_gnd],
    )

    schematic = Schematic(
        title="KlinNode Axis Controller",
        components=[encoder_comp],
        wires=[Wire(start=Point2D(10.0, 10.0), end=Point2D(20.0, 10.0), net_name="ENC_A")],
        net_labels=[NetLabel(name="ENC_A", position=Point2D(20.0, 10.0), role=ControlRole.ENC)],
    )

    pad1 = Pad(number="1", position=Point2D(-2.0, 0.0), width_mm=1.0, height_mm=1.5)
    pad2 = Pad(number="2", position=Point2D(2.0, 0.0), width_mm=1.0, height_mm=1.5)
    fp = Footprint(name="SOIC-14", pads=[pad1, pad2])

    placed_fp = PlacedFootprint(ref="U1", footprint=fp, position=Point2D(25.0, 25.0))

    board = PcbBoard(
        width_mm=100.0,
        height_mm=80.0,
        footprints=[placed_fp],
        tracks=[
            Track(start=Point2D(25.0, 25.0), end=Point2D(35.0, 25.0), width_mm=0.25, layer=BoardLayer.F_CU)
        ],
        vias=[Via(position=Point2D(35.0, 25.0), diameter_mm=0.8, drill_mm=0.4, net_name="ENC_A")],
    )

    proj = Project(name="KlinNode_MotorController", schematic=schematic, board=board)

    assert proj.name == "KlinNode_MotorController"
    assert proj.schematic.components[0].pins[0].role == ControlRole.ENC
    assert proj.board.width_mm == 100.0
    assert len(proj.board.footprints) == 1
    assert len(proj.board.tracks) == 1
    assert len(proj.board.vias) == 1
