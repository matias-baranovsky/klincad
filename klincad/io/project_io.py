from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Optional, Union

from klincad.core.model import (
    BoardLayer,
    Component,
    ControlRole,
    CopperZone,
    DesignRules,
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


def _point_to_dict(p: Point2D) -> Dict[str, float]:
    return {"x": float(p.x), "y": float(p.y)}


def _dict_to_point(d: Dict[str, Any]) -> Point2D:
    return Point2D(x=float(d["x"]), y=float(d["y"]))


def _pad_to_dict(pad: Pad) -> Dict[str, Any]:
    return {
        "drill_mm": pad.drill_mm,
        "height_mm": float(pad.height_mm),
        "layer": pad.layer.value,
        "number": str(pad.number),
        "position": _point_to_dict(pad.position),
        "width_mm": float(pad.width_mm),
    }


def _dict_to_pad(d: Dict[str, Any]) -> Pad:
    drill = d.get("drill_mm")
    return Pad(
        number=str(d["number"]),
        position=_dict_to_point(d["position"]),
        width_mm=float(d["width_mm"]),
        height_mm=float(d["height_mm"]),
        layer=BoardLayer(d.get("layer", BoardLayer.F_CU.value)),
        drill_mm=float(drill) if drill is not None else None,
    )


def _footprint_to_dict(fp: Footprint) -> Dict[str, Any]:
    sorted_pads = sorted([_pad_to_dict(p) for p in fp.pads], key=lambda x: str(x["number"]))
    return {
        "description": str(fp.description),
        "name": str(fp.name),
        "pads": sorted_pads,
    }


def _dict_to_footprint(d: Dict[str, Any]) -> Footprint:
    pads = [_dict_to_pad(p) for p in d.get("pads", [])]
    return Footprint(
        name=str(d["name"]),
        description=str(d.get("description", "")),
        pads=pads,
    )


def _pin_to_dict(pin: Pin) -> Dict[str, Any]:
    return {
        "electrical_type": pin.electrical_type.value,
        "name": str(pin.name),
        "number": str(pin.number),
        "position": _point_to_dict(pin.position),
        "role": pin.role.value,
    }


def _dict_to_pin(d: Dict[str, Any]) -> Pin:
    return Pin(
        number=str(d["number"]),
        name=str(d["name"]),
        electrical_type=ElectricalType(d.get("electrical_type", ElectricalType.UNSPECIFIED.value)),
        position=_dict_to_point(d["position"]),
        role=ControlRole(d.get("role", ControlRole.UNSPECIFIED.value)),
    )


def _component_to_dict(comp: Component) -> Dict[str, Any]:
    sorted_pins = sorted([_pin_to_dict(p) for p in comp.pins], key=lambda x: str(x["number"]))
    sorted_attrs = dict(sorted(comp.attributes.items()))
    return {
        "attributes": sorted_attrs,
        "footprint_name": comp.footprint_name,
        "pins": sorted_pins,
        "position": _point_to_dict(comp.position),
        "ref": str(comp.ref),
        "rotation_deg": float(comp.rotation_deg),
        "symbol_name": str(comp.symbol_name),
        "value": str(comp.value),
    }


def _dict_to_component(d: Dict[str, Any]) -> Component:
    pins = [_dict_to_pin(p) for p in d.get("pins", [])]
    fp_name = d.get("footprint_name")
    return Component(
        ref=str(d["ref"]),
        symbol_name=str(d["symbol_name"]),
        value=str(d.get("value", "")),
        footprint_name=str(fp_name) if fp_name is not None else None,
        position=_dict_to_point(d["position"]),
        rotation_deg=float(d.get("rotation_deg", 0.0)),
        pins=pins,
        attributes=dict(d.get("attributes", {})),
    )


def _wire_to_dict(wire: Wire) -> Dict[str, Any]:
    return {
        "end": _point_to_dict(wire.end),
        "net_name": wire.net_name,
        "start": _point_to_dict(wire.start),
    }


def _dict_to_wire(d: Dict[str, Any]) -> Wire:
    net = d.get("net_name")
    return Wire(
        start=_dict_to_point(d["start"]),
        end=_dict_to_point(d["end"]),
        net_name=str(net) if net is not None else None,
    )


def _net_label_to_dict(label: NetLabel) -> Dict[str, Any]:
    return {
        "name": str(label.name),
        "position": _point_to_dict(label.position),
        "role": label.role.value,
    }


def _dict_to_net_label(d: Dict[str, Any]) -> NetLabel:
    return NetLabel(
        name=str(d["name"]),
        position=_dict_to_point(d["position"]),
        role=ControlRole(d.get("role", ControlRole.NET_LABEL.value)),
    )


def _schematic_to_dict(sch: Schematic) -> Dict[str, Any]:
    sorted_comps = sorted([_component_to_dict(c) for c in sch.components], key=lambda x: str(x["ref"]))
    sorted_wires = sorted(
        [_wire_to_dict(w) for w in sch.wires],
        key=lambda w: (w["start"]["x"], w["start"]["y"], w["end"]["x"], w["end"]["y"])
    )
    sorted_labels = sorted(
        [_net_label_to_dict(l) for l in sch.net_labels],
        key=lambda l: (str(l["name"]), l["position"]["x"], l["position"]["y"])
    )
    return {
        "components": sorted_comps,
        "net_labels": sorted_labels,
        "title": str(sch.title),
        "wires": sorted_wires,
    }


def _dict_to_schematic(d: Dict[str, Any]) -> Schematic:
    components = [_dict_to_component(c) for c in d.get("components", [])]
    wires = [_dict_to_wire(w) for w in d.get("wires", [])]
    net_labels = [_dict_to_net_label(l) for l in d.get("net_labels", [])]
    return Schematic(
        title=str(d.get("title", "Untitled Schematic")),
        components=components,
        wires=wires,
        net_labels=net_labels,
    )


def _placed_footprint_to_dict(pf: PlacedFootprint) -> Dict[str, Any]:
    return {
        "footprint": _footprint_to_dict(pf.footprint),
        "layer": pf.layer.value,
        "position": _point_to_dict(pf.position),
        "ref": str(pf.ref),
        "rotation_deg": float(pf.rotation_deg),
    }


def _dict_to_placed_footprint(d: Dict[str, Any]) -> PlacedFootprint:
    return PlacedFootprint(
        ref=str(d["ref"]),
        footprint=_dict_to_footprint(d["footprint"]),
        position=_dict_to_point(d["position"]),
        rotation_deg=float(d.get("rotation_deg", 0.0)),
        layer=BoardLayer(d.get("layer", BoardLayer.F_CU.value)),
    )


def _track_to_dict(track: Track) -> Dict[str, Any]:
    return {
        "end": _point_to_dict(track.end),
        "layer": track.layer.value,
        "net_name": track.net_name,
        "start": _point_to_dict(track.start),
        "width_mm": float(track.width_mm),
    }


def _dict_to_track(d: Dict[str, Any]) -> Track:
    net = d.get("net_name")
    return Track(
        start=_dict_to_point(d["start"]),
        end=_dict_to_point(d["end"]),
        width_mm=float(d["width_mm"]),
        layer=BoardLayer(d.get("layer", BoardLayer.F_CU.value)),
        net_name=str(net) if net is not None else None,
    )


def _via_to_dict(via: Via) -> Dict[str, Any]:
    return {
        "diameter_mm": float(via.diameter_mm),
        "drill_mm": float(via.drill_mm),
        "net_name": via.net_name,
        "position": _point_to_dict(via.position),
    }


def _dict_to_via(d: Dict[str, Any]) -> Via:
    net = d.get("net_name")
    return Via(
        position=_dict_to_point(d["position"]),
        diameter_mm=float(d["diameter_mm"]),
        drill_mm=float(d["drill_mm"]),
        net_name=str(net) if net is not None else None,
    )


def _copper_zone_to_dict(zone: CopperZone) -> Dict[str, Any]:
    sorted_pts = [_point_to_dict(p) for p in zone.points]
    return {
        "clearance_mm": float(zone.clearance_mm),
        "layer": zone.layer.value,
        "net_name": str(zone.net_name),
        "points": sorted_pts,
    }


def _dict_to_copper_zone(d: Dict[str, Any]) -> CopperZone:
    points = [_dict_to_point(p) for p in d.get("points", [])]
    return CopperZone(
        layer=BoardLayer(d.get("layer", BoardLayer.F_CU.value)),
        points=points,
        net_name=str(d["net_name"]),
        clearance_mm=float(d.get("clearance_mm", 0.2)),
    )


def _pcb_board_to_dict(board: PcbBoard) -> Dict[str, Any]:
    sorted_fps = sorted([_placed_footprint_to_dict(fp) for fp in board.footprints], key=lambda x: str(x["ref"]))
    sorted_tracks = sorted(
        [_track_to_dict(t) for t in board.tracks],
        key=lambda t: (t["start"]["x"], t["start"]["y"], t["end"]["x"], t["end"]["y"], t["layer"])
    )
    sorted_vias = sorted(
        [_via_to_dict(v) for v in board.vias],
        key=lambda v: (v["position"]["x"], v["position"]["y"])
    )
    sorted_zones = sorted(
        [_copper_zone_to_dict(z) for z in board.copper_zones],
        key=lambda z: (str(z["net_name"]), z["layer"])
    )
    return {
        "copper_zones": sorted_zones,
        "footprints": sorted_fps,
        "height_mm": float(board.height_mm),
        "tracks": sorted_tracks,
        "vias": sorted_vias,
        "width_mm": float(board.width_mm),
    }


def _dict_to_pcb_board(d: Dict[str, Any]) -> PcbBoard:
    footprints = [_dict_to_placed_footprint(fp) for fp in d.get("footprints", [])]
    tracks = [_dict_to_track(t) for t in d.get("tracks", [])]
    vias = [_dict_to_via(v) for v in d.get("vias", [])]
    copper_zones = [_dict_to_copper_zone(z) for z in d.get("copper_zones", [])]
    return PcbBoard(
        width_mm=float(d["width_mm"]),
        height_mm=float(d["height_mm"]),
        footprints=footprints,
        tracks=tracks,
        vias=vias,
        copper_zones=copper_zones,
    )


_RULE_FIELDS = ("min_clearance_mm", "min_track_width_mm", "min_via_drill_mm",
                "min_via_diameter_mm", "power_proximity_mm",
                "max_recommended_voltage_drop_v", "default_track_width_mm",
                "default_via_diameter_mm", "default_via_drill_mm")


def _design_rules_to_dict(r: DesignRules) -> Dict[str, Any]:
    d: Dict[str, Any] = {k: float(getattr(r, k)) for k in _RULE_FIELDS}
    d["copper_layers"] = int(r.copper_layers)
    return d


def _dict_to_design_rules(d: Any) -> DesignRules:
    """Ausente/clave parcial -> defaults (compatibilidad con proyectos viejos)."""
    if not isinstance(d, dict):
        return DesignRules()
    kw = {k: float(d[k]) for k in _RULE_FIELDS if k in d and d[k] is not None}
    if "copper_layers" in d and d["copper_layers"] is not None:
        kw["copper_layers"] = int(d["copper_layers"])
    return DesignRules(**kw)


def project_to_dict(project: Project) -> Dict[str, Any]:
    return {
        "board": _pcb_board_to_dict(project.board) if project.board is not None else None,
        "design_rules": _design_rules_to_dict(project.design_rules),
        "name": str(project.name),
        "schematic": _schematic_to_dict(project.schematic),
        "version": str(project.version),
    }


def dict_to_project(d: Dict[str, Any]) -> Project:
    if not isinstance(d, dict):
        raise ValueError("El formato del proyecto debe ser un objeto JSON válido.")
    board_data = d.get("board")
    board = _dict_to_pcb_board(board_data) if board_data is not None else None
    schematic_data = d.get("schematic", {})
    schematic = _dict_to_schematic(schematic_data)
    return Project(
        name=str(d.get("name", "Untitled Project")),
        schematic=schematic,
        board=board,
        version=str(d.get("version", "0.1.0")),
        design_rules=_dict_to_design_rules(d.get("design_rules")),
    )


def save_project(project: Project, path: Union[str, Path]) -> Path:
    target_path = Path(path)
    target_path.parent.mkdir(parents=True, exist_ok=True)
    proj_dict = project_to_dict(project)
    content = json.dumps(proj_dict, indent=2, sort_keys=True, ensure_ascii=False) + "\n"
    target_path.write_text(content, encoding="utf-8")
    return target_path


def load_project(path: Union[str, Path]) -> Project:
    target_path = Path(path)
    if not target_path.exists():
        raise FileNotFoundError(f"No se encuentra el archivo de proyecto: {target_path}")
    if not target_path.is_file():
        raise ValueError(f"La ruta indicada no corresponde a un archivo válido: {target_path}")

    raw_text = target_path.read_text(encoding="utf-8")
    try:
        data = json.loads(raw_text)
    except json.JSONDecodeError as e:
        raise ValueError(f"El archivo no contiene un formato JSON válido ({target_path}): {e}")

    if not isinstance(data, dict):
        raise ValueError(f"El contenido raíz del proyecto debe ser un diccionario JSON ({target_path}).")

    try:
        return dict_to_project(data)
    except Exception as e:
        raise ValueError(f"Datos de dominio inválidos en el proyecto '{target_path}': {e}")
