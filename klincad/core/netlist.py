from __future__ import annotations

import math
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, List, Optional, Set, Tuple

from klincad.core.model import (
    Component,
    ControlRole,
    NetLabel,
    Pin,
    Point2D,
    Schematic,
    Wire,
)


def compute_pin_absolute_position(comp: Component, pin: Pin) -> Point2D:
    """Calcula la posición absoluta 2D de un pin considerando la posición y rotación del componente."""
    rad = math.radians(comp.rotation_deg)
    cos_a = math.cos(rad)
    sin_a = math.sin(rad)
    abs_x = comp.position.x + pin.position.x * cos_a - pin.position.y * sin_a
    abs_y = comp.position.y + pin.position.x * sin_a + pin.position.y * cos_a
    return Point2D(round(abs_x, 9), round(abs_y, 9))


@dataclass(frozen=True)
class PinRef:
    """Referencia tipada e inmutable a la conexión de un pin en el esquemático."""
    component_ref: str
    pin_id: str
    pin_name: str
    absolute_position: Point2D

    def __lt__(self, other: PinRef) -> bool:
        if self.component_ref != other.component_ref:
            return self.component_ref < other.component_ref
        return self.pin_id < other.pin_id


class NetlistIssueType(str, Enum):
    """Tipos de problemas o diagnósticos de conectividad en la netlist."""
    NET_COLLISION = "NET_COLLISION"
    CONTROL_ROLE_CONFLICT = "CONTROL_ROLE_CONFLICT"
    FLOATING_PIN = "FLOATING_PIN"


class NetlistIssueSeverity(str, Enum):
    """Niveles de severidad de un diagnóstico de netlist."""
    WARNING = "WARNING"
    ERROR = "ERROR"
    INFO = "INFO"


@dataclass
class NetlistIssue:
    """Diagnóstico o problema detectado durante la extracción de conectividad."""
    issue_type: NetlistIssueType
    message: str
    severity: NetlistIssueSeverity = NetlistIssueSeverity.WARNING
    net_name: Optional[str] = None
    pins: List[PinRef] = field(default_factory=list)
    net_names: List[str] = field(default_factory=list)


@dataclass
class Net:
    """Red / nodo de interconexión eléctrica en el esquemático."""
    name: str
    pins: List[PinRef] = field(default_factory=list)
    resolved_role: ControlRole = ControlRole.UNSPECIFIED
    is_anonymous: bool = False
    metadata: Dict[str, Any] = field(default_factory=dict)


NetNode = Net  # Alias para compatibilidad de nomenclatura semántica


@dataclass
class Netlist:
    """Resultado determinista de la extracción de netlist de un esquemático."""
    nets: List[Net] = field(default_factory=list)
    floating_pins: List[PinRef] = field(default_factory=list)
    issues: List[NetlistIssue] = field(default_factory=list)

    def get_net_for_pin(self, component_ref: str, pin_id: str) -> Optional[Net]:
        """Devuelve la Net a la que pertenece el pin especificado, o None si está flotante o no existe."""
        for net in self.nets:
            for pin in net.pins:
                if pin.component_ref == component_ref and pin.pin_id == pin_id:
                    return net
        return None

    def get_ordered_nets(self) -> List[Net]:
        """Devuelve la lista de nets ordenada determinísticamente por nombre."""
        return sorted(self.nets, key=lambda n: n.name)

    def get_floating_pins_for_component(self, component_ref: str) -> List[PinRef]:
        """Devuelve la lista de pines flotantes pertenecientes a un componente."""
        return [p for p in self.floating_pins if p.component_ref == component_ref]



def _dist_point_to_point(p1: Point2D, p2: Point2D) -> float:
    return math.hypot(p1.x - p2.x, p1.y - p2.y)


def _distance_point_to_segment(p: Point2D, a: Point2D, b: Point2D) -> float:
    dx = b.x - a.x
    dy = b.y - a.y
    length_sq = dx * dx + dy * dy
    if length_sq == 0.0:
        return math.hypot(p.x - a.x, p.y - a.y)
    t = ((p.x - a.x) * dx + (p.y - a.y) * dy) / length_sq
    t = max(0.0, min(1.0, t))
    proj_x = a.x + t * dx
    proj_y = a.y + t * dy
    return math.hypot(p.x - proj_x, p.y - proj_y)


def _segments_touch_or_intersect(a1: Point2D, b1: Point2D, a2: Point2D, b2: Point2D, tol: float = 1e-6) -> bool:
    min_dist = min(
        _distance_point_to_segment(a1, a2, b2),
        _distance_point_to_segment(b1, a2, b2),
        _distance_point_to_segment(a2, a1, b1),
        _distance_point_to_segment(b2, a1, b1),
    )
    if min_dist <= tol:
        return True

    dx1, dy1 = b1.x - a1.x, b1.y - a1.y
    dx2, dy2 = b2.x - a2.x, b2.y - a2.y
    denom = dx1 * dy2 - dy1 * dx2
    if abs(denom) < 1e-12:
        return False

    t = ((a2.x - a1.x) * dy2 - (a2.y - a1.y) * dx2) / denom
    u = ((a2.x - a1.x) * dy1 - (a2.y - a1.y) * dx1) / denom

    len1 = math.hypot(dx1, dy1)
    len2 = math.hypot(dx2, dy2)
    tol_t = tol / len1 if len1 > 0 else 0.0
    tol_u = tol / len2 if len2 > 0 else 0.0

    return (-tol_t <= t <= 1.0 + tol_t) and (-tol_u <= u <= 1.0 + tol_u)


class _DisjointSet:
    def __init__(self, n: int) -> None:
        self.parent = list(range(n))

    def find(self, i: int) -> int:
        if self.parent[i] == i:
            return i
        self.parent[i] = self.find(self.parent[i])
        return self.parent[i]

    def union(self, i: int, j: int) -> None:
        root_i = self.find(i)
        root_j = self.find(j)
        if root_i != root_j:
            self.parent[root_i] = root_j



def extract_netlist(schematic: Schematic, tol: float = 1e-6) -> Netlist:
    """
    Extrae la netlist y el grafo de conectividad eléctrica de un esquemático.

    Analiza la geometría de pines (tomando en cuenta posición y rotación), segmentos
    de cable (Wire) y etiquetas de red (NetLabel) para formar nodos eléctricos.
    """
    pins_list: List[Tuple[PinRef, Pin]] = []
    for comp in schematic.components:
        for pin in comp.pins:
            abs_pos = compute_pin_absolute_position(comp, pin)
            pin_ref = PinRef(
                component_ref=comp.ref,
                pin_id=pin.number,
                pin_name=pin.name,
                absolute_position=abs_pos,
            )
            pins_list.append((pin_ref, pin))

    wires_list: List[Wire] = schematic.wires
    labels_list: List[NetLabel] = schematic.net_labels

    n_pins = len(pins_list)
    n_wires = len(wires_list)
    n_labels = len(labels_list)
    total_entities = n_pins + n_wires + n_labels

    dsu = _DisjointSet(total_entities)

    # 1. Pin <-> Pin
    for i in range(n_pins):
        for j in range(i + 1, n_pins):
            p1 = pins_list[i][0].absolute_position
            p2 = pins_list[j][0].absolute_position
            if _dist_point_to_point(p1, p2) <= tol:
                dsu.union(i, j)

    # 2. Pin <-> Wire
    for i in range(n_pins):
        p = pins_list[i][0].absolute_position
        for w_idx in range(n_wires):
            w = wires_list[w_idx]
            if _distance_point_to_segment(p, w.start, w.end) <= tol:
                dsu.union(i, n_pins + w_idx)

    # 3. Pin <-> NetLabel
    for i in range(n_pins):
        p = pins_list[i][0].absolute_position
        for l_idx in range(n_labels):
            lbl = labels_list[l_idx]
            if _dist_point_to_point(p, lbl.position) <= tol:
                dsu.union(i, n_pins + n_wires + l_idx)

    # 4. Wire <-> Wire
    for w1_idx in range(n_wires):
        w1 = wires_list[w1_idx]
        for w2_idx in range(w1_idx + 1, n_wires):
            w2 = wires_list[w2_idx]
            if _segments_touch_or_intersect(w1.start, w1.end, w2.start, w2.end, tol):
                dsu.union(n_pins + w1_idx, n_pins + w2_idx)

    # 5. NetLabel <-> Wire
    for l_idx in range(n_labels):
        lbl = labels_list[l_idx]
        for w_idx in range(n_wires):
            w = wires_list[w_idx]
            if _distance_point_to_segment(lbl.position, w.start, w.end) <= tol:
                dsu.union(n_pins + n_wires + l_idx, n_pins + w_idx)

    # 6. NetLabel <-> NetLabel
    for l1_idx in range(n_labels):
        lbl1 = labels_list[l1_idx]
        for l2_idx in range(l1_idx + 1, n_labels):
            lbl2 = labels_list[l2_idx]
            if _dist_point_to_point(lbl1.position, lbl2.position) <= tol:
                dsu.union(n_pins + n_wires + l1_idx, n_pins + n_wires + l2_idx)

    # Agrupar componentes físicos por la raíz de DSU
    physical_components: Dict[int, Dict[str, Any]] = {}
    for idx in range(total_entities):
        root = dsu.find(idx)
        if root not in physical_components:
            physical_components[root] = {
                "pins": [],
                "wires": [],
                "labels": [],
            }
        if idx < n_pins:
            physical_components[root]["pins"].append(pins_list[idx])
        elif idx < n_pins + n_wires:
            w_idx = idx - n_pins
            physical_components[root]["wires"].append(wires_list[w_idx])
        else:
            l_idx = idx - (n_pins + n_wires)
            physical_components[root]["labels"].append(labels_list[l_idx])

    # Unir componentes físicos que compartan nombres de net explícitos
    root_to_names: Dict[int, Set[str]] = {}
    for root, comp_data in physical_components.items():
        names = set()
        for lbl in comp_data["labels"]:
            if lbl.name and lbl.name.strip():
                names.add(lbl.name.strip())
        for w in comp_data["wires"]:
            if w.net_name and w.net_name.strip():
                names.add(w.net_name.strip())
        root_to_names[root] = names

    name_to_root: Dict[str, int] = {}
    phys_roots = list(physical_components.keys())
    dsu_phys = _DisjointSet(len(phys_roots))
    phys_root_map = {r: i for i, r in enumerate(phys_roots)}

    for root in phys_roots:
        for name in root_to_names[root]:
            if name in name_to_root:
                dsu_phys.union(phys_root_map[root], phys_root_map[name_to_root[name]])
            else:
                name_to_root[name] = root

    # Agrupar nodos eléctricos lógicos finales
    logical_components: Dict[int, Dict[str, Any]] = {}
    for root in phys_roots:
        l_root = dsu_phys.find(phys_root_map[root])
        if l_root not in logical_components:
            logical_components[l_root] = {
                "pins": [],
                "wires": [],
                "labels": [],
                "explicit_names": set(),
            }
        comp_data = physical_components[root]
        logical_components[l_root]["pins"].extend(comp_data["pins"])
        logical_components[l_root]["wires"].extend(comp_data["wires"])
        logical_components[l_root]["labels"].extend(comp_data["labels"])
        logical_components[l_root]["explicit_names"].update(root_to_names[root])


    raw_nets: List[Net] = []
    floating_pins: List[PinRef] = []
    issues: List[NetlistIssue] = []

    anonymous_candidates: List[Dict[str, Any]] = []

    for l_root, comp_data in logical_components.items():
        pins: List[PinRef] = sorted(
            [p[0] for p in comp_data["pins"]],
            key=lambda p: (p.component_ref, p.pin_id),
        )
        wires: List[Wire] = comp_data["wires"]
        labels: List[NetLabel] = comp_data["labels"]
        explicit_names: List[str] = sorted(list(comp_data["explicit_names"]))

        # Detección de pin flotante: 1 solo pin, 0 cables, 0 etiquetas, 0 nombres explícitos
        if len(pins) == 1 and len(wires) == 0 and len(labels) == 0 and len(explicit_names) == 0:
            fp = pins[0]
            floating_pins.append(fp)
            issues.append(
                NetlistIssue(
                    issue_type=NetlistIssueType.FLOATING_PIN,
                    message=f"El pin '{fp.component_ref}.{fp.pin_id}' ({fp.pin_name}) no tiene conexión eléctrica (flotante).",
                    severity=NetlistIssueSeverity.WARNING,
                    pins=[fp],
                )
            )
            continue

        if len(pins) == 0 and len(wires) == 0 and len(labels) == 0:
            continue

        # Resolución de ControlRole. GPIO es el rol genérico de un pin sin
        # función dedicada: convive con cualquier rol específico del mismo
        # nodo (p. ej. PWM_OUT -> pin GPIO de entrada de un driver) sin
        # conflicto; solo resuelve la net si no hay ningún rol específico.
        all_roles: List[ControlRole] = []
        for pin_ref, pin_obj in comp_data["pins"]:
            if pin_obj.role != ControlRole.UNSPECIFIED:
                all_roles.append(pin_obj.role)
        for lbl in labels:
            if lbl.role != ControlRole.UNSPECIFIED and lbl.role != ControlRole.NET_LABEL:
                all_roles.append(lbl.role)

        specific_roles = [r for r in all_roles if r != ControlRole.GPIO]
        if specific_roles:
            all_roles = specific_roles
        unique_specific_roles = set(all_roles)
        if len(unique_specific_roles) == 0:
            resolved_role = ControlRole.UNSPECIFIED
        elif len(unique_specific_roles) == 1:
            resolved_role = list(unique_specific_roles)[0]
        else:
            role_counts: Dict[ControlRole, int] = {}
            for r in all_roles:
                role_counts[r] = role_counts.get(r, 0) + 1
            sorted_by_freq = sorted(role_counts.items(), key=lambda item: (-item[1], item[0].value))
            resolved_role = sorted_by_freq[0][0]

            role_names_str = ", ".join(sorted([r.value for r in unique_specific_roles]))
            issues.append(
                NetlistIssue(
                    issue_type=NetlistIssueType.CONTROL_ROLE_CONFLICT,
                    message=f"Conflicto de roles de control en el nodo eléctrico: se detectaron roles incompatibles ({role_names_str}).",
                    severity=NetlistIssueSeverity.WARNING,
                    pins=pins,
                )
            )

        # Resolución de nombre de Net
        if len(explicit_names) > 0:
            if len(explicit_names) > 1:
                col_names_str = ", ".join(explicit_names)
                issues.append(
                    NetlistIssue(
                        issue_type=NetlistIssueType.NET_COLLISION,
                        message=f"Colisión de nombres de net en el mismo nodo eléctrico: {col_names_str}",
                        severity=NetlistIssueSeverity.WARNING,
                        net_name=explicit_names[0],
                        net_names=explicit_names,
                        pins=pins,
                    )
                )
            primary_name = explicit_names[0]
            raw_nets.append(
                Net(
                    name=primary_name,
                    pins=pins,
                    resolved_role=resolved_role,
                    is_anonymous=False,
                )
            )
        else:
            anonymous_candidates.append(
                {
                    "pins": pins,
                    "wires": wires,
                    "resolved_role": resolved_role,
                }
            )

    # Ordenar candidatos anónimos de forma determinista para asignar NET_001, NET_002, etc.
    def anon_sort_key(item: Dict[str, Any]) -> Tuple[str, str, float, float]:
        pins = item["pins"]
        wires = item["wires"]
        if len(pins) > 0:
            return (pins[0].component_ref, pins[0].pin_id, pins[0].absolute_position.x, pins[0].absolute_position.y)
        if len(wires) > 0:
            return ("", "", wires[0].start.x, wires[0].start.y)
        return ("", "", 0.0, 0.0)

    anonymous_candidates.sort(key=anon_sort_key)

    existing_names = {n.name for n in raw_nets}
    anon_counter = 1
    for anon in anonymous_candidates:
        while True:
            synth_name = f"NET_{anon_counter:03d}"
            anon_counter += 1
            if synth_name not in existing_names:
                break
        existing_names.add(synth_name)
        raw_nets.append(
            Net(
                name=synth_name,
                pins=anon["pins"],
                resolved_role=anon["resolved_role"],
                is_anonymous=True,
            )
        )

    # Ordenamiento determinista final
    sorted_nets = sorted(raw_nets, key=lambda n: n.name)
    sorted_floating_pins = sorted(floating_pins, key=lambda p: (p.component_ref, p.pin_id))
    sorted_issues = sorted(
        issues,
        key=lambda i: (
            i.issue_type.value,
            i.message,
            i.net_name or "",
            i.pins[0].component_ref if i.pins else "",
            i.pins[0].pin_id if i.pins else "",
        ),
    )

    return Netlist(
        nets=sorted_nets,
        floating_pins=sorted_floating_pins,
        issues=sorted_issues,
    )

