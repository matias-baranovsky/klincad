"""Biblioteca base de símbolos esquemáticos y footprints para prototipos mecatrónicos y KlinNode."""

from __future__ import annotations

import unicodedata
from typing import Dict, List, Optional, Tuple

from klincad.core.model import (
    BoardLayer,
    Component,
    ControlRole,
    ElectricalType,
    Footprint,
    Pad,
    Pin,
    PlacedFootprint,
    Point2D,
    SchematicSymbol,
)


def _create_base_footprints() -> Dict[str, Footprint]:
    fps: Dict[str, Footprint] = {}

    fps["R_0402"] = Footprint(
        name="R_0402",
        description="Resistor/Capacitor SMD 0402",
        pads=[
            Pad(number="1", position=Point2D(-0.5, 0.0), width_mm=0.6, height_mm=0.6),
            Pad(number="2", position=Point2D(0.5, 0.0), width_mm=0.6, height_mm=0.6),
        ],
    )

    fps["R_0603"] = Footprint(
        name="R_0603",
        description="Resistor/Capacitor SMD 0603",
        pads=[
            Pad(number="1", position=Point2D(-0.8, 0.0), width_mm=0.8, height_mm=0.8),
            Pad(number="2", position=Point2D(0.8, 0.0), width_mm=0.8, height_mm=0.8),
        ],
    )

    fps["R_0805"] = Footprint(
        name="R_0805",
        description="Resistor/Capacitor SMD 0805",
        pads=[
            Pad(number="1", position=Point2D(-1.0, 0.0), width_mm=1.0, height_mm=1.2),
            Pad(number="2", position=Point2D(1.0, 0.0), width_mm=1.0, height_mm=1.2),
        ],
    )

    fps["SOT-23"] = Footprint(
        name="SOT-23",
        description="Transistor / Regulador SOT-23",
        pads=[
            Pad(number="1", position=Point2D(-0.95, -1.1), width_mm=0.6, height_mm=1.0),
            Pad(number="2", position=Point2D(0.95, -1.1), width_mm=0.6, height_mm=1.0),
            Pad(number="3", position=Point2D(0.0, 1.1), width_mm=0.6, height_mm=1.0),
        ],
    )

    soic8_pads = []
    for i in range(1, 5):
        y_pos = -1.905 + (i - 1) * 1.27
        soic8_pads.append(Pad(number=str(i), position=Point2D(-1.9, y_pos), width_mm=0.6, height_mm=1.5))
    for i in range(5, 9):
        y_pos = 1.905 - (i - 5) * 1.27
        soic8_pads.append(Pad(number=str(i), position=Point2D(1.9, y_pos), width_mm=0.6, height_mm=1.5))

    fps["SOIC-8"] = Footprint(
        name="SOIC-8",
        description="Circuito integrado SOIC-8",
        pads=soic8_pads,
    )

    fps["PinHeader_1x02"] = Footprint(
        name="PinHeader_1x02",
        description="Conector Pin Header 1x02 THT",
        pads=[
            Pad(number="1", position=Point2D(0.0, 0.0), width_mm=1.7, height_mm=1.7, drill_mm=1.0, layer=BoardLayer.THRU_HOLE),
            Pad(number="2", position=Point2D(0.0, 2.54), width_mm=1.7, height_mm=1.7, drill_mm=1.0, layer=BoardLayer.THRU_HOLE),
        ],
    )

    header4_pads = []
    for i in range(1, 5):
        header4_pads.append(
            Pad(
                number=str(i),
                position=Point2D(0.0, (i - 1) * 2.54),
                width_mm=1.7,
                height_mm=1.7,
                drill_mm=1.0,
                layer=BoardLayer.THRU_HOLE,
            )
        )
    fps["PinHeader_1x04"] = Footprint(
        name="PinHeader_1x04",
        description="Conector Pin Header 1x04 THT",
        pads=header4_pads,
    )

    lqfp32_pads = []
    for i in range(1, 9):
        x = -3.5 + (i - 1) * 1.0
        lqfp32_pads.append(Pad(number=str(i), position=Point2D(x, -3.8), width_mm=0.5, height_mm=1.5))
    for i in range(9, 17):
        y = -3.5 + (i - 9) * 1.0
        lqfp32_pads.append(Pad(number=str(i), position=Point2D(3.8, y), width_mm=1.5, height_mm=0.5))
    for i in range(17, 25):
        x = 3.5 - (i - 17) * 1.0
        lqfp32_pads.append(Pad(number=str(i), position=Point2D(x, 3.8), width_mm=0.5, height_mm=1.5))
    for i in range(25, 33):
        y = 3.5 - (i - 25) * 1.0
        lqfp32_pads.append(Pad(number=str(i), position=Point2D(-3.8, y), width_mm=1.5, height_mm=0.5))

    fps["LQFP-32"] = Footprint(
        name="LQFP-32",
        description="MCU KlinNode LQFP-32",
        pads=lqfp32_pads,
    )

    fps["TP_Pad"] = Footprint(
        name="TP_Pad",
        description="Punto de prueba (Test Point) SMD",
        pads=[
            Pad(number="1", position=Point2D(0.0, 0.0), width_mm=1.0, height_mm=1.0),
        ],
    )

    def _header(n: int) -> list:
        return [Pad(number=str(i), position=Point2D(0.0, (i - 1) * 2.54),
                    width_mm=1.7, height_mm=1.7, drill_mm=1.0,
                    layer=BoardLayer.THRU_HOLE) for i in range(1, n + 1)]

    def _soic(n_half: int) -> list:
        pads = []
        for i in range(1, n_half + 1):
            y = -(n_half - 1) * 1.27 / 2.0 + (i - 1) * 1.27
            pads.append(Pad(number=str(i), position=Point2D(-1.9, y),
                            width_mm=0.6, height_mm=1.5))
        for i in range(n_half + 1, 2 * n_half + 1):
            j = i - n_half - 1
            y = (n_half - 1) * 1.27 / 2.0 - j * 1.27
            pads.append(Pad(number=str(i), position=Point2D(1.9, y),
                            width_mm=0.6, height_mm=1.5))
        return pads

    def _smd2(name: str, half: float, w: float, h: float) -> None:
        fps[name] = Footprint(name=name, description=f"Componente SMD 2 hilos {name}",
            pads=[Pad(number="1", position=Point2D(-half, 0.0), width_mm=w, height_mm=h),
                  Pad(number="2", position=Point2D(half, 0.0), width_mm=w, height_mm=h)])

    fps["C_0603"] = Footprint(name="C_0603", description="Capacitor SMD 0603",
        pads=[Pad(number="1", position=Point2D(-0.8, 0.0), width_mm=0.8, height_mm=0.8),
              Pad(number="2", position=Point2D(0.8, 0.0), width_mm=0.8, height_mm=0.8)])
    _smd2("D_0805", 1.0, 1.0, 1.2)
    _smd2("LED_0805", 1.0, 1.0, 1.2)
    _smd2("SOD-123", 1.1, 0.9, 1.2)
    fps["SOIC-16"] = Footprint(name="SOIC-16", description="Circuito integrado SOIC-16", pads=_soic(8))
    fps["SOIC-14"] = Footprint(name="SOIC-14", description="Circuito integrado SOIC-14", pads=_soic(7))
    fps["SOIC-6"] = Footprint(name="SOIC-6", description="Sensor/Driver SOIC-6", pads=_soic(3))
    fps["TO-252"] = Footprint(name="TO-252", description="Regulador/MOSFET TO-252 DPAK",
        pads=[Pad(number="1", position=Point2D(-1.27, 0.0), width_mm=0.9, height_mm=2.0),
              Pad(number="2", position=Point2D(0.0, 0.0), width_mm=0.9, height_mm=2.0),
              Pad(number="3", position=Point2D(1.27, 0.0), width_mm=0.9, height_mm=2.0)])
    fps["SOT-223"] = Footprint(name="SOT-223", description="Regulador LDO SOT-223",
        pads=[Pad(number="1", position=Point2D(-2.3, -1.4), width_mm=0.9, height_mm=1.6),
              Pad(number="2", position=Point2D(0.0, -1.4), width_mm=0.9, height_mm=1.6),
              Pad(number="3", position=Point2D(2.3, -1.4), width_mm=0.9, height_mm=1.6),
              Pad(number="4", position=Point2D(0.0, 1.4), width_mm=2.0, height_mm=1.6)])
    fps["SOT-89"] = Footprint(name="SOT-89", description="Regulador/MOSFET SOT-89",
        pads=[Pad(number="1", position=Point2D(-1.5, -1.05), width_mm=0.8, height_mm=1.4),
              Pad(number="2", position=Point2D(0.0, -1.05), width_mm=0.8, height_mm=1.4),
              Pad(number="3", position=Point2D(1.5, -1.05), width_mm=0.8, height_mm=1.4)])
    fps["TO-220"] = Footprint(name="TO-220", description="Regulador/MOSFET TO-220 THT",
        pads=[Pad(number=str(i), position=Point2D((i - 1) * 2.54, 0.0), width_mm=1.7,
                  height_mm=3.2, drill_mm=1.0, layer=BoardLayer.THRU_HOLE)
              for i in (1, 2, 3)])
    relay_pads = [Pad(number=str(i), position=Point2D(x, y), width_mm=1.8, height_mm=2.8,
                      drill_mm=1.1, layer=BoardLayer.THRU_HOLE)
                  for i, (x, y) in enumerate(
                      [(-6.35, -2.54), (-6.35, 0.0), (-6.35, 2.54), (-6.35, 5.08),
                       (6.35, -2.54), (6.35, 0.0), (6.35, 2.54), (6.35, 5.08)], start=1)]
    fps["Relay_SPDT"] = Footprint(name="Relay_SPDT", description="Relé SPDT (Songle SRD) THT 8 pines",
        pads=relay_pads)
    for n in (2, 3, 4, 6, 8):
        fps[f"PinHeader_1x0{n}"] = Footprint(name=f"PinHeader_1x0{n}",
            description=f"Conector Pin Header 1x0{n} THT", pads=_header(n))
    for n in (5, 10):
        fps[f"PinHeader_1x{n:02d}"] = Footprint(name=f"PinHeader_1x{n:02d}",
            description=f"Header/bornera genérica 1x{n:02d} THT", pads=_header(n))
    fps["Crystal_3225_SMD"] = Footprint(name="Crystal_3225_SMD",
        description="Cristal SMD 3225 (2 pads)",
        pads=[Pad(number="1", position=Point2D(-1.1, 0.0), width_mm=0.9, height_mm=1.4),
              Pad(number="2", position=Point2D(1.1, 0.0), width_mm=0.9, height_mm=1.4)])
    fps["Inductor_SMD"] = Footprint(name="Inductor_SMD",
        description="Inductor/choke SMD 2 hilos",
        pads=[Pad(number="1", position=Point2D(-1.9, 0.0), width_mm=1.4, height_mm=2.0),
              Pad(number="2", position=Point2D(1.9, 0.0), width_mm=1.4, height_mm=2.0)])
    for nm, half in (("SW_Push_6mm", 2.54), ("SW_Push_12mm", 3.0)):
        fps[nm] = Footprint(name=nm, description="Pulsador táctil 2 contactos",
            pads=[Pad(number="1", position=Point2D(-half, 0.0), width_mm=1.7, height_mm=1.7, drill_mm=1.0, layer=BoardLayer.THRU_HOLE),
                  Pad(number="2", position=Point2D(half, 0.0), width_mm=1.7, height_mm=1.7, drill_mm=1.0, layer=BoardLayer.THRU_HOLE)])
    fps["Motor_DC_2P"] = Footprint(name="Motor_DC_2P",
        description="Bloque motor DC / encoder 2 vías THT",
        pads=[Pad(number="1", position=Point2D(0.0, 0.0), width_mm=1.7, height_mm=1.7, drill_mm=1.0, layer=BoardLayer.THRU_HOLE),
              Pad(number="2", position=Point2D(0.0, 2.54), width_mm=1.7, height_mm=1.7, drill_mm=1.0, layer=BoardLayer.THRU_HOLE)])
    fps["Encoder_5P"] = Footprint(name="Encoder_5P",
        description="Encoder incremental 5 vías THT",
        pads=_header(5))
    fps["Fuse_1206"] = Footprint(name="Fuse_1206",
        description="Fusible SMD 1206 (2 pads)",
        pads=[Pad(number="1", position=Point2D(-1.6, 0.0), width_mm=1.4, height_mm=1.8),
              Pad(number="2", position=Point2D(1.6, 0.0), width_mm=1.4, height_mm=1.8)])
    return fps
def _create_base_symbols() -> Dict[str, SchematicSymbol]:
    syms: Dict[str, SchematicSymbol] = {}

    syms["R"] = SchematicSymbol(
        name="R",
        description="Resistencia",
        default_footprint_name="R_0805",
        pins=[
            Pin(number="1", name="1", electrical_type=ElectricalType.PASSIVE, position=Point2D(0.0, 0.0)),
            Pin(number="2", name="2", electrical_type=ElectricalType.PASSIVE, position=Point2D(10.0, 0.0)),
        ],
    )

    syms["C"] = SchematicSymbol(
        name="C",
        description="Capacitor",
        default_footprint_name="R_0805",
        pins=[
            Pin(number="1", name="1", electrical_type=ElectricalType.PASSIVE, position=Point2D(0.0, 0.0)),
            Pin(number="2", name="2", electrical_type=ElectricalType.PASSIVE, position=Point2D(10.0, 0.0)),
        ],
    )

    syms["LED"] = SchematicSymbol(
        name="LED",
        description="LED - Diodo emisor de luz",
        default_footprint_name="R_0603",
        pins=[
            Pin(number="1", name="A", electrical_type=ElectricalType.PASSIVE, position=Point2D(0.0, 0.0), role=ControlRole.PWR),
            Pin(number="2", name="K", electrical_type=ElectricalType.PASSIVE, position=Point2D(10.0, 0.0), role=ControlRole.PWR),
        ],
    )

    syms["J"] = SchematicSymbol(
        name="J",
        description="Conector",
        default_footprint_name="PinHeader_1x04",
        pins=[
            Pin(number="1", name="VCC", electrical_type=ElectricalType.POWER, position=Point2D(0.0, 0.0), role=ControlRole.PWR),
            Pin(number="2", name="GND", electrical_type=ElectricalType.POWER, position=Point2D(0.0, -2.54), role=ControlRole.PWR),
            Pin(number="3", name="SDA", electrical_type=ElectricalType.BIDIRECTIONAL, position=Point2D(0.0, -5.08), role=ControlRole.BUS),
            Pin(number="4", name="SCL", electrical_type=ElectricalType.BIDIRECTIONAL, position=Point2D(0.0, -7.62), role=ControlRole.BUS),
        ],
    )

    # Dos columnas (16+16, paso 2.54): antes los 32 pines iban en una sola
    # columna de ~106 mm con un salto en el pin 9, deformando el símbolo.
    _mcu_specs = [
        ("VDD", ElectricalType.POWER, ControlRole.PWR),
        ("GND", ElectricalType.POWER, ControlRole.PWR),
        ("ADC_CH0", ElectricalType.INPUT, ControlRole.ADC),
        ("PWM_OUT", ElectricalType.OUTPUT, ControlRole.PWM),
        ("ENC_A", ElectricalType.INPUT, ControlRole.ENC),
        ("ENC_B", ElectricalType.INPUT, ControlRole.ENC),
        ("CAN_H", ElectricalType.BIDIRECTIONAL, ControlRole.BUS),
        ("CAN_L", ElectricalType.BIDIRECTIONAL, ControlRole.BUS),
    ] + [(f"IO_{i}", ElectricalType.BIDIRECTIONAL, ControlRole.GPIO) for i in range(9, 33)]
    mcu_pins = []
    for idx, (pname, ptype, prole) in enumerate(_mcu_specs):
        if idx < 16:
            pos = Point2D(0.0, -idx * 2.54)
        else:
            pos = Point2D(10.0, -(idx - 16) * 2.54)
        mcu_pins.append(Pin(number=str(idx + 1), name=pname, electrical_type=ptype,
                            position=pos, role=prole))

    syms["MCU"] = SchematicSymbol(
        name="MCU",
        description="Microcontrolador (MCU)",
        default_footprint_name="LQFP-32",
        pins=mcu_pins,
    )

    syms["SENS"] = SchematicSymbol(
        name="SENS",
        description="Sensor",
        default_footprint_name="SOIC-8",
        pins=[
            Pin(number="1", name="VDD", electrical_type=ElectricalType.POWER, position=Point2D(0.0, 0.0), role=ControlRole.PWR),
            Pin(number="2", name="GND", electrical_type=ElectricalType.POWER, position=Point2D(0.0, -2.54), role=ControlRole.PWR),
            Pin(number="3", name="OUT", electrical_type=ElectricalType.OUTPUT, position=Point2D(10.0, 0.0), role=ControlRole.ADC),
            Pin(number="4", name="NC", electrical_type=ElectricalType.UNSPECIFIED, position=Point2D(10.0, -2.54)),
            Pin(number="5", name="NC5", electrical_type=ElectricalType.UNSPECIFIED, position=Point2D(10.0, -5.0)),
            Pin(number="6", name="NC6", electrical_type=ElectricalType.UNSPECIFIED, position=Point2D(10.0, -7.5)),
            Pin(number="7", name="NC7", electrical_type=ElectricalType.UNSPECIFIED, position=Point2D(10.0, -10.0)),
            Pin(number="8", name="NC8", electrical_type=ElectricalType.UNSPECIFIED, position=Point2D(10.0, -12.5)),
        ],
    )

    syms["DRV"] = SchematicSymbol(
        name="DRV",
        description="Driver de motor",
        default_footprint_name="SOIC-8",
        pins=[
            Pin(number="1", name="VM", electrical_type=ElectricalType.POWER, position=Point2D(0.0, 0.0), role=ControlRole.PWR),
            Pin(number="2", name="GND", electrical_type=ElectricalType.POWER, position=Point2D(0.0, -2.54), role=ControlRole.PWR),
            Pin(number="3", name="IN1", electrical_type=ElectricalType.INPUT, position=Point2D(0.0, -5.08), role=ControlRole.PWM),
            Pin(number="4", name="OUT1", electrical_type=ElectricalType.OUTPUT, position=Point2D(10.0, -5.08), role=ControlRole.GPIO),
            Pin(number="5", name="NC5", electrical_type=ElectricalType.UNSPECIFIED, position=Point2D(10.0, -7.0)),
            Pin(number="6", name="NC6", electrical_type=ElectricalType.UNSPECIFIED, position=Point2D(10.0, -9.0)),
            Pin(number="7", name="NC7", electrical_type=ElectricalType.UNSPECIFIED, position=Point2D(10.0, -11.0)),
            Pin(number="8", name="NC8", electrical_type=ElectricalType.UNSPECIFIED, position=Point2D(10.0, -13.0)),
        ],
    )

    syms["BUS"] = SchematicSymbol(
        name="BUS",
        description="Conector de bus",
        default_footprint_name="PinHeader_1x04",
        pins=[
            Pin(number="1", name="5V", electrical_type=ElectricalType.POWER, position=Point2D(0.0, 0.0), role=ControlRole.PWR),
            Pin(number="2", name="GND", electrical_type=ElectricalType.POWER, position=Point2D(0.0, -2.54), role=ControlRole.PWR),
            Pin(number="3", name="TX", electrical_type=ElectricalType.OUTPUT, position=Point2D(0.0, -5.08), role=ControlRole.BUS),
            Pin(number="4", name="RX", electrical_type=ElectricalType.INPUT, position=Point2D(0.0, -7.62), role=ControlRole.BUS),
        ],
    )

    syms["TP"] = SchematicSymbol(
        name="TP",
        description="Punto de prueba (Test Point)",
        default_footprint_name="TP_Pad",
        pins=[
            Pin(number="1", name="TP", electrical_type=ElectricalType.PASSIVE, position=Point2D(0.0, 0.0), role=ControlRole.TEST),
        ],
    )

    syms["PWR"] = SchematicSymbol(
        name="PWR",
        description="Regulador de potencia",
        default_footprint_name="SOT-23",
        pins=[
            Pin(number="1", name="IN", electrical_type=ElectricalType.POWER, position=Point2D(0.0, 0.0), role=ControlRole.PWR),
            Pin(number="2", name="GND", electrical_type=ElectricalType.POWER, position=Point2D(0.0, -2.54), role=ControlRole.PWR),
            Pin(number="3", name="OUT", electrical_type=ElectricalType.POWER, position=Point2D(10.0, -1.27), role=ControlRole.PWR),
        ],
    )

    def _reg(name: str, desc: str) -> None:
        syms[name] = SchematicSymbol(name=name, description=desc,
            default_footprint_name="SOT-223",
            pins=[Pin(number="1", name="IN", electrical_type=ElectricalType.POWER, position=Point2D(0.0, 0.0), role=ControlRole.PWR),
                  Pin(number="2", name="GND", electrical_type=ElectricalType.POWER, position=Point2D(0.0, -2.54), role=ControlRole.PWR),
                  Pin(number="3", name="EN", electrical_type=ElectricalType.INPUT, position=Point2D(10.0, 0.0), role=ControlRole.GPIO),
                  Pin(number="4", name="OUT", electrical_type=ElectricalType.POWER, position=Point2D(10.0, -2.54), role=ControlRole.PWR)])

    _reg("REG", "Regulador de voltaje")
    _reg("LDO", "Regulador LDO")
    syms["D"] = SchematicSymbol(name="D", description="Diodo",
        default_footprint_name="D_0805",
        pins=[Pin(number="1", name="A", electrical_type=ElectricalType.PASSIVE, position=Point2D(0.0, 0.0), role=ControlRole.PWR),
              Pin(number="2", name="K", electrical_type=ElectricalType.PASSIVE, position=Point2D(10.0, 0.0), role=ControlRole.PWR)])
    syms["TVS"] = SchematicSymbol(name="TVS", description="Diodo TVS",
        default_footprint_name="SOD-123",
        pins=[Pin(number="1", name="A", electrical_type=ElectricalType.PASSIVE, position=Point2D(0.0, 0.0), role=ControlRole.PWR),
              Pin(number="2", name="K", electrical_type=ElectricalType.PASSIVE, position=Point2D(10.0, 0.0), role=ControlRole.PWR)])
    syms["Q"] = SchematicSymbol(name="Q", description="Transistor BJT",
        default_footprint_name="SOT-23",
        pins=[Pin(number="1", name="B", electrical_type=ElectricalType.INPUT, position=Point2D(0.0, -2.54), role=ControlRole.PWM),
              Pin(number="2", name="E", electrical_type=ElectricalType.PASSIVE, position=Point2D(0.0, 0.0), role=ControlRole.PWR),
              Pin(number="3", name="C", electrical_type=ElectricalType.PASSIVE, position=Point2D(10.0, -1.27), role=ControlRole.PWR)])
    syms["MOSFET"] = SchematicSymbol(name="MOSFET", description="MOSFET canal N",
        default_footprint_name="TO-252",
        pins=[Pin(number="1", name="G", electrical_type=ElectricalType.INPUT, position=Point2D(0.0, -2.54), role=ControlRole.PWM),
              Pin(number="2", name="S", electrical_type=ElectricalType.PASSIVE, position=Point2D(0.0, 0.0), role=ControlRole.PWR),
              Pin(number="3", name="D", electrical_type=ElectricalType.PASSIVE, position=Point2D(10.0, -1.27), role=ControlRole.PWR)])
    syms["OPTO"] = SchematicSymbol(name="OPTO", description="Optoacoplador",
        default_footprint_name="SOIC-8",
        pins=[Pin(number="1", name="A", electrical_type=ElectricalType.INPUT, position=Point2D(0.0, 0.0), role=ControlRole.GPIO),
              Pin(number="2", name="K", electrical_type=ElectricalType.INPUT, position=Point2D(0.0, -2.54), role=ControlRole.GPIO),
              Pin(number="3", name="NC", electrical_type=ElectricalType.UNSPECIFIED, position=Point2D(0.0, -5.08)),
              Pin(number="4", name="NC", electrical_type=ElectricalType.UNSPECIFIED, position=Point2D(0.0, -7.62)),
              Pin(number="5", name="NC", electrical_type=ElectricalType.UNSPECIFIED, position=Point2D(10.0, -7.62)),
              Pin(number="6", name="E", electrical_type=ElectricalType.OUTPUT, position=Point2D(10.0, -5.08), role=ControlRole.GPIO),
              Pin(number="7", name="C", electrical_type=ElectricalType.OUTPUT, position=Point2D(10.0, -2.54), role=ControlRole.GPIO),
              Pin(number="8", name="VCC", electrical_type=ElectricalType.POWER, position=Point2D(10.0, 0.0), role=ControlRole.PWR)])
    syms["RLY"] = SchematicSymbol(name="RLY", description="Relé electromecánico SPDT",
        default_footprint_name="Relay_SPDT",
        pins=[Pin(number="1", name="COIL-", electrical_type=ElectricalType.INPUT, position=Point2D(0.0, 0.0), role=ControlRole.GPIO),
              Pin(number="2", name="COIL+", electrical_type=ElectricalType.INPUT, position=Point2D(0.0, -2.54), role=ControlRole.GPIO),
              Pin(number="3", name="COM", electrical_type=ElectricalType.PASSIVE, position=Point2D(10.0, -2.54), role=ControlRole.PWR),
              Pin(number="4", name="NO", electrical_type=ElectricalType.PASSIVE, position=Point2D(10.0, 0.0), role=ControlRole.PWR),
              Pin(number="5", name="NC", electrical_type=ElectricalType.PASSIVE, position=Point2D(10.0, -5.08), role=ControlRole.PWR),
              Pin(number="6", name="NC", electrical_type=ElectricalType.UNSPECIFIED, position=Point2D(10.0, -7.62)),
              Pin(number="7", name="NC", electrical_type=ElectricalType.UNSPECIFIED, position=Point2D(10.0, -10.16)),
              Pin(number="8", name="NC", electrical_type=ElectricalType.UNSPECIFIED, position=Point2D(10.0, -12.7))])

    def _conn(name: str, desc: str, fp: str, specs) -> None:
        syms[name] = SchematicSymbol(name=name, description=desc,
            default_footprint_name=fp,
            pins=[Pin(number=str(i), name=n, electrical_type=t, role=r,
                      position=Point2D(0.0, -(i - 1) * 2.54))
                  for i, (n, t, r) in enumerate(specs, start=1)])

    PWR = ElectricalType.POWER
    _conn("J_PWR", "Conector de alimentación", "PinHeader_1x02",
          [("VIN", PWR, ControlRole.PWR), ("GND", PWR, ControlRole.PWR)])
    _conn("J_UART", "Conector UART", "PinHeader_1x04",
          [("VCC", PWR, ControlRole.PWR), ("GND", PWR, ControlRole.PWR),
           ("TX", ElectricalType.OUTPUT, ControlRole.BUS), ("RX", ElectricalType.INPUT, ControlRole.BUS)])
    _conn("J_I2C", "Conector I2C", "PinHeader_1x04",
          [("VCC", PWR, ControlRole.PWR), ("GND", PWR, ControlRole.PWR),
           ("SCL", ElectricalType.BIDIRECTIONAL, ControlRole.BUS), ("SDA", ElectricalType.BIDIRECTIONAL, ControlRole.BUS)])
    _conn("J_SPI", "Conector SPI", "PinHeader_1x06",
          [("VCC", PWR, ControlRole.PWR), ("GND", PWR, ControlRole.PWR),
           ("SCK", ElectricalType.OUTPUT, ControlRole.BUS), ("MISO", ElectricalType.INPUT, ControlRole.BUS),
           ("MOSI", ElectricalType.OUTPUT, ControlRole.BUS), ("CS", ElectricalType.OUTPUT, ControlRole.BUS)])
    _conn("J_CAN", "Conector CAN", "PinHeader_1x04",
          [("VCC", PWR, ControlRole.PWR), ("GND", PWR, ControlRole.PWR),
           ("CAN_H", ElectricalType.BIDIRECTIONAL, ControlRole.BUS), ("CAN_L", ElectricalType.BIDIRECTIONAL, ControlRole.BUS)])
    _conn("J_ENC", "Conector de encoder", "PinHeader_1x08",
          [("VCC", PWR, ControlRole.PWR), ("GND", PWR, ControlRole.PWR),
           ("A", ElectricalType.INPUT, ControlRole.ENC), ("B", ElectricalType.INPUT, ControlRole.ENC),
           ("Z", ElectricalType.INPUT, ControlRole.ENC), ("SIG", ElectricalType.INPUT, ControlRole.GPIO),
           ("SCL", ElectricalType.BIDIRECTIONAL, ControlRole.BUS), ("SDA", ElectricalType.BIDIRECTIONAL, ControlRole.BUS)])
    _conn("J_PWM", "Conector PWM / servo", "PinHeader_1x04",
          [("VCC", PWR, ControlRole.PWR), ("GND", PWR, ControlRole.PWR),
           ("PWM", ElectricalType.OUTPUT, ControlRole.PWM), ("SIG", ElectricalType.INPUT, ControlRole.GPIO)])
    syms["SENS_ADC"] = SchematicSymbol(name="SENS_ADC", description="Sensor analógico",
        default_footprint_name="SOIC-6",
        pins=[Pin(number="1", name="VDD", electrical_type=PWR, position=Point2D(0.0, 0.0), role=ControlRole.PWR),
              Pin(number="2", name="GND", electrical_type=PWR, position=Point2D(0.0, -2.54), role=ControlRole.PWR),
              Pin(number="3", name="OUT", electrical_type=ElectricalType.OUTPUT, position=Point2D(10.0, 0.0), role=ControlRole.ADC),
              Pin(number="4", name="NC", electrical_type=ElectricalType.UNSPECIFIED, position=Point2D(10.0, -2.54)),
              Pin(number="5", name="NC", electrical_type=ElectricalType.UNSPECIFIED, position=Point2D(10.0, -5.08)),
              Pin(number="6", name="NC", electrical_type=ElectricalType.UNSPECIFIED, position=Point2D(10.0, -7.62))])
    syms["SENS_TEMP"] = SchematicSymbol(name="SENS_TEMP", description="Sensor de temperatura",
        default_footprint_name="SOIC-8",
        pins=[Pin(number="1", name="VDD", electrical_type=PWR, position=Point2D(0.0, 0.0), role=ControlRole.PWR),
              Pin(number="2", name="GND", electrical_type=PWR, position=Point2D(0.0, -2.54), role=ControlRole.PWR),
              Pin(number="3", name="DQ/SDA", electrical_type=ElectricalType.BIDIRECTIONAL, position=Point2D(10.0, 0.0), role=ControlRole.BUS),
              Pin(number="4", name="NC", electrical_type=ElectricalType.UNSPECIFIED, position=Point2D(10.0, -2.54)),
              Pin(number="5", name="NC", electrical_type=ElectricalType.UNSPECIFIED, position=Point2D(10.0, -5.08)),
              Pin(number="6", name="NC", electrical_type=ElectricalType.UNSPECIFIED, position=Point2D(10.0, -7.62)),
              Pin(number="7", name="NC", electrical_type=ElectricalType.UNSPECIFIED, position=Point2D(10.0, -10.16)),
              Pin(number="8", name="NC", electrical_type=ElectricalType.UNSPECIFIED, position=Point2D(10.0, -12.7))])

    def _drv(name: str, desc: str, fp: str, n: int) -> None:
        pins = [Pin(number="1", name="VM", electrical_type=PWR, position=Point2D(0.0, 0.0), role=ControlRole.PWR),
                Pin(number="2", name="GND", electrical_type=PWR, position=Point2D(0.0, -2.54), role=ControlRole.PWR),
                Pin(number="3", name="IN", electrical_type=ElectricalType.INPUT, position=Point2D(0.0, -5.08), role=ControlRole.PWM)]
        # NCs solo hasta n-1; antes OUT(n) pisaba la posición de un NC.
        for i in range(4, n):
            pins.append(Pin(number=str(i), name=f"NC{i}", electrical_type=ElectricalType.UNSPECIFIED,
                            position=Point2D(10.0, -(i - 4) * 2.54)))
        pins.append(Pin(number=str(n), name="OUT", electrical_type=ElectricalType.OUTPUT,
                        position=Point2D(10.0, -(n - 4) * 2.54), role=ControlRole.GPIO))
        syms[name] = SchematicSymbol(name=name, description=desc, default_footprint_name=fp, pins=pins)

    _drv("DRV_DC", "Driver de motor DC", "SOIC-8", 8)
    _drv("DRV_PWM", "Driver PWM", "SOIC-8", 8)
    _drv("DRV_STEP", "Driver paso a paso", "SOIC-16", 16)

    def _two_pin(name, desc, fp, p1="1", p2="2", r1=ControlRole.UNSPECIFIED, r2=ControlRole.UNSPECIFIED):
        syms[name] = SchematicSymbol(name=name, description=desc, default_footprint_name=fp,
            pins=[Pin(number="1", name=p1, electrical_type=ElectricalType.PASSIVE, position=Point2D(0.0, 0.0), role=r1),
                  Pin(number="2", name=p2, electrical_type=ElectricalType.PASSIVE, position=Point2D(10.0, 0.0), role=r2)])

    _two_pin("Y", "Cristal", "Crystal_3225_SMD", "XTAL", "XTAL", ControlRole.GPIO, ControlRole.GPIO)
    _two_pin("L", "Inductor", "Inductor_SMD")
    _two_pin("SW", "Switch / Pulsador", "SW_Push_6mm", "A", "B", ControlRole.GPIO, ControlRole.GPIO)
    _two_pin("DSCH", "Diodo Schottky", "D_0805", "A", "K", ControlRole.PWR, ControlRole.PWR)
    _two_pin("DZ", "Diodo Zener", "SOD-123", "A", "K", ControlRole.PWR, ControlRole.PWR)
    _two_pin("MTR", "Motor DC", "Motor_DC_2P", "M+", "M-", ControlRole.PWR, ControlRole.PWR)
    syms["OPAMP"] = SchematicSymbol(name="OPAMP",
        description="Amplificador operacional",
        default_footprint_name="SOIC-8",
        pins=[Pin(number="1", name="OUT", electrical_type=ElectricalType.OUTPUT, position=Point2D(10.0, -2.54), role=ControlRole.ADC),
              Pin(number="2", name="IN-", electrical_type=ElectricalType.INPUT, position=Point2D(0.0, -2.54), role=ControlRole.ADC),
              Pin(number="3", name="IN+", electrical_type=ElectricalType.INPUT, position=Point2D(0.0, -5.08), role=ControlRole.ADC),
              Pin(number="4", name="V-", electrical_type=ElectricalType.POWER, position=Point2D(0.0, -10.16), role=ControlRole.PWR),
              Pin(number="5", name="V+", electrical_type=ElectricalType.POWER, position=Point2D(10.0, -10.16), role=ControlRole.PWR),
              Pin(number="6", name="NC", electrical_type=ElectricalType.UNSPECIFIED, position=Point2D(10.0, -5.08)),
              Pin(number="7", name="NC", electrical_type=ElectricalType.UNSPECIFIED, position=Point2D(10.0, -7.62)),
              Pin(number="8", name="NC", electrical_type=ElectricalType.UNSPECIFIED, position=Point2D(10.0, -12.7))])
    syms["COMP"] = SchematicSymbol(name="COMP",
        description="Comparador",
        default_footprint_name="SOIC-8",
        pins=[Pin(number="1", name="OUT", electrical_type=ElectricalType.OUTPUT, position=Point2D(10.0, -2.54), role=ControlRole.ADC),
              Pin(number="2", name="IN-", electrical_type=ElectricalType.INPUT, position=Point2D(0.0, -2.54), role=ControlRole.ADC),
              Pin(number="3", name="IN+", electrical_type=ElectricalType.INPUT, position=Point2D(0.0, -5.08), role=ControlRole.ADC),
              Pin(number="4", name="V-", electrical_type=ElectricalType.POWER, position=Point2D(0.0, -10.16), role=ControlRole.PWR),
              Pin(number="5", name="V+", electrical_type=ElectricalType.POWER, position=Point2D(10.0, -10.16), role=ControlRole.PWR),
              Pin(number="6", name="NC", electrical_type=ElectricalType.UNSPECIFIED, position=Point2D(10.0, -5.08)),
              Pin(number="7", name="NC", electrical_type=ElectricalType.UNSPECIFIED, position=Point2D(10.0, -7.62)),
              Pin(number="8", name="NC", electrical_type=ElectricalType.UNSPECIFIED, position=Point2D(10.0, -12.7))])
    syms["ENC_BLOCK"] = SchematicSymbol(name="ENC_BLOCK",
        description="Encoder incremental",
        default_footprint_name="Encoder_5P",
        pins=[Pin(number="1", name="VCC", electrical_type=ElectricalType.POWER, position=Point2D(0.0, 0.0), role=ControlRole.PWR),
              Pin(number="2", name="GND", electrical_type=ElectricalType.POWER, position=Point2D(0.0, -2.54), role=ControlRole.PWR),
              Pin(number="3", name="A", electrical_type=ElectricalType.INPUT, position=Point2D(10.0, 0.0), role=ControlRole.ENC),
              Pin(number="4", name="B", electrical_type=ElectricalType.INPUT, position=Point2D(10.0, -2.54), role=ControlRole.ENC),
              Pin(number="5", name="Z", electrical_type=ElectricalType.INPUT, position=Point2D(10.0, -5.08), role=ControlRole.ENC)])
    _conn("J_GEN", "Conector genérico", "PinHeader_1x05",
          [("1", ElectricalType.BIDIRECTIONAL, ControlRole.GPIO), ("2", ElectricalType.BIDIRECTIONAL, ControlRole.GPIO),
           ("3", ElectricalType.BIDIRECTIONAL, ControlRole.GPIO), ("4", ElectricalType.BIDIRECTIONAL, ControlRole.GPIO),
           ("5", ElectricalType.BIDIRECTIONAL, ControlRole.GPIO)])
    _conn("J_TERM", "Bornera", "PinHeader_1x02",
          [("L", ElectricalType.PASSIVE, ControlRole.PWR), ("N", ElectricalType.PASSIVE, ControlRole.PWR)])

    # --- Completitud nodo Klin (debug/potencia/comunicaciones/analogico) ---
    _two_pin("FUSE", "Fusible", "Fuse_1206", "1", "2", ControlRole.PWR, ControlRole.PWR)
    _two_pin("SW_RESET", "Switch / Pulsador de reset", "SW_Push_6mm", "RESET", "GND", ControlRole.GPIO, ControlRole.PWR)
    _two_pin("SW_USER", "Switch / Pulsador de usuario", "SW_Push_6mm", "USER", "GND", ControlRole.GPIO, ControlRole.PWR)
    _conn("SWD", "Conector SWD", "PinHeader_1x04",
          [("VTREF", PWR, ControlRole.PWR),
           ("SWDIO", ElectricalType.BIDIRECTIONAL, ControlRole.BUS),
           ("SWCLK", ElectricalType.INPUT, ControlRole.BUS),
           ("GND", PWR, ControlRole.PWR)])
    _conn("J_RS485", "Conector RS-485", "PinHeader_1x04",
          [("VCC", PWR, ControlRole.PWR), ("GND", PWR, ControlRole.PWR),
           ("A", ElectricalType.BIDIRECTIONAL, ControlRole.BUS),
           ("B", ElectricalType.BIDIRECTIONAL, ControlRole.BUS)])
    _conn("J_ANALOG", "Conector analógico", "PinHeader_1x05",
          [("VCC", PWR, ControlRole.PWR), ("GND", PWR, ControlRole.PWR),
           ("AIN1", ElectricalType.OUTPUT, ControlRole.ADC),
           ("AIN2", ElectricalType.OUTPUT, ControlRole.ADC),
           ("SIG", ElectricalType.INPUT, ControlRole.GPIO)])
    OUT = ElectricalType.OUTPUT
    INP = ElectricalType.INPUT
    BID = ElectricalType.BIDIRECTIONAL
    syms["X485"] = SchematicSymbol(name="X485",
        description="Transceptor RS-485",
        default_footprint_name="SOIC-8",
        pins=[Pin(number="1", name="RO", electrical_type=OUT, position=Point2D(0.0, 0.0), role=ControlRole.BUS),
              Pin(number="2", name="RE#", electrical_type=INP, position=Point2D(0.0, -2.54), role=ControlRole.BUS),
              Pin(number="3", name="DE", electrical_type=INP, position=Point2D(0.0, -5.08), role=ControlRole.BUS),
              Pin(number="4", name="DI", electrical_type=INP, position=Point2D(0.0, -7.62), role=ControlRole.BUS),
              Pin(number="5", name="GND", electrical_type=PWR, position=Point2D(10.0, -7.62), role=ControlRole.PWR),
              Pin(number="6", name="A", electrical_type=BID, position=Point2D(10.0, -5.08), role=ControlRole.BUS),
              Pin(number="7", name="B", electrical_type=BID, position=Point2D(10.0, -2.54), role=ControlRole.BUS),
              Pin(number="8", name="VCC", electrical_type=PWR, position=Point2D(10.0, 0.0), role=ControlRole.PWR)])
    syms["CAN_XCVR"] = SchematicSymbol(name="CAN_XCVR",
        description="Transceptor CAN",
        default_footprint_name="SOIC-8",
        pins=[Pin(number="1", name="TXD", electrical_type=INP, position=Point2D(0.0, 0.0), role=ControlRole.BUS),
              Pin(number="2", name="GND", electrical_type=PWR, position=Point2D(0.0, -2.54), role=ControlRole.PWR),
              Pin(number="3", name="VCC", electrical_type=PWR, position=Point2D(0.0, -5.08), role=ControlRole.PWR),
              Pin(number="4", name="RXD", electrical_type=OUT, position=Point2D(0.0, -7.62), role=ControlRole.BUS),
              Pin(number="5", name="VREF", electrical_type=ElectricalType.PASSIVE, position=Point2D(10.0, -7.62), role=ControlRole.BUS),
              Pin(number="6", name="CAN_L", electrical_type=BID, position=Point2D(10.0, -5.08), role=ControlRole.BUS),
              Pin(number="7", name="CAN_H", electrical_type=BID, position=Point2D(10.0, -2.54), role=ControlRole.BUS),
              Pin(number="8", name="NC", electrical_type=ElectricalType.UNSPECIFIED, position=Point2D(10.0, 0.0))])
    syms["USB_UART"] = SchematicSymbol(name="USB_UART",
        description="Puente USB-UART",
        default_footprint_name="SOIC-8",
        pins=[Pin(number="1", name="GND", electrical_type=PWR, position=Point2D(0.0, 0.0), role=ControlRole.PWR),
              Pin(number="2", name="TXD", electrical_type=OUT, position=Point2D(0.0, -2.54), role=ControlRole.BUS),
              Pin(number="3", name="RXD", electrical_type=INP, position=Point2D(0.0, -5.08), role=ControlRole.BUS),
              Pin(number="4", name="DTR", electrical_type=OUT, position=Point2D(0.0, -7.62), role=ControlRole.GPIO),
              Pin(number="5", name="USB_DP", electrical_type=BID, position=Point2D(10.0, -7.62), role=ControlRole.BUS),
              Pin(number="6", name="USB_DM", electrical_type=BID, position=Point2D(10.0, -5.08), role=ControlRole.BUS),
              Pin(number="7", name="VCC", electrical_type=PWR, position=Point2D(10.0, -2.54), role=ControlRole.PWR),
              Pin(number="8", name="3V3", electrical_type=PWR, position=Point2D(10.0, 0.0), role=ControlRole.PWR)])
    syms["HBRIDGE"] = SchematicSymbol(name="HBRIDGE",
        description="Puente H de motor DC",
        default_footprint_name="SOIC-8",
        pins=[Pin(number="1", name="VM", electrical_type=PWR, position=Point2D(0.0, 0.0), role=ControlRole.PWR),
              Pin(number="2", name="GND", electrical_type=PWR, position=Point2D(0.0, -2.54), role=ControlRole.PWR),
              Pin(number="3", name="PWMA", electrical_type=INP, position=Point2D(0.0, -5.08), role=ControlRole.PWM),
              Pin(number="4", name="AIN1", electrical_type=INP, position=Point2D(0.0, -7.62), role=ControlRole.GPIO),
              Pin(number="5", name="AIN2", electrical_type=INP, position=Point2D(10.0, -7.62), role=ControlRole.GPIO),
              Pin(number="6", name="OUT1", electrical_type=OUT, position=Point2D(10.0, -5.08), role=ControlRole.PWR),
              Pin(number="7", name="OUT2", electrical_type=OUT, position=Point2D(10.0, -2.54), role=ControlRole.PWR),
              Pin(number="8", name="VCC", electrical_type=PWR, position=Point2D(10.0, 0.0), role=ControlRole.PWR)])

    return syms




def _normalize_search_text(text: object) -> str:
    """Normaliza texto de búsqueda: minúsculas y sin tildes."""
    decomposed = unicodedata.normalize("NFKD", str(text or ""))
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch)).lower()


class LibraryCatalog:
    """Catálogo determinista en memoria de símbolos esquemáticos y footprints."""

    def __init__(self) -> None:
        self._footprints: Dict[str, Footprint] = _create_base_footprints()
        self._symbols: Dict[str, SchematicSymbol] = _create_base_symbols()

    def get_symbol(self, name: str) -> SchematicSymbol:
        if not name or name not in self._symbols:
            raise KeyError(f"Símbolo esquemático '{name}' no encontrado en la biblioteca.")
        return self._symbols[name]

    def get_footprint(self, name: str) -> Footprint:
        if not name or name not in self._footprints:
            raise KeyError(f"Footprint '{name}' no encontrado en la biblioteca.")
        return self._footprints[name]

    def list_symbols(self) -> List[str]:
        return sorted(self._symbols.keys())

    def list_footprints(self) -> List[str]:
        return sorted(self._footprints.keys())

    # -- búsqueda / categorías / valores por defecto -----------------------------
    # Categoría por familia (prefijo) para filtrar el selector de la UI.
    _CATEGORIES: Dict[str, str] = {
        "R": "Pasivos", "C": "Pasivos", "LED": "Pasivos", "D": "Pasivos",
        "TVS": "Protección", "TP": "Test", "BUS": "Comunicaciones",
        "J": "Conectores", "J_PWR": "Conectores", "J_UART": "Comunicaciones",
        "J_I2C": "Comunicaciones", "J_SPI": "Comunicaciones",
        "J_CAN": "Comunicaciones", "J_ENC": "Conectores", "J_PWM": "Conectores",
        "MCU": "Control", "SENS": "Sensado", "SENS_ADC": "Sensado",
        "SENS_TEMP": "Sensado", "DRV": "Actuadores", "DRV_DC": "Actuadores",
        "DRV_PWM": "Actuadores", "DRV_STEP": "Actuadores",
        "REG": "Potencia", "LDO": "Potencia", "PWR": "Potencia",
        "Q": "Potencia", "MOSFET": "Potencia", "OPTO": "Potencia",
        "RLY": "Actuadores", "Y": "Pasivos", "L": "Pasivos", "SW": "General",
        "DSCH": "Pasivos", "DZ": "Protección", "MTR": "Actuadores",
        "OPAMP": "Control", "COMP": "Control", "ENC_BLOCK": "Sensado",
        "J_GEN": "Conectores", "J_TERM": "Conectores",
        "FUSE": "Protección", "SW_RESET": "Control", "SW_USER": "Control",
        "SWD": "Comunicaciones", "J_RS485": "Comunicaciones",
        "J_ANALOG": "Sensado", "X485": "Comunicaciones",
        "CAN_XCVR": "Comunicaciones", "USB_UART": "Comunicaciones",
        "HBRIDGE": "Actuadores",
    }
    _DEFAULT_VALUES: Dict[str, str] = {
        "R": "10k", "C": "100nF", "LED": "LED", "D": "1N5819", "TVS": "SMF5.0A",
        "Q": "2N7002", "MOSFET": "IRLZ44N", "OPTO": "PC817", "RLY": "SRD-05VDC",
        "REG": "LM2596", "LDO": "AMS1117-3.3", "PWR": "3V3", "MCU": "STM32G4",
        "SENS_ADC": "ADC", "SENS_TEMP": "DS18B20", "DRV_DC": "TB6612",
        "DRV_PWM": "PWM", "DRV_STEP": "A4988", "Y": "16MHz", "L": "10uH",
        "SW": "TACT", "DSCH": "1N5819", "DZ": "BZX84-C3V3", "MTR": "DC",
        "OPAMP": "LM358", "COMP": "LM393", "ENC_BLOCK": "ENC",
        "FUSE": "1A-1206", "SW_RESET": "TACT", "SW_USER": "TACT",
        "SWD": "HDR-1x04", "J_RS485": "HDR-1x04", "J_ANALOG": "HDR-1x05",
        "X485": "MAX485", "CAN_XCVR": "TJA1050", "USB_UART": "CP2102",
        "HBRIDGE": "TB6612FNG",
    }

    def symbol_category(self, name: str) -> str:
        if name in self._CATEGORIES:
            return self._CATEGORIES[name]
        # Familia por prefijo: DRV_STEP -> DRV, J_UART -> J, SENS_ADC -> SENS.
        for prefix in sorted(self._CATEGORIES, key=len, reverse=True):
            if name == prefix or name.startswith(prefix + "_"):
                return self._CATEGORIES[prefix]
        return "General"

    def list_categories(self) -> List[str]:
        cats = {self.symbol_category(n) for n in self._symbols}
        return sorted(cats)

    def search_symbols(self, text: str = "", *, category: Optional[str] = None,
                       role: Optional[object] = None) -> List[str]:
        """Busca símbolos por código, nombre legible, descripción, pin o rol."""
        q = _normalize_search_text((text or "").strip())
        role_val = getattr(role, "value", role)
        out: List[str] = []
        for name in self.list_symbols():
            sym = self._symbols[name]
            if category and category != "Todas" and \
                    self.symbol_category(name).lower() != category.strip().lower():
                continue
            if role_val and role_val != "UNSPECIFIED":
                if not any(getattr(p.role, "value", p.role) == role_val for p in sym.pins):
                    continue
            if q:
                hay = " ".join([name, sym.description, sym.default_footprint_name or "",
                                self.symbol_category(name),
                                " ".join(p.name for p in sym.pins)])
                hay = _normalize_search_text(hay)
                if q not in hay:
                    continue
            out.append(name)
        return out

    def default_value_for(self, symbol_name: str) -> str:
        return self._DEFAULT_VALUES.get(symbol_name, "")

    def add_symbol(self, symbol: SchematicSymbol) -> None:
        self._symbols[symbol.name] = symbol

    def add_footprint(self, footprint: Footprint) -> None:
        self._footprints[footprint.name] = footprint


_global_catalog = LibraryCatalog()


def get_symbol(name: str) -> SchematicSymbol:
    return _global_catalog.get_symbol(name)


def get_footprint(name: str) -> Footprint:
    return _global_catalog.get_footprint(name)


def list_symbols() -> List[str]:
    return _global_catalog.list_symbols()


def list_footprints() -> List[str]:
    return _global_catalog.list_footprints()


def search_symbols(text: str = "", *, category: Optional[str] = None,
                   role: Optional[object] = None) -> List[str]:
    return _global_catalog.search_symbols(text, category=category, role=role)


def list_symbol_categories() -> List[str]:
    return _global_catalog.list_categories()


def symbol_category(name: str) -> str:
    return _global_catalog.symbol_category(name)


def default_value_for(symbol_name: str) -> str:
    return _global_catalog.default_value_for(symbol_name)


def validate_component_footprint_compatibility(
    component: Component, footprint: Optional[Footprint] = None
) -> Tuple[bool, List[str]]:
    issues: List[str] = []
    fp_name = component.footprint_name
    if footprint is None:
        if not fp_name:
            raise ValueError(f"El componente '{component.ref}' no tiene ningún footprint asignado ('footprint_name').")
        try:
            footprint = get_footprint(fp_name)
        except KeyError as e:
            raise KeyError(f"Footprint '{fp_name}' requerido por el componente '{component.ref}' no existe en la biblioteca.") from e
    else:
        if fp_name and fp_name != footprint.name:
            issues.append(
                f"Advertencia/Discrepancia: El componente '{component.ref}' apunta a footprint '{fp_name}', "
                f"pero se validó con footprint '{footprint.name}'."
            )

    pin_count = len(component.pins)
    pad_count = len(footprint.pads)

    if pin_count != pad_count:
        raise ValueError(
            f"Desajuste crítico de cantidad entre pines del componente '{component.ref}' ({pin_count} pines) "
            f"y pads del footprint '{footprint.name}' ({pad_count} pads)."
        )

    pin_numbers = {pin.number for pin in component.pins}
    pad_numbers = {pad.number for pad in footprint.pads}

    missing_pads = pin_numbers - pad_numbers
    extra_pads = pad_numbers - pin_numbers

    if missing_pads or extra_pads:
        raise ValueError(
            f"Incompatibilidad en identificadores de pines/pads para el componente '{component.ref}' "
            f"(símbolo: '{component.symbol_name}', footprint: '{footprint.name}'). "
            f"Pines sin pad correspondiente: {sorted(missing_pads)}, Pads sin pin correspondiente: {sorted(extra_pads)}."
        )

    return True, issues


def instanciate_placed_footprint(component: Component, position: Point2D = Point2D(0.0, 0.0)) -> PlacedFootprint:
    if not component.footprint_name:
        raise ValueError(f"El componente '{component.ref}' no tiene footprint asignado para instanciar PlacedFootprint.")
    
    fp = get_footprint(component.footprint_name)
    validate_component_footprint_compatibility(component, fp)

    return PlacedFootprint(
        ref=component.ref,
        footprint=fp,
        position=position,
        rotation_deg=component.rotation_deg,
    )
