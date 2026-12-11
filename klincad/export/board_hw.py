"""Exportadores deterministas de cabecera de hardware (C99) y manifiesto KlinBench.

Este módulo transforma el modelo canonico ``Project`` (y su netlist
extraida de ``klincad.core.netlist``) en:

* Una cabecera C99 ``board_hw.h`` con guarda de inclusión,
  ``#include <stdint.h>`` / ``#include <stddef.h>``, el enumerado
  ``ControlRole``, y los structs/arrays ordenados determinísticamente que
describen componentes, pines, nets y roles de control relevantes para
el firmware y ``KlinBench``.
* Un manifiesto JSON ordenado (``sort_keys=True`` y listas ordenadas
  determinísticamente) para la integración con ``KlinBench``.

Todo el generador es 100 % determinista y sin dependencia de PySide6,
AI ni UI: los mismos datos de entrada producen siempre la misma cadena
de bytes de salida.
"""

from __future__ import annotations

import json
import os
import re
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

from klincad.core.model import ControlRole, Project
from klincad.core.netlist import Netlist, extract_netlist

__all__ = [
    "sanitize_c_identifier",
    "C99_RESERVED_KEYWORDS",
    "build_c_identifier_map",
    "generate_board_hw_h",
    "export_board_hw",
    "generate_klinbench_manifest",
    "export_klinbench_bundle",
]

# ---------------------------------------------------------------------------
# Palabras reservadas de C99 y macros comunes
# ---------------------------------------------------------------------------

_C99_KEYWORDS: Tuple[str, ...] = (
    "auto", "break", "case", "char", "const", "continue", "default",
    "do", "double", "else", "enum", "extern", "float", "for", "goto",
    "if", "inline", "int", "long", "register", "restrict", "return",
    "short", "signed", "sizeof", "static", "struct", "switch",
    "typedef", "union", "unsigned", "void", "volatile", "while",
    "_Bool", "_Complex", "_Imaginary", "_Generic", "_Static_assert",
    "_Alignas", "_Alignof", "_Noreturn", "_Thread_local", "_Pragma",
)

_C99_MACROS: Tuple[str, ...] = (
    "NULL", "TRUE", "FALSE", "BOOL", "EOF",
    "stdin", "stdout", "stderr",
    "INT8_MIN", "INT8_MAX", "UINT8_MAX",
    "INT16_MIN", "INT16_MAX", "UINT16_MAX",
    "INT32_MIN", "INT32_MAX", "UINT32_MAX",
    "INT64_MIN", "INT64_MAX", "UINT64_MAX",
    "INT_LEAST8_MIN", "INT_LEAST8_MAX", "UINT_LEAST8_MAX",
    "INT_LEAST16_MIN", "INT_LEAST16_MAX", "UINT_LEAST16_MAX",
    "INT_LEAST32_MIN", "INT_LEAST32_MAX", "UINT_LEAST32_MAX",
    "INT_LEAST64_MIN", "INT_LEAST64_MAX", "UINT_LEAST64_MAX",
    "INT_FAST8_MIN", "INT_FAST8_MAX", "UINT_FAST8_MAX",
    "INT_FAST16_MIN", "INT_FAST16_MAX", "UINT_FAST16_MAX",
    "INT_FAST32_MIN", "INT_FAST32_MAX", "UINT_FAST32_MAX",
    "INT_FAST64_MIN", "INT_FAST64_MAX", "UINT_FAST64_MAX",
    "INTPTR_MIN", "INTPTR_MAX", "UINTPTR_MAX",
    "INTMAX_MIN", "INTMAX_MAX", "UINTMAX_MAX",
    "PTRDIFF_MIN", "PTRDIFF_MAX", "SIZE_MAX",
    "WCHAR_MIN", "WCHAR_MAX", "WINT_MIN", "WINT_MAX",
    "SIG_ATOMIC_MIN", "SIG_ATOMIC_MAX",
)

_GENERATED_SYMBOLS: Tuple[str, ...] = (
    "KLINCAD_BOARD_H",
    "KLINCAD_PROJECT_NAME",
    "KLINCAD_PROJECT_VERSION",
    "KLINCAD_HW_CONTROL_ROLE_UNSPECIFIED",
    "KLINCAD_HW_CONTROL_ROLE_ADC",
    "KLINCAD_HW_CONTROL_ROLE_PWM",
    "KLINCAD_HW_CONTROL_ROLE_ENC",
    "KLINCAD_HW_CONTROL_ROLE_BUS",
    "KLINCAD_HW_CONTROL_ROLE_PWR",
    "KLINCAD_HW_CONTROL_ROLE_TEST",
    "KLINCAD_HW_CONTROL_ROLE_GPIO",
    "KLINCAD_HW_CONTROL_ROLE_NET_LABEL",
    "klcad_hw_control_role_t",
    "klcad_hw_pin_t",
    "klcad_hw_component_t",
    "klcad_hw_net_t",
    "klcad_hw_test_point_t",
    "klcad_hw_components",
    "klcad_hw_pins",
    "klcad_hw_nets",
    "klcad_hw_test_points",
    "klcad_hw_component_count",
    "klcad_hw_pin_count",
    "klcad_hw_net_count",
    "klcad_hw_test_point_count",
)

C99_RESERVED_KEYWORDS: Set[str] = set(_C99_KEYWORDS) | set(_C99_MACROS) | set(_GENERATED_SYMBOLS)


def sanitize_c_identifier(name: str) -> str:
    """Convierte ``name`` en un identificador C99 valido ``[A-Za-z_][A-Za-z0-9_]*``.

    Reglas deterministas:

    1. Cada caracter que no sea letra, digito o guion bajo se reemplaza por
       ``_``.
    2. Si el resultado empieza por digito, se antepone ``_``.
    3. Si el resultado queda vacio, se devuelve ``_id``.
    4. Si el resultado coincide con una palabra reservada de C99 o una macro
       comun (<stdint.h>/<stddef.h>/<stdbool.h>), se le agrega ``_``.

    Esta funcion es *sin estado*: no resuelve colisiones entre nombres
    distintos. Usa ``build_c_identifier_map`` para obtener un mapa libre de
    colisiones a partir de varios nombres originales.
    """
    if not isinstance(name, str):
        raise TypeError(f"sanitize_c_identifier requiere un str, recibido: {type(name).__name__}")

    sanitized = re.sub(r"[^A-Za-z0-9_]", "_", name)

    if not sanitized:
        sanitized = "_id"

    first = sanitized[0]
    if not (first.isalpha() or first == "_"):
        sanitized = "_" + sanitized

    if sanitized in C99_RESERVED_KEYWORDS:
        sanitized = sanitized + "_"

    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", sanitized):
        raise ValueError(f"No se pudo generar un identificador C99 valido para: {name!r}")

    return sanitized


def build_c_identifier_map(names: Sequence[str]) -> Dict[str, str]:
    """Convierte una lista de nombres originales en un mapa ``original -> id C99``.

    Garantiza que valores distintos no colisionen tras la sanitizacion:
    si dos nombres distintos dan el mismo identificador, se agrega un sufijo
    determinista ``_2``, ``_3``, ... en orden lexicografico del nombre
    original. El resultado es determinista y reproducible.
    """
    mapping: Dict[str, str] = {}
    used: Set[str] = set()

    for name in sorted(set(names)):
        base = sanitize_c_identifier(name)
        candidate = base
        counter = 2
        while candidate in used:
            candidate = f"{base}_{counter}"
            counter += 1
        used.add(candidate)
        mapping[name] = candidate

    return mapping


_C99_ROLES: List[Tuple[ControlRole, str]] = [
    (ControlRole.UNSPECIFIED, "KLINCAD_HW_CONTROL_ROLE_UNSPECIFIED"),
    (ControlRole.ADC, "KLINCAD_HW_CONTROL_ROLE_ADC"),
    (ControlRole.PWM, "KLINCAD_HW_CONTROL_ROLE_PWM"),
    (ControlRole.ENC, "KLINCAD_HW_CONTROL_ROLE_ENC"),
    (ControlRole.BUS, "KLINCAD_HW_CONTROL_ROLE_BUS"),
    (ControlRole.PWR, "KLINCAD_HW_CONTROL_ROLE_PWR"),
    (ControlRole.TEST, "KLINCAD_HW_CONTROL_ROLE_TEST"),
    (ControlRole.GPIO, "KLINCAD_HW_CONTROL_ROLE_GPIO"),
    (ControlRole.NET_LABEL, "KLINCAD_HW_CONTROL_ROLE_NET_LABEL"),
]


def _c_string_literal(value: str) -> str:
    escaped = value.replace("\\", "\\\\").replace('"', '\\"')
    escaped = escaped.replace("\n", "\\n").replace("\r", "\\r").replace("\t", "\\t")
    return '"' + escaped + '"'


_HEADER_GUARD = "KLINCAD_BOARD_H"


def _generate_board_hw_h_body(project: Project, netlist: Netlist) -> str:
    lines: List[str] = []

    project_name = project.name
    version = project.version

    component_refs = sorted({comp.ref for comp in project.schematic.components})
    net_names = sorted({net.name for net in netlist.nets})

    component_map = build_c_identifier_map(component_refs)
    pin_candidates: List[str] = []
    for net in netlist.nets:
        for pin in net.pins:
            pin_candidates.append(f"{pin.component_ref}.{pin.pin_id}")
    pin_map = build_c_identifier_map(pin_candidates)
    net_map = build_c_identifier_map(net_names)

    component_index_by_ref: Dict[str, int] = {
        ref: idx for idx, ref in enumerate(component_refs)
    }
    net_index_by_name: Dict[str, int] = {
        name: idx for idx, name in enumerate(net_names)
    }
    pin_index_by_key: Dict[Tuple[str, str], int] = {}
    for pin_key in pin_candidates:
        if "." in pin_key:
            ref_part, pin_part = pin_key.split(".", 1)
        else:
            ref_part, pin_part = pin_key, ""
        if (ref_part, pin_part) not in pin_index_by_key:
            pin_index_by_key[(ref_part, pin_part)] = len(pin_index_by_key)

    lines.append(f"/* Generado por KlinCAD (MT-07): no editar manualmente. */")
    lines.append(f"/* Proyecto: {project_name}  Version: {version} */")
    lines.append("")
    lines.append(f"#ifndef {_HEADER_GUARD}")
    lines.append(f"#define {_HEADER_GUARD}")
    lines.append("")
    lines.append("#include <stdint.h>")
    lines.append("#include <stddef.h>")
    lines.append("")
    lines.append("/* Roles de control semánticos del ecosistema KlinNode/KlinBench. */")
    lines.append("typedef enum {")
    for role, macro in _C99_ROLES:
        val = list(ControlRole.__members__.values()).index(role) + 1
        lines.append(f"    {macro} = {val}, /* {role.value} */")
    lines.append("} klcad_hw_control_role_t;")
    lines.append("")
    lines.append("/* Descriptor de un componente del esquematico. */")
    lines.append("typedef struct {")
    lines.append("    const char *id;       /* Identificador C99 del componente (sanitizado). */")
    lines.append("    const char *ref;      /* Referencia original del componente. */")
    lines.append("    const char *symbol;   /* Nombre del símbolo esquemático. */")
    lines.append("    const char *value;    /* Valor del componente. */")
    lines.append("    const char *footprint;/* Nombre del footprint asignado (puede ser NULL). */")
    lines.append("    uint8_t pin_count;    /* Cantidad de pines del componente. */")
    lines.append("} klcad_hw_component_t;")
    lines.append("")
    lines.append("/* Descriptor de un pin conectado (miembro de una net). */")
    lines.append("typedef struct {")
    lines.append("    const char *id;           /* Identificador C99 del pin (sanitizado). */")
    lines.append("    const char *ref;          /* Referencia 'componente.pin' original. */")
    lines.append("    const char *pin_name;     /* Nombre original del pin del símbolo. */")
    lines.append("    int8_t component_index;   /* Indice en klcad_hw_components[] (-1 si no hay). */")
    lines.append("    int8_t pin_index;         /* Indice del pin dentro del componente. */")
    lines.append("    klcad_hw_control_role_t role; /* Rol de control resuelto de la net. */")
    lines.append("} klcad_hw_pin_t;")
    lines.append("")
    lines.append("/* Descriptor de una red (nodo eléctrico) de la netlist. */")
    lines.append("typedef struct {")
    lines.append("    const char *id;         /* Identificador C99 del nombre de net (sanitizado). */")
    lines.append("    const char *name;       /* Nombre original de la net. */")
    lines.append("    uint8_t pin_count;      /* Cantidad de pines conectados a la red. */")
    lines.append("    klcad_hw_control_role_t role; /* Rol de control resuelto de la red. */")
    lines.append("} klcad_hw_net_t;")
    lines.append("")
    lines.append("/* Punto de prueba / conexion de prueba para KlinBench. */")
    lines.append("typedef struct {")
    lines.append("    const char *id;           /* Identificador C99 del punto de prueba. */")
    lines.append("    const char *net_id;       /* Identificador C99 de la red asociada. */")
    lines.append("    const char *net_name;     /* Nombre original de la red asociada (NULL). */")
    lines.append("    const char *component_ref;/* Componente al que pertenece (NULL). */")
    lines.append("    const char *pin_id;       /* Pin del componente (NULL). */")
    lines.append("} klcad_hw_test_point_t;")
    lines.append("")
    lines.append("/* Arrays de datos de hardware (definidos en board_hw.c). */")
    lines.append("extern const klcad_hw_component_t klcad_hw_components[];")
    lines.append("extern const klcad_hw_pin_t klcad_hw_pins[];")
    lines.append("extern const klcad_hw_net_t klcad_hw_nets[];")
    lines.append("extern const klcad_hw_test_point_t klcad_hw_test_points[];")
    lines.append("extern const int klcad_hw_component_count;")
    lines.append("extern const int klcad_hw_pin_count;")
    lines.append("extern const int klcad_hw_net_count;")
    lines.append("extern const int klcad_hw_test_point_count;")
    lines.append("")
    lines.append("#ifndef KLINCAD_HW_IMPLEMENTATION")
    lines.append("static inline const klcad_hw_component_t *klcad_hw_get_component(int component_index)")
    lines.append("{")
    lines.append("    return (component_index >= 0 && component_index < klcad_hw_component_count)")
    lines.append("        ? &klcad_hw_components[component_index]")
    lines.append("        : NULL;")
    lines.append("}")
    lines.append("")
    lines.append("static inline const klcad_hw_pin_t *klcad_hw_get_pin(int pin_index)")
    lines.append("{")
    lines.append("    return (pin_index >= 0 && pin_index < klcad_hw_pin_count)")
    lines.append("        ? &klcad_hw_pins[pin_index]")
    lines.append("        : NULL;")
    lines.append("}")
    lines.append("")
    lines.append("static inline const klcad_hw_net_t *klcad_hw_get_net(int net_index)")
    lines.append("{")
    lines.append("    return (net_index >= 0 && net_index < klcad_hw_net_count)")
    lines.append("        ? &klcad_hw_nets[net_index]")
    lines.append("        : NULL;")
    lines.append("}")
    lines.append("")
    lines.append("#endif /* KLINCAD_HW_IMPLEMENTATION */")
    lines.append("")
    lines.append("#define KLINCAD_PROJECT_NAME " + _c_string_literal(project_name))
    lines.append("#define KLINCAD_PROJECT_VERSION " + _c_string_literal(version))
    lines.append("")

    if component_refs:
        lines.append("/* Indices deterministas de componentes (en klcad_hw_components[]). */")
        for ref in component_refs:
            lines.append(
                "#define KLINCAD_COMP_IDX_" + component_map[ref] + " " + str(component_index_by_ref[ref])
            )
        lines.append("")
    if net_names:
        lines.append("/* Indices deterministas de nets (en klcad_hw_nets[]). */")
        for name in net_names:
            lines.append(
                "#define KLINCAD_NET_IDX_" + net_map[name] + " " + str(net_index_by_name[name])
            )
        lines.append("")
    if pin_candidates:
        lines.append("/* Indices deterministas de pines conectados (en klcad_hw_pins[]). */")
        for pin_key in sorted(set(pin_candidates)):
            if "." in pin_key:
                ref_part, pin_part = pin_key.split(".", 1)
            else:
                ref_part, pin_part = pin_key, ""
            lines.append(
                "#define KLINCAD_PIN_IDX_" + pin_map[pin_key] + " " + str(pin_index_by_key[(ref_part, pin_part)])
            )
        lines.append("")

    lines.append("#endif /* KLINCAD_BOARD_H */")
    lines.append("")
    return "\n".join(lines)


def generate_board_hw_h(project: Project, netlist: Optional[Netlist] = None) -> str:
    if not isinstance(project, Project):
        raise TypeError(
            f"generate_board_hw_h requiere una instancia de Project, "
            f"recibido: {type(project).__name__}"
        )
    if netlist is None:
        netlist = extract_netlist(project.schematic)
    elif not isinstance(netlist, Netlist):
        raise TypeError(
            f"netlist debe ser una instancia de Netlist o None, "
            f"recibido: {type(netlist).__name__}"
        )
    return _generate_board_hw_h_body(project, netlist)


def export_board_hw(project: Project, path: str, netlist: Optional[Netlist] = None) -> str:
    content = generate_board_hw_h(project, netlist)
    directory = os.path.dirname(os.path.abspath(path))
    if directory and not os.path.isdir(directory):
        os.makedirs(directory, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(content)
    return content


def _build_manifest_data(project: Project, netlist: Netlist) -> Dict[str, Any]:
    # Una sola ordenacion (antes: get_ordered_nets() x3 por manifiesto).
    ordered_nets = netlist.get_ordered_nets()
    nets_out: List[Dict[str, Any]] = []
    for net in ordered_nets:
        pins_out: List[Dict[str, Any]] = []
        for pin in net.pins:
            pins_out.append(
                {
                    "component_ref": pin.component_ref,
                    "pin_id": pin.pin_id,
                    "pin_name": pin.pin_name,
                    "position": {
                        "x": round(pin.absolute_position.x, 6),
                        "y": round(pin.absolute_position.y, 6),
                    },
                }
            )
        nets_out.append(
            {
                "name": net.name,
                "is_anonymous": net.is_anonymous,
                "role": net.resolved_role.value,
                "pins": pins_out,
            }
        )

    test_points_out: List[Dict[str, Any]] = []
    test_set: Set[Tuple[str, str]] = set()
    for net in ordered_nets:
        if net.resolved_role == ControlRole.TEST:
            for pin in net.pins:
                key = (pin.component_ref, pin.pin_id)
                if key in test_set:
                    continue
                test_set.add(key)
                test_points_out.append(
                    {
                        "component_ref": pin.component_ref,
                        "pin_id": pin.pin_id,
                        "pin_name": pin.pin_name,
                        "net_name": net.name,
                        "net_role": net.resolved_role.value,
                    }
                )

    present_roles: Set[str] = set()
    for net in ordered_nets:
        if net.resolved_role != ControlRole.UNSPECIFIED:
            present_roles.add(net.resolved_role.value)
    for comp in project.schematic.components:
        for pin in comp.pins:
            if pin.role != ControlRole.UNSPECIFIED:
                present_roles.add(pin.role.value)

    board_meta: Dict[str, Any] = {}
    if project.board is not None:
        board_meta = {
            "width_mm": round(project.board.width_mm, 6),
            "height_mm": round(project.board.height_mm, 6),
            "footprints": [
                {
                    "ref": fp.ref,
                    "footprint": fp.footprint.name,
                    "position": {
                        "x": round(fp.position.x, 6),
                        "y": round(fp.position.y, 6),
                    },
                    "rotation_deg": round(fp.rotation_deg, 6),
                    "layer": fp.layer.value,
                }
                for fp in project.board.footprints
            ],
            "tracks": len(project.board.tracks),
            "vias": len(project.board.vias),
            "copper_zones": len(project.board.copper_zones),
        }

    schematic_meta: Dict[str, Any] = {
        "title": project.schematic.title,
        "components": len(project.schematic.components),
        "wires": len(project.schematic.wires),
        "net_labels": len(project.schematic.net_labels),
    }

    r = project.design_rules
    manifest: Dict[str, Any] = {
        "generator": "klincad.export.board_hw (MT-07)",
        "design_rules": {
            "min_clearance_mm": float(r.min_clearance_mm),
            "min_track_width_mm": float(r.min_track_width_mm),
            "min_via_diameter_mm": float(r.min_via_diameter_mm),
            "min_via_drill_mm": float(r.min_via_drill_mm),
            "copper_layers": int(r.copper_layers),
        },
        "project": {
            "name": project.name,
            "version": project.version,
            "schematic": schematic_meta,
            "board": board_meta if project.board is not None else None,
        },
        "nets": nets_out,
        "control_roles": {
            "present": sorted(present_roles),
            "supported": [role.value for role in ControlRole],
        },
        "test_points": test_points_out,
        "connections": {
            "net_count": len(nets_out),
            "pin_count": sum(len(net["pins"]) for net in nets_out),
        },
    }
    return manifest


def generate_klinbench_manifest(project: Project, netlist: Optional[Netlist] = None) -> str:
    if not isinstance(project, Project):
        raise TypeError(
            f"generate_klinbench_manifest requiere una instancia de Project, "
            f"recibido: {type(project).__name__}"
        )
    if netlist is None:
        netlist = extract_netlist(project.schematic)
    elif not isinstance(netlist, Netlist):
        raise TypeError(
            f"netlist debe ser una instancia de Netlist o None, "
            f"recibido: {type(netlist).__name__}"
        )
    data = _build_manifest_data(project, netlist)
    return json.dumps(data, sort_keys=True, indent=2, ensure_ascii=False) + "\n"


def export_klinbench_bundle(
    project: Project,
    output_dir: str,
    netlist: Optional[Netlist] = None,
) -> Tuple[str, str]:
    directory = os.path.abspath(output_dir)
    if not os.path.isdir(directory):
        os.makedirs(directory, exist_ok=True)

    board_path = os.path.join(directory, "board_hw.h")
    manifest_path = os.path.join(directory, "klinbench_manifest.json")

    export_board_hw(project, board_path, netlist)
    manifest_text = generate_klinbench_manifest(project, netlist)
    with open(manifest_path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(manifest_text)

    return board_path, manifest_path


