"""Pruebas unitarias para la biblioteca base de símbolos y footprints (MT-06)."""

from __future__ import annotations

import pytest

from klincad.core import (
    BoardLayer,
    Component,
    ControlRole,
    ElectricalType,
    Footprint,
    Pad,
    Pin,
    Point2D,
    SchematicSymbol,
    default_value_for,
    get_footprint,
    get_symbol,
    instanciate_placed_footprint,
    list_footprints,
    list_symbol_categories,
    list_symbols,
    search_symbols,
    symbol_category,
    validate_component_footprint_compatibility,
)


def test_catalog_listing_and_determinism():
    syms_1 = list_symbols()
    syms_2 = list_symbols()
    # Determinismo y orden alfabético
    assert syms_1 == syms_2
    assert syms_1 == sorted(syms_1)

    fps_1 = list_footprints()
    fps_2 = list_footprints()
    assert fps_1 == fps_2
    assert fps_1 == sorted(fps_1)

    # Verificar presencia de elementos clave mecatrónicos y KlinNode
    for expected_sym in ["R", "C", "LED", "J", "MCU", "SENS", "DRV", "BUS", "TP", "PWR"]:
        assert expected_sym in syms_1
        sym = get_symbol(expected_sym)
        assert isinstance(sym, SchematicSymbol)
        assert sym.name == expected_sym

    for expected_fp in ["R_0402", "R_0603", "R_0805", "SOT-23", "SOIC-8", "PinHeader_1x02", "PinHeader_1x04", "LQFP-32", "TP_Pad"]:
        assert expected_fp in fps_1
        fp = get_footprint(expected_fp)
        assert isinstance(fp, Footprint)
        assert fp.name == expected_fp


def test_mechatronics_symbols_present():
    # Cristal, inductor, Schottky/Zener, pulsador, opamp/comparador, motor/encoder,
    # bornera genérica: existen, con footprint válido y mapeo a PCB compatible.
    for name in ("Y", "L", "SW", "DSCH", "DZ", "OPAMP", "COMP", "MTR",
                 "ENC_BLOCK", "J_GEN", "J_TERM"):
        sym = get_symbol(name)
        assert sym.name == name
        assert sym.default_footprint_name
        fps = list_footprints()
        assert sym.default_footprint_name in fps
        # Cada pin esquemático tiene su pad en el footprint por defecto.
        fp = get_footprint(sym.default_footprint_name)
        pad_numbers = {p.number for p in fp.pads}
        assert {pin.number for pin in sym.pins} <= pad_numbers
        ok, errors = validate_component_footprint_compatibility(
            Component(ref="X1", symbol_name=name, footprint_name=sym.default_footprint_name,
                      pins=list(sym.pins)))
        assert ok and errors == []
    for fp_name in ("Crystal_3225_SMD", "Inductor_SMD", "SW_Push_6mm",
                    "Motor_DC_2P", "Encoder_5P", "PinHeader_1x05"):
        assert get_footprint(fp_name).pads
    # Roles de control útiles (encoder / GPIO) presentes donde corresponde.
    assert any(p.role is ControlRole.ENC for p in get_symbol("ENC_BLOCK").pins)
    assert symbol_category("OPAMP") == "Control"
    assert symbol_category("J_GEN") == "Conectores"


def test_nonexistent_symbol_and_footprint():
    with pytest.raises(KeyError, match="Símbolo esquemático 'NonExistent' no encontrado"):
        get_symbol("NonExistent")

    with pytest.raises(KeyError, match="Footprint 'NonExistentFP' no encontrado"):
        get_footprint("NonExistentFP")


def test_symbol_pin_roles_and_types():
    mcu_sym = get_symbol("MCU")
    assert len(mcu_sym.pins) == 32
    assert mcu_sym.default_footprint_name == "LQFP-32"

    # Verificar roles específicos de control KlinNode
    roles_found = {pin.role for pin in mcu_sym.pins}
    assert ControlRole.ADC in roles_found
    assert ControlRole.PWM in roles_found
    assert ControlRole.ENC in roles_found
    assert ControlRole.BUS in roles_found
    assert ControlRole.PWR in roles_found


def test_valid_component_footprint_compatibility():
    # Símbolo R (2 pines) y footprint R_0805 (2 pads)
    r_sym = get_symbol("R")
    comp = Component(
        ref="R1",
        symbol_name="R",
        value="10k",
        footprint_name="R_0805",
        pins=r_sym.pins,
    )

    is_valid, issues = validate_component_footprint_compatibility(comp)
    assert is_valid is True
    assert len(issues) == 0

    # Instanciación de PlacedFootprint
    placed = instanciate_placed_footprint(comp, Point2D(10.0, 20.0))
    assert placed.ref == "R1"
    assert placed.footprint.name == "R_0805"
    assert len(placed.footprint.pads) == 2


def test_validation_errors_missing_footprint():
    comp = Component(ref="R1", symbol_name="R", footprint_name="")
    with pytest.raises(ValueError, match="no tiene ningún footprint asignado"):
        validate_component_footprint_compatibility(comp)

    comp_bad_fp = Component(ref="R1", symbol_name="R", footprint_name="BadFP")
    with pytest.raises(KeyError, match="no existe en la biblioteca"):
        validate_component_footprint_compatibility(comp_bad_fp)


def test_validation_errors_pin_pad_mismatch_count():
    # Símbolo R tiene 2 pines, footprint LQFP-32 tiene 32 pads
    r_sym = get_symbol("R")
    comp = Component(
        ref="R1",
        symbol_name="R",
        footprint_name="LQFP-32",
        pins=r_sym.pins,
    )

    with pytest.raises(ValueError, match="Desajuste crítico de cantidad entre pines.*2 pines.*32 pads"):
        validate_component_footprint_compatibility(comp)


def test_validation_errors_pin_pad_identifier_mismatch():
    # Creamos un footprint con 2 pads con números "A" y "B" en lugar de "1" y "2"
    mismatched_fp = Footprint(
        name="MismatchFP",
        pads=[
            Pad(number="A", position=Point2D(0.0, 0.0), width_mm=1.0, height_mm=1.0),
            Pad(number="B", position=Point2D(1.0, 0.0), width_mm=1.0, height_mm=1.0),
        ],
    )

    r_sym = get_symbol("R")
    comp = Component(
        ref="R1",
        symbol_name="R",
        footprint_name="MismatchFP",
        pins=r_sym.pins,
    )

    with pytest.raises(ValueError, match="Incompatibilidad en identificadores de pines/pads"):
        validate_component_footprint_compatibility(comp, mismatched_fp)


def test_expanded_mechatronics_catalog_compatible():
    expected = ["REG", "LDO", "D", "TVS", "Q", "MOSFET", "OPTO", "RLY",
                "J_PWR", "J_UART", "J_I2C", "J_SPI", "J_CAN", "J_ENC", "J_PWM",
                "SENS_ADC", "SENS_TEMP", "DRV_DC", "DRV_PWM", "DRV_STEP"]
    syms = list_symbols()
    for name in expected:
        assert name in syms
        sym = get_symbol(name)
        comp = Component(ref="X1", symbol_name=name,
                         footprint_name=sym.default_footprint_name, pins=sym.pins)
        ok, _issues = validate_component_footprint_compatibility(comp)
        assert ok is True
    # Todo el catalogo debe ser pin<->pad compatible con su huella por defecto.
    for name in syms:
        sym = get_symbol(name)
        comp = Component(ref="X1", symbol_name=name,
                         footprint_name=sym.default_footprint_name, pins=sym.pins)
        ok, _ = validate_component_footprint_compatibility(comp)
        assert ok is True


def test_search_filter_and_default_values():
    assert "J_CAN" in search_symbols("can")
    assert "LDO" in search_symbols("ldo")
    assert set(search_symbols("", category="Comunicaciones")) >= {"J_UART", "J_I2C", "J_CAN"}
    assert "J_ENC" in search_symbols("", role="ENC")
    assert "J_ENC" in search_symbols("", role=ControlRole.ENC)
    assert symbol_category("LDO") == "Potencia"
    assert symbol_category("SENS_TEMP") == "Sensado"
    assert "Potencia" in list_symbol_categories()
    assert default_value_for("LDO")
    assert default_value_for("R") == "10k"
    # Busqueda por pin/rol en texto.
    assert search_symbols("ENC") or search_symbols("", role="ENC")


def test_search_accent_insensitive_readable_names():
    # Nombres legibles en español, buscables sin tildes ni mayúsculas.
    assert "Y" in search_symbols("cristal")
    assert "Y" in search_symbols("CRISTAL")
    assert "R" in search_symbols("resistencia")
    assert "C" in search_symbols("capacitor")
    assert "LED" in search_symbols("diodo emisor")
    assert "REG" in search_symbols("regulador")
    assert "LDO" in search_symbols("regulador ldo")
    assert "RLY" in search_symbols("rele")
    # Por nombre de pin y por código canónico.
    assert "Q" in search_symbols("transistor")
    assert "MOSFET" in search_symbols("mosfet")


def test_key_symbol_pins_standard():
    def names(sym):
        return {p.number: p.name for p in get_symbol(sym).pins}

    assert names("Q") == {"1": "B", "2": "E", "3": "C"}
    assert names("MOSFET") == {"1": "G", "2": "S", "3": "D"}
    for reg in ("REG", "LDO"):
        got = names(reg)
        assert got["1"] == "IN" and got["2"] == "GND" and got["4"] == "OUT", reg
    assert names("PWR") == {"1": "IN", "2": "GND", "3": "OUT"}
    # Relé: pin 5 es el contacto NC real (no NCc/ambiguo).
    assert names("RLY")["5"] == "NC"
    assert names("RLY")["4"] == "NO" and names("RLY")["3"] == "COM"
    # Opamp/comparador: entradas a la izquierda, salida y alimentacion ordenadas.
    for sym in ("OPAMP", "COMP"):
        got = names(sym)
        assert got["2"] == "IN-" and got["3"] == "IN+", sym
        assert got["1"] == "OUT" and got["4"] == "V-" and got["5"] == "V+", sym
        assert "OUT+" not in got.values(), sym
        pins = {p.number: p for p in get_symbol(sym).pins}
        assert pins["2"].position.x == 0.0 and pins["3"].position.x == 0.0
        assert pins["1"].position.x == 10.0
    # Cristal: pines XTAL/XTAL.
    assert [p.name for p in get_symbol("Y").pins] == ["XTAL", "XTAL"]
