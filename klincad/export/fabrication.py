"""Exportadores deterministas de salidas de fabricación PCB (capas y taladros)."""

from __future__ import annotations

import json
import math
import os
from typing import Any, Dict, List, Optional, Tuple

from klincad.core.model import BoardLayer, Point2D, Project

__all__ = [
    "generate_fabrication_summary",
    "generate_drill_report",
    "export_fabrication_summary",
    "export_drill_report",
    "export_fabrication_bundle",
    "generate_gerber",
    "generate_all_gerbers",
    "generate_excellon",
    "export_gerber_bundle",
    "export_excellon",
]


def generate_fabrication_summary(project: Project) -> Dict[str, Any]:
    if not isinstance(project, Project):
        raise TypeError(f"Project requerido, recibido: {type(project).__name__}")
    board = project.board
    if board is None:
        return {
            "generator": "klincad.export.fabrication (MT-08)",
            "project_name": project.name,
            "project_version": project.version,
            "board_defined": False,
            "layers": [],
            "dimensions_mm": {"width": 0.0, "height": 0.0},
            "statistics": {"placed_footprints": 0, "tracks": 0, "vias": 0, "copper_zones": 0},
        }

    std_layers = [
        BoardLayer.F_CU.value, BoardLayer.B_CU.value, BoardLayer.EDGE_CUTS.value,
        BoardLayer.F_SILKS.value, BoardLayer.B_SILKS.value, BoardLayer.F_MASK.value, BoardLayer.B_MASK.value,
    ]
    active = set(std_layers)
    for t in board.tracks:
        if t.layer: active.add(t.layer.value)
    for z in board.copper_zones:
        if z.layer: active.add(z.layer.value)
    for fp in board.footprints:
        if fp.layer: active.add(fp.layer.value)
        for pad in fp.footprint.pads:
            if pad.layer: active.add(pad.layer.value)
            if pad.drill_mm is not None: active.add(BoardLayer.THRU_HOLE.value)
    if board.vias:
        active.add(BoardLayer.THRU_HOLE.value)

    return {
        "generator": "klincad.export.fabrication (MT-08)",
        "project_name": project.name,
        "project_version": project.version,
        "board_defined": True,
        "board_type": "2-layer PCB",
        "dimensions_mm": {"width": round(board.width_mm, 6), "height": round(board.height_mm, 6)},
        "layers": sorted(active),
        "statistics": {
            "placed_footprints": len(board.footprints),
            "tracks": len(board.tracks),
            "vias": len(board.vias),
            "copper_zones": len(board.copper_zones),
        },
    }


def _rotated_pad_position(fp, pad) -> Point2D:
    """Posición absoluta del pad aplicando la rotación del footprint."""
    deg = float(getattr(fp, "rotation_deg", 0.0) or 0.0)
    x, y = float(pad.position.x), float(pad.position.y)
    if deg % 90.0 == 0.0:
        q = round(deg / 90.0) % 4
        rx, ry = [(x, y), (-y, x), (-x, -y), (y, -x)][q]
    else:
        rad = math.radians(deg)
        rx = x * math.cos(rad) - y * math.sin(rad)
        ry = x * math.sin(rad) + y * math.cos(rad)
    return Point2D(round(float(fp.position.x + rx), 9),
                   round(float(fp.position.y + ry), 9))


def _pos(p) -> Dict[str, float]:
    return {"x": round(float(p.x), 6), "y": round(float(p.y), 6)}


def generate_drill_report(project: Project) -> Dict[str, Any]:
    if not isinstance(project, Project):
        raise TypeError(f"Project requerido, recibido: {type(project).__name__}")
    board = project.board
    items: List[Dict[str, Any]] = []

    if board is not None:
        for idx, via in enumerate(board.vias):
            items.append({
                "source_type": "via",
                "identifier": f"Via_{idx+1}",
                "net_name": via.net_name or "",
                "drill_mm": round(via.drill_mm, 6),
                "diameter_mm": round(via.diameter_mm, 6),
                "position": {"x": round(via.position.x, 6), "y": round(via.position.y, 6)},
            })
        for fp in board.footprints:
            for pad in fp.footprint.pads:
                if pad.drill_mm is not None:
                    items.append({
                        "source_type": "pad",
                        "identifier": f"{fp.ref}.{pad.number}",
                        "net_name": "",
                        "drill_mm": round(pad.drill_mm, 6),
                        "diameter_mm": round(max(pad.width_mm, pad.height_mm), 6),
                        "position": _pos(_rotated_pad_position(fp, pad)),
                    })

    items.sort(key=lambda x: (x["drill_mm"], x["source_type"], x["identifier"], x["position"]["x"], x["position"]["y"]))

    summary_map: Dict[float, int] = {}
    for item in items:
        d = item["drill_mm"]
        summary_map[d] = summary_map.get(d, 0) + 1

    summary_table = [{"drill_mm": d, "count": summary_map[d]} for d in sorted(summary_map.keys())]

    return {
        "generator": "klincad.export.fabrication (MT-08)",
        "project_name": project.name,
        "project_version": project.version,
        "total_holes": len(items),
        "drill_summary_table": summary_table,
        "drill_holes": items,
    }


def export_fabrication_summary(project: Project, path: Optional[str] = None) -> str:
    data = generate_fabrication_summary(project)
    content = json.dumps(data, sort_keys=True, indent=2, ensure_ascii=False) + "\n"
    if path is not None:
        d = os.path.dirname(os.path.abspath(path))
        if d and not os.path.isdir(d): os.makedirs(d, exist_ok=True)
        with open(path, "w", encoding="utf-8", newline="\n") as fh: fh.write(content)
    return content


def export_drill_report(project: Project, path: Optional[str] = None) -> str:
    data = generate_drill_report(project)
    content = json.dumps(data, sort_keys=True, indent=2, ensure_ascii=False) + "\n"
    if path is not None:
        d = os.path.dirname(os.path.abspath(path))
        if d and not os.path.isdir(d): os.makedirs(d, exist_ok=True)
        with open(path, "w", encoding="utf-8", newline="\n") as fh: fh.write(content)
    return content


def _require_project(project: Project) -> None:
    if not isinstance(project, Project):
        raise TypeError(f"Project requerido, recibido: {type(project).__name__}")


def _mm(v: float) -> int:
    # Gerber/Excellon: enteros en 1/1000 mm (formato 4.3 con leading zero sup.).
    return int(round(float(v) * 1000))


def generate_gerber(project: Project, layer: str) -> str:
    """Gerber RS-274X mínimo determinista para una capa de cobre."""
    _require_project(project)
    if project.board is None:
        raise ValueError("Sin board: no hay PCB para generar Gerber")
    board = project.board
    lines = ["G04 Generated by KlinCAD*", "%FSLAX43Y43*%", "%MOMM*%", "%ADD10C,250*%"]
    apertures: Dict[int, float] = {10: 0.25}
    aperture_of: Dict[Tuple[float, float], int] = {}
    next_ap = 11

    def _ap_for(diam_mm: float) -> int:
        nonlocal next_ap
        key = (round(float(diam_mm), 3), round(float(diam_mm), 3))
        if key in aperture_of:
            return aperture_of[key]
        ap = next_ap; next_ap += 1
        aperture_of[key] = ap
        apertures[ap] = float(diam_mm)
        return ap

    objs = []  # (aperture, kind, payload)
    for t in sorted(board.tracks, key=lambda t: (t.start.x, t.start.y, t.end.x, t.end.y)):
        if t.layer.value == layer:
            objs.append((_ap_for(t.width_mm), "track", t))
    for fp in sorted(board.footprints, key=lambda f: f.ref):
        for pad in sorted(fp.footprint.pads, key=lambda p: p.number):
            on_layer = (pad.layer.value == layer) or (pad.layer.value == BoardLayer.THRU_HOLE.value)
            if on_layer:
                abs_p = _rotated_pad_position(fp, pad)
                objs.append((_ap_for(max(pad.width_mm, pad.height_mm)), "pad",
                             (abs_p.x, abs_p.y,
                              pad.width_mm, pad.height_mm)))
    for z in sorted(board.copper_zones, key=lambda z: (z.net_name, z.layer.value)):
        if z.layer.value == layer:
            objs.append((_ap_for(0.2), "zone", z))
    for ap in sorted(apertures):
        if ap != 10:
            lines.append(f"%ADD{ap}C,{_mm(apertures[ap])}*%")
    lines.append(f"G54D{10}*")
    cur_ap = 10
    for ap, kind, obj in objs:
        if ap != cur_ap:
            lines.append(f"G54D{ap}*"); cur_ap = ap
        if kind == "track":
            lines.append(f"X{_mm(obj.start.x)}Y{_mm(obj.start.y)}D02*")
            lines.append(f"X{_mm(obj.end.x)}Y{_mm(obj.end.y)}D01*")
        elif kind == "pad":
            x, y, _w, _h = obj
            lines.append(f"X{_mm(x)}Y{_mm(y)}D03*")
        else:  # zone: contorno como polilínea cerrada
            pts = obj.points
            lines.append(f"X{_mm(pts[0].x)}Y{_mm(pts[0].y)}D02*")
            for p in pts[1:]:
                lines.append(f"X{_mm(p.x)}Y{_mm(p.y)}D01*")
            lines.append(f"X{_mm(pts[0].x)}Y{_mm(pts[0].y)}D01*")
    lines += ["M02*", ""]
    return "\n".join(lines)


def generate_all_gerbers(project: Project) -> Dict[str, str]:
    """{'F_CU': gerber, 'B_CU': gerber} determinista y ordenado."""
    _require_project(project)
    return {layer: generate_gerber(project, layer) for layer in ("F_CU", "B_CU")}


def generate_excellon(project: Project) -> str:
    """Excellon (mm, 3 decimales) determinista desde ``generate_drill_report``."""
    _require_project(project)
    report = generate_drill_report(project)
    holes = report["drill_holes"]
    by_tool: Dict[float, List[Dict[str, Any]]] = {}
    for h in holes:
        by_tool.setdefault(float(h["drill_mm"]), []).append(h)
    lines = ["M48", "; Generated by KlinCAD", "METRIC"]
    for tool, diam in enumerate(sorted(by_tool), start=1):
        lines.append(f"T{tool}C{float(diam):.3f}")
    lines.append("%")
    lines.append("G90")
    for tool, diam in enumerate(sorted(by_tool), start=1):
        lines.append(f"T{tool}")
        for h in sorted(by_tool[diam], key=lambda h: (h["position"]["x"], h["position"]["y"], h["identifier"])):
            lines.append(f"X{h['position']['x']:.3f}Y{h['position']['y']:.3f}")
    lines += ["M30", ""]
    return "\n".join(lines)


def export_excellon(project: Project, path: str) -> str:
    content = generate_excellon(project)
    d = os.path.dirname(os.path.abspath(path))
    if d and not os.path.isdir(d):
        os.makedirs(d, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(content)
    return content


def export_gerber_bundle(project: Project, output_dir: str) -> List[str]:
    """Escribe F_CU.gtl, B_CU.gbl y drill excellon; devuelve rutas ordenadas."""
    _require_project(project)
    d = os.path.abspath(output_dir)
    if not os.path.isdir(d):
        os.makedirs(d, exist_ok=True)
    paths: List[str] = []
    names = {"F_CU": "board-F_CU.gtl", "B_CU": "board-B_CU.gbl"}
    for layer, fname in names.items():
        p = os.path.join(d, fname)
        with open(p, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(generate_gerber(project, layer))
        paths.append(p)
    drill_path = os.path.join(d, "board.drl")
    export_excellon(project, drill_path)
    paths.append(drill_path)
    return paths


def export_fabrication_bundle(project: Project, output_dir: str) -> Tuple[str, str]:
    d = os.path.abspath(output_dir)
    if not os.path.isdir(d): os.makedirs(d, exist_ok=True)
    sp = os.path.join(d, "fabrication_summary.json")
    dp = os.path.join(d, "drill_report.json")
    export_fabrication_summary(project, sp)
    export_drill_report(project, dp)
    return sp, dp
