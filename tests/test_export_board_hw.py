import json
import os
import re
import shutil
import subprocess

import pytest

from klincad.core.model import (
    Component,
    ControlRole,
    ElectricalType,
    NetLabel,
    Pin,
    Point2D,
    Project,
    Schematic,
)
from klincad.export.board_hw import (
    C99_RESERVED_KEYWORDS,
    build_c_identifier_map,
    export_board_hw,
    export_klinbench_bundle,
    generate_board_hw_h,
    generate_klinbench_manifest,
    sanitize_c_identifier,
)


_C_IDENT_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*\Z")


def _make_project_with_special_names() -> Project:
    """Proyecto KlinNode mínimo con nombres especiales y colisiones."""
    mcu = Component(
        ref="U 1",
        symbol_name="MCU",
        value="KLN-MCU-32",
        footprint_name="LQFP-32",
        position=Point2D(0.0, 0.0),
        pins=[
            Pin(number="1", name="VDD", electrical_type=ElectricalType.POWER,
                position=Point2D(0.0, 0.0), role=ControlRole.PWR),
            Pin(number="2", name="ADC_CH0", electrical_type=ElectricalType.INPUT,
                position=Point2D(0.0, -2.54), role=ControlRole.ADC),
            Pin(number="3", name="SDA", electrical_type=ElectricalType.BIDIRECTIONAL,
                position=Point2D(0.0, -5.08), role=ControlRole.BUS),
        ],
    )
    sensor = Component(
        ref="U_1",
        symbol_name="SENS",
        value="1k",
        footprint_name="SOIC-8",
        position=Point2D(20.0, -2.54),
        pins=[
            Pin(number="1", name="OUT", electrical_type=ElectricalType.OUTPUT,
                position=Point2D(-20.0, 0.0), role=ControlRole.ADC),
        ],
    )
    tp = Component(
        ref="TP1",
        symbol_name="TP",
        footprint_name="TP_Pad",
        position=Point2D(0.0, -5.08),
        pins=[
            Pin(number="1", name="TP", electrical_type=ElectricalType.PASSIVE,
                position=Point2D(0.0, 0.0), role=ControlRole.TEST),
        ],
    )
    driver = Component(
        ref="D-1",
        symbol_name="DRV",
        value="TB6612",
        footprint_name="SOIC-8",
        position=Point2D(10.0, -10.0),
        pins=[
            Pin(number="1", name="IN1", electrical_type=ElectricalType.INPUT,
                position=Point2D(0.0, 5.08), role=ControlRole.PWM),
        ],
    )

    lbl_sens = NetLabel(name="SENS OUT", position=Point2D(0.0, -2.54))
    lbl_bus = NetLabel(name="I2C-BUS", position=Point2D(0.0, -5.08))

    sch = Schematic(
        title="KlinNode Demo",
        components=[mcu, sensor, tp, driver],
        net_labels=[lbl_sens, lbl_bus],
    )
    return Project(name="KlinNode Demo Board!", schematic=sch, version="0.1.0")


def test_sanitize_c_identifier_special_characters():
    assert sanitize_c_identifier("SENS OUT") == "SENS_OUT"
    assert sanitize_c_identifier("3.3V") == "_3_3V"
    assert sanitize_c_identifier("I2C-BUS") == "I2C_BUS"
    assert sanitize_c_identifier("net.label@x") == "net_label_x"
    assert sanitize_c_identifier("") == "_id"
    assert sanitize_c_identifier("a") == "a"
    assert sanitize_c_identifier("_valid") == "_valid"
    assert _C_IDENT_RE.fullmatch(sanitize_c_identifier("1. probe")) is not None


def test_sanitize_c_identifier_keywords():
    for word in ("int", "char", "static", "return"):
        assert sanitize_c_identifier(word) == word + "_"
    assert sanitize_c_identifier("NULL") == "NULL_"
    for value in ("int", "NULL"):
        sanitized = sanitize_c_identifier(value)
        assert _C_IDENT_RE.fullmatch(sanitized)
        assert sanitized not in C99_RESERVED_KEYWORDS


def test_build_c_identifier_map_collision_resolution():
    names = ["a-b", "a b", "a_b"]
    mapping = build_c_identifier_map(names)

    assert mapping["a b"] == "a_b"
    assert mapping["a-b"] == "a_b_2"
    assert mapping["a_b"] == "a_b_3"

    values = list(mapping.values())
    assert len(set(values)) == len(values)
    for ident in values:
        assert _C_IDENT_RE.fullmatch(ident)


def test_build_c_identifier_map_is_deterministic():
    names = ["R 1", "R-1", "R_1", "U1", "123"]
    first = build_c_identifier_map(names)
    second = build_c_identifier_map(list(reversed(names)))
    assert first == second


def test_generate_board_hw_h_deterministic():
    project = _make_project_with_special_names()
    first = generate_board_hw_h(project)
    second = generate_board_hw_h(project)
    assert first == second
    assert first.encode("utf-8") == second.encode("utf-8")


def test_board_hw_h_required_headers_and_guards():
    content = generate_board_hw_h(_make_project_with_special_names())
    assert "#ifndef KLINCAD_BOARD_H" in content
    assert "#define KLINCAD_BOARD_H" in content
    assert "#endif" in content
    assert "#include <stdint.h>" in content
    assert "#include <stddef.h>" in content


def test_board_hw_h_contains_control_roles_and_structs():
    content = generate_board_hw_h(_make_project_with_special_names())

    for role in ControlRole:
        assert f"KLINCAD_HW_CONTROL_ROLE_{role.value}" in content

    for struct_name in (
        "klcad_hw_control_role_t",
        "klcad_hw_component_t",
        "klcad_hw_pin_t",
        "klcad_hw_net_t",
        "klcad_hw_test_point_t",
    ):
        assert struct_name in content

    for extern_name in (
        "klcad_hw_components",
        "klcad_hw_pins",
        "klcad_hw_nets",
        "klcad_hw_test_points",
        "klcad_hw_component_count",
        "klcad_hw_pin_count",
        "klcad_hw_net_count",
        "klcad_hw_test_point_count",
    ):
        assert extern_name in content

    # Helpers inline bounds-checked y indices deterministas sanitizados.
    assert "klcad_hw_get_component" in content
    assert "klcad_hw_get_pin" in content
    assert "klcad_hw_get_net" in content
    assert "KLINCAD_COMP_IDX_" in content
    assert "KLINCAD_NET_IDX_" in content
    assert "KLINCAD_PIN_IDX_" in content


def test_generate_klinbench_manifest_deterministic_and_sorted():
    project = _make_project_with_special_names()
    first = generate_klinbench_manifest(project)
    second = generate_klinbench_manifest(project)
    assert first == second

    data = json.loads(first)

    net_names = [net["name"] for net in data["nets"]]
    assert net_names == sorted(net_names)

    assert data["control_roles"]["supported"] == [r.value for r in ControlRole]

    assert data["project"]["name"] == "KlinNode Demo Board!"
    assert data["project"]["version"] == "0.1.0"

    assert "SENS OUT" in net_names
    assert "I2C-BUS" in net_names

    reloaded = json.loads(first)
    assert json.dumps(reloaded, sort_keys=True, indent=2, ensure_ascii=False) + "\n" == first


def test_manifest_and_header_use_sanitized_identifiers():
    project = _make_project_with_special_names()
    header = generate_board_hw_h(project)
    identifiers = re.findall(r"KLINCAD_HW_CONTROL_ROLE_\w+", header)
    assert identifiers
    for ident in identifiers:
        assert _C_IDENT_RE.fullmatch(ident)


def test_type_validation_errors():
    with pytest.raises(TypeError):
        generate_board_hw_h("no es un proyecto")  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        generate_board_hw_h(_make_project_with_special_names(), netlist="mal")  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        generate_klinbench_manifest(None)  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        sanitize_c_identifier(123)  # type: ignore[arg-type]


def test_export_writes_files(tmp_path):
    project = _make_project_with_special_names()

    header_path = tmp_path / "board_hw.h"
    content = export_board_hw(project, str(header_path))
    assert header_path.read_text(encoding="utf-8") == content
    assert "#ifndef KLINCAD_BOARD_H" in content

    board_path_str, manifest_path_str = export_klinbench_bundle(project, str(tmp_path / "bundle"))
    assert os.path.isfile(board_path_str)
    assert os.path.isfile(manifest_path_str)
    with open(manifest_path_str, "r", encoding="utf-8") as fh:
        data = json.load(fh)
    assert data["project"]["name"] == "KlinNode Demo Board!"


def _find_c_compiler():
    for candidate in ("gcc", "clang", "cc"):
        path = shutil.which(candidate)
        if path:
            return path


def test_c99_compilation_real(tmp_path):
    """Compila board_hw.h con -std=c99 -Wall -Wextra -Werror."""
    compiler = _find_c_compiler()
    if compiler is None:
        pytest.skip("No hay compilador C (gcc/clang/cc) disponible en el entorno")

    project = _make_project_with_special_names()
    header_text = generate_board_hw_h(project)

    header_path = tmp_path / "board_hw.h"
    header_path.write_text(header_text, encoding="utf-8")

    source_path = tmp_path / "test_board_hw.c"
    source_path.write_text(
        '#include "board_hw.h"\n'
        "\n"
        "int main(void) {\n"
        "    klcad_hw_control_role_t role = KLINCAD_HW_CONTROL_ROLE_ADC;\n"
        "    const klcad_hw_component_t *comp = &klcad_hw_components[0];\n"
        "    const klcad_hw_pin_t *pin = &klcad_hw_pins[0];\n"
        "    const klcad_hw_net_t *net = &klcad_hw_nets[0];\n"
        "    const klcad_hw_test_point_t *tp = &klcad_hw_test_points[0];\n"
        "    const char *proj_name = KLINCAD_PROJECT_NAME;\n"
        "    const char *proj_version = KLINCAD_PROJECT_VERSION;\n"
        "    (void)role;\n"
        "    (void)comp;\n"
        "    (void)pin;\n"
        "    (void)net;\n"
        "    (void)tp;\n"
        "    (void)proj_name;\n"
        "    (void)proj_version;\n"
        "    (void)klcad_hw_component_count;\n"
        "    (void)klcad_hw_pin_count;\n"
        "    (void)klcad_hw_net_count;\n"
        "    (void)klcad_hw_test_point_count;\n"
        "    (void)klcad_hw_get_component(0);\n"
        "    (void)klcad_hw_get_pin(0);\n"
        "    (void)klcad_hw_get_net(0);\n"
        "    (void)KLINCAD_COMP_IDX_U_1;\n"
        "    (void)KLINCAD_NET_IDX_SENS_OUT;\n"
        "    (void)KLINCAD_PIN_IDX_U_1_2;\n"
        "    return 0;\n"
        "}\n",
        encoding="utf-8",
    )

    result = subprocess.run(
        [
            compiler,
            "-std=c99",
            "-Wall",
            "-Wextra",
            "-Werror",
            "-fsyntax-only",
            str(source_path),
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        timeout=60,
        cwd=str(tmp_path),
    )
    assert result.returncode == 0, result.stdout

    return None
