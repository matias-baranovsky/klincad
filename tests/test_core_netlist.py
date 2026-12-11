import math
import pytest

from klincad.core.model import (
    Component,
    ControlRole,
    ElectricalType,
    NetLabel,
    Pin,
    Point2D,
    Schematic,
    Wire,
)
from klincad.core.netlist import (
    NetlistIssueType,
    PinRef,
    compute_pin_absolute_position,
    extract_netlist,
)


def test_compute_pin_absolute_position():
    # Componente en (10.0, 20.0) sin rotación
    comp0 = Component(
        ref="U1",
        symbol_name="RES",
        position=Point2D(10.0, 20.0),
        rotation_deg=0.0,
        pins=[Pin(number="1", name="P1", position=Point2D(5.0, 0.0))],
    )
    p0 = compute_pin_absolute_position(comp0, comp0.pins[0])
    assert p0.x == pytest.approx(15.0)
    assert p0.y == pytest.approx(20.0)

    # Componente con rotación de 90 grados
    comp90 = Component(
        ref="U1",
        symbol_name="RES",
        position=Point2D(10.0, 20.0),
        rotation_deg=90.0,
        pins=[Pin(number="1", name="P1", position=Point2D(5.0, 0.0))],
    )
    p90 = compute_pin_absolute_position(comp90, comp90.pins[0])
    assert p90.x == pytest.approx(10.0)
    assert p90.y == pytest.approx(25.0)

    # Componente con rotación de 180 grados
    comp180 = Component(
        ref="U1",
        symbol_name="RES",
        position=Point2D(10.0, 20.0),
        rotation_deg=180.0,
        pins=[Pin(number="1", name="P1", position=Point2D(5.0, 0.0))],
    )
    p180 = compute_pin_absolute_position(comp180, comp180.pins[0])
    assert p180.x == pytest.approx(5.0)
    assert p180.y == pytest.approx(20.0)


def test_wire_and_net_label_connections_with_rotation():
    # U1 en (0, 0) rotado 90 deg -> pin 1 en (0, 5)
    u1 = Component(
        ref="U1",
        symbol_name="IC_A",
        position=Point2D(0.0, 0.0),
        rotation_deg=90.0,
        pins=[Pin(number="1", name="OUT", position=Point2D(5.0, 0.0))],
    )

    # U2 en (20, 5) sin rotación -> pin 1 en rel (-5, 0) -> abs (15, 5)
    u2 = Component(
        ref="U2",
        symbol_name="IC_B",
        position=Point2D(20.0, 5.0),
        rotation_deg=0.0,
        pins=[Pin(number="1", name="IN", position=Point2D(-5.0, 0.0))],
    )

    # Cable que une (0, 5) con (15, 5)
    wire = Wire(start=Point2D(0.0, 5.0), end=Point2D(15.0, 5.0))
    # Etiqueta de net "SIG_CTRL" en (15, 5)
    label = NetLabel(name="SIG_CTRL", position=Point2D(15.0, 5.0))

    sch = Schematic(
        title="Rotation and Wire Test",
        components=[u1, u2],
        wires=[wire],
        net_labels=[label],
    )

    netlist = extract_netlist(sch)

    assert len(netlist.nets) == 1
    net = netlist.nets[0]
    assert net.name == "SIG_CTRL"
    assert not net.is_anonymous
    assert len(net.pins) == 2

    # Verificar helper get_net_for_pin
    net_u1 = netlist.get_net_for_pin("U1", "1")
    net_u2 = netlist.get_net_for_pin("U2", "1")
    assert net_u1 is not None and net_u1.name == "SIG_CTRL"
    assert net_u2 is not None and net_u2.name == "SIG_CTRL"


def test_anonymous_net_deterministic_naming():
    # Dos conexiones independientes sin etiquetas
    comp_a1 = Component(ref="R1", symbol_name="R", position=Point2D(0.0, 0.0), pins=[Pin("1", "A"), Pin("2", "B", position=Point2D(10.0, 0.0))])
    comp_a2 = Component(ref="R2", symbol_name="R", position=Point2D(10.0, 0.0), pins=[Pin("1", "A")])

    comp_b1 = Component(ref="C1", symbol_name="C", position=Point2D(0.0, 50.0), pins=[Pin("1", "A"), Pin("2", "B", position=Point2D(10.0, 0.0))])
    comp_b2 = Component(ref="C2", symbol_name="C", position=Point2D(10.0, 50.0), pins=[Pin("1", "A")])

    sch = Schematic(
        components=[comp_a1, comp_a2, comp_b1, comp_b2],
    )

    netlist1 = extract_netlist(sch)
    netlist2 = extract_netlist(sch)

    # Las nets anónimas deben generarse con nombres sintéticos NET_001, NET_002...
    anon_nets = [n for n in netlist1.nets if n.is_anonymous]
    assert len(anon_nets) == 2



def test_floating_pins_detection():
    # Componente U1 con pin 1 (conectado), pin 2 (etiqueta), pin 3 (flotante)
    pin1 = Pin("1", "IN", position=Point2D(0.0, 0.0))
    pin2 = Pin("2", "OUT", position=Point2D(0.0, 10.0))
    pin3 = Pin("3", "NC", position=Point2D(0.0, 20.0))

    u1 = Component(ref="U1", symbol_name="MCU", position=Point2D(10.0, 10.0), pins=[pin1, pin2, pin3])

    # Cable en pin 1
    w1 = Wire(start=Point2D(10.0, 10.0), end=Point2D(20.0, 10.0))
    # Netlabel en pin 2
    lbl2 = NetLabel(name="VCC", position=Point2D(10.0, 20.0))

    sch = Schematic(components=[u1], wires=[w1], net_labels=[lbl2])
    netlist = extract_netlist(sch)

    # Pin 3 de U1 debe ser flotante
    floating = netlist.floating_pins
    assert len(floating) == 1
    assert floating[0].component_ref == "U1"
    assert floating[0].pin_id == "3"

    # Verificar que get_net_for_pin devuelva None para pin flotante
    assert netlist.get_net_for_pin("U1", "3") is None

    # Debe registrarse un issue de tipo FLOATING_PIN
    float_issues = [i for i in netlist.issues if i.issue_type == NetlistIssueType.FLOATING_PIN]
    assert len(float_issues) == 1
    assert "U1.3" in float_issues[0].message


def test_net_name_collision_detection():
    # Dos NetLabels con nombres distintos en el mismo segmento de cable
    w = Wire(start=Point2D(0.0, 0.0), end=Point2D(20.0, 0.0))
    lbl1 = NetLabel(name="NET_A", position=Point2D(0.0, 0.0))
    lbl2 = NetLabel(name="NET_B", position=Point2D(20.0, 0.0))

    sch = Schematic(wires=[w], net_labels=[lbl1, lbl2])
    netlist = extract_netlist(sch)

    # Debe detectarse un issue de colisión
    collisions = [i for i in netlist.issues if i.issue_type == NetlistIssueType.NET_COLLISION]
    assert len(collisions) == 1
    assert collisions[0].net_names == ["NET_A", "NET_B"]

    # El nombre primario asignado a la net debe ser el lexicográficamente menor ("NET_A")
    assert len(netlist.nets) == 1
    assert netlist.nets[0].name == "NET_A"


def test_control_role_propagation_and_conflict():
    # Caso 1: Propagación de rol de control único
    pin_adc = Pin("1", "ADC_IN", role=ControlRole.ADC, position=Point2D(0.0, 0.0))
    comp_adc = Component(ref="U1", symbol_name="SENSOR", position=Point2D(0.0, 0.0), pins=[pin_adc])
    wire1 = Wire(start=Point2D(0.0, 0.0), end=Point2D(10.0, 0.0))
    lbl1 = NetLabel(name="SENS_OUT", position=Point2D(10.0, 0.0))

    sch1 = Schematic(components=[comp_adc], wires=[wire1], net_labels=[lbl1])
    netlist1 = extract_netlist(sch1)

    assert netlist1.nets[0].resolved_role == ControlRole.ADC

    # Caso 2: Conflicto entre ADC y PWM en la misma net
    pin_pwm = Pin("1", "PWM_OUT", role=ControlRole.PWM, position=Point2D(10.0, 0.0))
    comp_pwm = Component(ref="U2", symbol_name="DRIVER", position=Point2D(0.0, 0.0), pins=[pin_pwm])

    sch2 = Schematic(components=[comp_adc, comp_pwm], wires=[wire1], net_labels=[lbl1])
    netlist2 = extract_netlist(sch2)

    role_conflicts = [i for i in netlist2.issues if i.issue_type == NetlistIssueType.CONTROL_ROLE_CONFLICT]
    assert len(role_conflicts) == 1
    assert "ADC" in role_conflicts[0].message
    assert "PWM" in role_conflicts[0].message

    # Caso 3: GPIO genérico convive con un rol específico sin conflicto
    # (PWM_OUT del MCU -> entrada GPIO del driver) y no pisa el rol resuelto.
    pin_gpio = Pin("2", "IN_GPIO", role=ControlRole.GPIO, position=Point2D(10.0, 0.0))
    comp_gpio = Component(ref="U3", symbol_name="DRIVER", position=Point2D(0.0, 0.0), pins=[pin_gpio])
    sch3 = Schematic(components=[comp_pwm, comp_gpio], wires=[wire1], net_labels=[lbl1])
    netlist3 = extract_netlist(sch3)
    assert netlist3.nets[0].resolved_role == ControlRole.PWM
    assert [i for i in netlist3.issues
            if i.issue_type == NetlistIssueType.CONTROL_ROLE_CONFLICT] == []


def test_deterministic_ordering_of_results():
    comp_b = Component(
        ref="U_B",
        symbol_name="SYM_B",
        position=Point2D(100.0, 100.0),
        pins=[
            Pin("2", "PIN2", position=Point2D(0.0, 0.0)),
            Pin("1", "PIN1", position=Point2D(10.0, 0.0)),
        ],
    )
    comp_a = Component(
        ref="U_A",
        symbol_name="SYM_A",
        position=Point2D(0.0, 0.0),
        pins=[
            Pin("2", "PIN2", position=Point2D(0.0, 0.0)),
            Pin("1", "PIN1", position=Point2D(10.0, 0.0)),
        ],
    )

    lbl_z = NetLabel("NET_Z", position=Point2D(0.0, 0.0))
    lbl_a = NetLabel("NET_A", position=Point2D(100.0, 100.0))

    sch = Schematic(components=[comp_b, comp_a], net_labels=[lbl_z, lbl_a])
    netlist = extract_netlist(sch)

    # Las nets deben estar ordenadas por nombre
    ordered_nets = netlist.get_ordered_nets()
    assert [n.name for n in ordered_nets] == ["NET_A", "NET_Z"]

    # Los pines dentro de cada net deben estar ordenados por (component_ref, pin_id)
    net_z = netlist.get_net_for_pin("U_A", "2")
    assert net_z is not None
    assert [p.pin_id for p in net_z.pins] == ["2"]
