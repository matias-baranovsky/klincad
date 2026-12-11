from __future__ import annotations

import math
from dataclasses import dataclass, field
from enum import Enum
from typing import Dict, List, Optional, Sequence


class ControlRole(str, Enum):
    """Roles semánticos de sistema para mecatrónica y control en el ecosistema KlinNode."""
    UNSPECIFIED = "UNSPECIFIED"
    ADC = "ADC"
    PWM = "PWM"
    ENC = "ENC"
    BUS = "BUS"
    PWR = "PWR"
    TEST = "TEST"
    GPIO = "GPIO"
    NET_LABEL = "NET_LABEL"


class BoardLayer(str, Enum):
    """Capas de placa de circuito impreso (2 capas) y capas asociadas."""
    F_CU = "F_CU"
    B_CU = "B_CU"
    EDGE_CUTS = "EDGE_CUTS"
    F_SILKS = "F_SILKS"
    B_SILKS = "B_SILKS"
    F_MASK = "F_MASK"
    B_MASK = "B_MASK"
    THRU_HOLE = "THRU_HOLE"


CopperLayer = BoardLayer  # Alias para compatibilidad y semántica


class ElectricalType(str, Enum):
    """Tipos eléctricos canónicos para pines de componentes."""
    UNSPECIFIED = "UNSPECIFIED"
    INPUT = "INPUT"
    OUTPUT = "OUTPUT"
    BIDIRECTIONAL = "BIDIRECTIONAL"
    PASSIVE = "PASSIVE"
    POWER = "POWER"


def _check_finite(val: float, name: str) -> None:
    if not isinstance(val, (int, float)) or not math.isfinite(val):
        raise ValueError(f"El campo '{name}' debe ser un número finito real, valor recibido: {val}")


@dataclass(frozen=True)
class Point2D:
    """Punto o coordenada 2D en milímetros con validación de valores finitos."""
    x: float
    y: float

    def __post_init__(self) -> None:
        _check_finite(self.x, "Point2D.x")
        _check_finite(self.y, "Point2D.y")


@dataclass
class Pad:
    """Pad / terminal de conexión de un footprint."""
    number: str
    position: Point2D
    width_mm: float
    height_mm: float
    layer: BoardLayer = BoardLayer.F_CU
    drill_mm: Optional[float] = None

    def __post_init__(self) -> None:
        if not self.number or not str(self.number).strip():
            raise ValueError("El identificador 'number' de Pad no puede estar vacío.")
        _check_finite(self.width_mm, "Pad.width_mm")
        _check_finite(self.height_mm, "Pad.height_mm")
        if self.width_mm <= 0:
            raise ValueError(f"El ancho 'width_mm' de Pad debe ser > 0, recibido: {self.width_mm}")
        if self.height_mm <= 0:
            raise ValueError(f"El alto 'height_mm' de Pad debe ser > 0, recibido: {self.height_mm}")
        if self.drill_mm is not None:
            _check_finite(self.drill_mm, "Pad.drill_mm")
            if self.drill_mm <= 0:
                raise ValueError(f"El diámetro de taladro 'drill_mm' debe ser > 0, recibido: {self.drill_mm}")
            if self.drill_mm >= min(self.width_mm, self.height_mm):
                raise ValueError(
                    f"El taladro 'drill_mm' ({self.drill_mm}) debe ser menor que las dimensiones del pad "
                    f"({self.width_mm} x {self.height_mm})."
                )


@dataclass
class Footprint:
    """Definición o modelo de huella física para PCB."""
    name: str
    description: str = ""
    pads: List[Pad] = field(default_factory=list)

    def __post_init__(self) -> None:
        if not self.name or not self.name.strip():
            raise ValueError("El nombre 'name' del Footprint no puede estar vacío.")
        seen_pads = set()
        for pad in self.pads:
            if pad.number in seen_pads:
                raise ValueError(f"Pad con número duplicado '{pad.number}' en Footprint '{self.name}'.")
            seen_pads.add(pad.number)


@dataclass
class PlacedFootprint:
    """Instancia de footprint colocada en la PCB."""
    ref: str
    footprint: Footprint
    position: Point2D = field(default_factory=lambda: Point2D(0.0, 0.0))
    rotation_deg: float = 0.0
    layer: BoardLayer = BoardLayer.F_CU

    def __post_init__(self) -> None:
        if not self.ref or not self.ref.strip():
            raise ValueError("La referencia 'ref' de PlacedFootprint no puede estar vacía.")
        _check_finite(self.rotation_deg, "PlacedFootprint.rotation_deg")
        if self.layer not in (BoardLayer.F_CU, BoardLayer.B_CU):
            raise ValueError(f"La capa de colocación de footprint debe ser F_CU o B_CU, recibido: {self.layer}")


@dataclass
class Pin:
    """Pin o terminal de un símbolo en el esquemático."""
    number: str
    name: str
    electrical_type: ElectricalType = ElectricalType.UNSPECIFIED
    position: Point2D = field(default_factory=lambda: Point2D(0.0, 0.0))
    role: ControlRole = ControlRole.UNSPECIFIED

    def __post_init__(self) -> None:
        if not self.number or not str(self.number).strip():
            raise ValueError("El identificador 'number' del Pin no puede estar vacío.")


@dataclass
class Component:
    """Componente lógico en el esquemático."""
    ref: str
    symbol_name: str
    value: str = ""
    footprint_name: Optional[str] = None
    position: Point2D = field(default_factory=lambda: Point2D(0.0, 0.0))
    rotation_deg: float = 0.0
    pins: List[Pin] = field(default_factory=list)
    attributes: Dict[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.ref or not self.ref.strip():
            raise ValueError("La referencia 'ref' del Component no puede estar vacía.")
        if not self.symbol_name or not self.symbol_name.strip():
            raise ValueError(f"El 'symbol_name' del Component '{self.ref}' no puede estar vacío.")
        _check_finite(self.rotation_deg, "Component.rotation_deg")

        seen_pins = set()
        for pin in self.pins:
            if pin.number in seen_pins:
                raise ValueError(f"Pin con número duplicado '{pin.number}' en Component '{self.ref}'.")
            seen_pins.add(pin.number)


@dataclass
class SchematicSymbol:
    """Definición o plantilla de un símbolo esquemático en la biblioteca."""
    name: str
    description: str = ""
    default_footprint_name: Optional[str] = None
    pins: List[Pin] = field(default_factory=list)

    def __post_init__(self) -> None:
        if not self.name or not self.name.strip():
            raise ValueError("El nombre 'name' del SchematicSymbol no puede estar vacío.")
        seen_pins = set()
        for pin in self.pins:
            if pin.number in seen_pins:
                raise ValueError(f"Pin con número duplicado '{pin.number}' en SchematicSymbol '{self.name}'.")
            seen_pins.add(pin.number)
@dataclass
class Wire:
    """Segmento de cable de conexión en el esquemático."""
    start: Point2D
    end: Point2D
    net_name: Optional[str] = None

    def __post_init__(self) -> None:
        if self.start == self.end:
            raise ValueError(f"Wire con longitud cero: start y end coinciden en ({self.start.x}, {self.start.y}).")



@dataclass
class NetLabel:
    """Etiqueta de red en el esquemático con rol semántico opcional."""
    name: str
    position: Point2D
    role: ControlRole = ControlRole.NET_LABEL

    def __post_init__(self) -> None:
        if not self.name or not self.name.strip():
            raise ValueError("El nombre 'name' de NetLabel no puede estar vacío.")


@dataclass
class Schematic:
    """Hoja o diseño de esquemático."""
    title: str = "Untitled Schematic"
    components: List[Component] = field(default_factory=list)
    wires: List[Wire] = field(default_factory=list)
    net_labels: List[NetLabel] = field(default_factory=list)

    def __post_init__(self) -> None:
        seen_refs = set()
        for comp in self.components:
            if comp.ref in seen_refs:
                raise ValueError(f"Componente con 'ref' duplicado en Schematic: '{comp.ref}'.")
            seen_refs.add(comp.ref)


@dataclass
class Track:
    """Pista de cobre en la PCB."""
    start: Point2D
    end: Point2D
    width_mm: float
    layer: BoardLayer = BoardLayer.F_CU
    net_name: Optional[str] = None

    def __post_init__(self) -> None:
        if self.start == self.end:
            raise ValueError(f"Track con longitud cero: start y end coinciden en ({self.start.x}, {self.start.y}).")
        _check_finite(self.width_mm, "Track.width_mm")
        if self.width_mm <= 0:
            raise ValueError(f"El ancho de pista 'width_mm' debe ser > 0, recibido: {self.width_mm}")
        if self.layer not in (BoardLayer.F_CU, BoardLayer.B_CU):
            raise ValueError(f"Track solo puede estar en capa de cobre (F_CU o B_CU), recibido: {self.layer}")


@dataclass
class Via:
    """Vía de interconexión entre capas de cobre."""
    position: Point2D
    diameter_mm: float
    drill_mm: float
    net_name: Optional[str] = None

    def __post_init__(self) -> None:
        _check_finite(self.diameter_mm, "Via.diameter_mm")
        _check_finite(self.drill_mm, "Via.drill_mm")
        if self.diameter_mm <= 0:
            raise ValueError(f"El diámetro 'diameter_mm' de Via debe ser > 0, recibido: {self.diameter_mm}")
        if self.drill_mm <= 0:
            raise ValueError(f"El taladro 'drill_mm' de Via debe ser > 0, recibido: {self.drill_mm}")
        if self.drill_mm >= self.diameter_mm:
            raise ValueError(
                f"El taladro 'drill_mm' ({self.drill_mm}) debe ser estrictamente menor que el diámetro "
                f"'diameter_mm' ({self.diameter_mm}) en Via."
            )


def _compute_polygon_area(points: Sequence[Point2D]) -> float:
    """Calcula el área absoluta de un polígono 2D mediante la fórmula de Shoelace."""
    n = len(points)
    area = 0.0
    for i in range(n):
        j = (i + 1) % n
        area += points[i].x * points[j].y
        area -= points[j].x * points[i].y
    return abs(area) / 2.0


@dataclass
class CopperZone:
    """Zona o plano de cobre (ej. GND o VCC)."""
    layer: BoardLayer
    points: List[Point2D]
    net_name: str
    clearance_mm: float = 0.2

    def __post_init__(self) -> None:
        if not self.net_name or not self.net_name.strip():
            raise ValueError("El 'net_name' de CopperZone no puede estar vacío.")
        if self.layer not in (BoardLayer.F_CU, BoardLayer.B_CU):
            raise ValueError(f"CopperZone debe pertenecer a F_CU o B_CU, recibido: {self.layer}")
        _check_finite(self.clearance_mm, "CopperZone.clearance_mm")
        if self.clearance_mm < 0:
            raise ValueError(f"El clearance_mm no puede ser negativo, recibido: {self.clearance_mm}")
        if len(self.points) < 3:
            raise ValueError(f"CopperZone requiere al menos 3 vértices, recibidos: {len(self.points)}")

        area = _compute_polygon_area(self.points)
        if area <= 1e-9:
            raise ValueError(f"El contorno de CopperZone es degenerado (área {area:.6f} <= 0).")


@dataclass
class PcbBoard:
    """Definición y contenido de la placa PCB de 2 capas."""
    width_mm: float
    height_mm: float
    footprints: List[PlacedFootprint] = field(default_factory=list)
    tracks: List[Track] = field(default_factory=list)
    vias: List[Via] = field(default_factory=list)
    copper_zones: List[CopperZone] = field(default_factory=list)

    def __post_init__(self) -> None:
        _check_finite(self.width_mm, "PcbBoard.width_mm")
        _check_finite(self.height_mm, "PcbBoard.height_mm")
        if self.width_mm <= 0:
            raise ValueError(f"El ancho de PcbBoard 'width_mm' debe ser > 0, recibido: {self.width_mm}")
        if self.height_mm <= 0:
            raise ValueError(f"El alto de PcbBoard 'height_mm' debe ser > 0, recibido: {self.height_mm}")

        seen_refs = set()
        for fp in self.footprints:
            if fp.ref in seen_refs:
                raise ValueError(f"Footprint colocado con 'ref' duplicado en PcbBoard: '{fp.ref}'.")
            seen_refs.add(fp.ref)


@dataclass
class DesignRules:
    """Reglas de diseño configurables/persistidas (flujo liviano, 2 capas por defecto).

    ``copper_layers`` queda preparado para >2 sin inflar el motor: hoy el
    modelo solo valida geometría sobre F_CU/B_CU.
    """
    min_clearance_mm: float = 0.2
    min_track_width_mm: float = 0.2
    min_via_drill_mm: float = 0.3
    min_via_diameter_mm: float = 0.6
    power_proximity_mm: float = 2.0
    max_recommended_voltage_drop_v: float = 0.25
    copper_layers: int = 2
    default_track_width_mm: float = 0.25
    default_via_diameter_mm: float = 0.8
    default_via_drill_mm: float = 0.4

    def __post_init__(self) -> None:
        for name in ("min_clearance_mm", "min_track_width_mm", "min_via_drill_mm",
                     "min_via_diameter_mm", "power_proximity_mm",
                     "max_recommended_voltage_drop_v", "default_track_width_mm",
                     "default_via_diameter_mm", "default_via_drill_mm"):
            val = getattr(self, name)
            _check_finite(val, f"DesignRules.{name}")
            if val < 0:
                raise ValueError(f"DesignRules.{name} no puede ser negativo: {val}")
        if int(self.copper_layers) < 1:
            raise ValueError("DesignRules.copper_layers debe ser >= 1")
        self.copper_layers = int(self.copper_layers)
        if self.default_track_width_mm <= 0 or self.default_via_diameter_mm <= 0 or self.default_via_drill_mm <= 0:
            raise ValueError("DesignRules: anchos/diámetros por defecto deben ser > 0")
        if self.default_via_drill_mm >= self.default_via_diameter_mm:
            raise ValueError("DesignRules.default_via_drill_mm debe ser < default_via_diameter_mm")


@dataclass
class Project:
    """Contenedor canónico de un diseño KlinCAD (esquemático + PCB)."""
    name: str
    schematic: Schematic = field(default_factory=Schematic)
    board: Optional[PcbBoard] = None
    version: str = "0.1.0"
    design_rules: DesignRules = field(default_factory=DesignRules)

    def __post_init__(self) -> None:
        if not self.name or not self.name.strip():
            raise ValueError("El nombre 'name' del proyecto no puede estar vacío.")
