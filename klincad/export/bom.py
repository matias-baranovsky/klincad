"""Exportadores deterministas de Lista de Materiales (BOM) en CSV y JSON.

Este módulo transforma el modelo canónico ``Project`` en una Lista de Materiales
agrupada y ordenada determinísticamente (por valor, footprint y símbolo), sin
dependencias de PySide6 ni IA.
"""

from __future__ import annotations

import csv
import io
import json
from typing import Any, Dict, List, Optional, Tuple

from klincad.core.model import Project

__all__ = [
    "generate_bom_rows",
    "export_bom_csv",
    "export_bom_json",
]


def generate_bom_rows(project: Project) -> List[Dict[str, Any]]:
    """Genera filas de BOM agrupadas y ordenadas de manera determinista a partir del proyecto.

    Agrupación: por (value, footprint_name, symbol_name).
    Cada fila contiene:
      - refs: lista ordenada de referencias (ej. ["R1", "R3"])
      - qty: cantidad de componentes en el grupo
      - value: valor del componente (str)
      - footprint: nombre del footprint (str o "")
      - symbol: nombre del símbolo (str)
    Las filas se ordenan de forma estable por (value, footprint, symbol).
    """
    if not isinstance(project, Project):
        raise TypeError(
            f"generate_bom_rows requiere una instancia de Project, "
            f"recibido: {type(project).__name__}"
        )

    # Agrupar por clave (value, footprint, symbol)
    groups: Dict[Tuple[str, str, str], List[str]] = {}

    for comp in project.schematic.components:
        val = comp.value or ""
        fp = comp.footprint_name or ""
        sym = comp.symbol_name or ""
        key = (val, fp, sym)
        if key not in groups:
            groups[key] = []
        groups[key].append(comp.ref)

    rows: List[Dict[str, Any]] = []
    # Ordenar grupos determinísticamente por key: (value, footprint, symbol)
    for key in sorted(groups.keys(), key=lambda k: (k[0], k[1], k[2])):
        val, fp, sym = key
        sorted_refs = sorted(groups[key])
        rows.append(
            {
                "references": sorted_refs,
                "refs_str": ", ".join(sorted_refs),
                "qty": len(sorted_refs),
                "value": val,
                "footprint": fp,
                "symbol": sym,
            }
        )

    return rows


def export_bom_csv(project: Project, path: Optional[str] = None) -> str:
    """Exporta la BOM en formato CSV (UTF-8, terminador de línea estándar \\n).

    Si ``path`` se proporciona, escribe el contenido en el archivo indicado.
    Devuelve la cadena CSV generada.
    """
    rows = generate_bom_rows(project)
    f = io.StringIO()
    writer = csv.writer(f, lineterminator="\n")
    # Cabecera estándar
    writer.writerow(["References", "Quantity", "Value", "Footprint", "Symbol"])
    for row in rows:
        writer.writerow(
            [
                row["refs_str"],
                str(row["qty"]),
                row["value"],
                row["footprint"],
                row["symbol"],
            ]
        )
    content = f.getvalue()

    if path is not None:
        import os
        directory = os.path.dirname(os.path.abspath(path))
        if directory and not os.path.isdir(directory):
            os.makedirs(directory, exist_ok=True)
        with open(path, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(content)

    return content


def export_bom_json(project: Project, path: Optional[str] = None) -> str:
    """Exporta la BOM en formato JSON ordenado (sort_keys=True, indent=2, salto de línea final).

    Si ``path`` se proporciona, escribe el contenido en el archivo indicado.
    Devuelve la cadena JSON generada.
    """
    rows = generate_bom_rows(project)
    data = {
        "generator": "klincad.export.bom (MT-08)",
        "project_name": project.name,
        "project_version": project.version,
        "total_components": len(project.schematic.components),
        "total_groups": len(rows),
        "bom_items": rows,
    }
    content = json.dumps(data, sort_keys=True, indent=2, ensure_ascii=False) + "\n"

    if path is not None:
        import os
        directory = os.path.dirname(os.path.abspath(path))
        if directory and not os.path.isdir(directory):
            os.makedirs(directory, exist_ok=True)
        with open(path, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(content)

    return content
