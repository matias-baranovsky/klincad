import math
from dataclasses import dataclass, field
from enum import Enum
from typing import Optional, List

from klincad.core.model import (
    Point2D,
    Pad,
    Footprint,
    PlacedFootprint,
    Component,
    Schematic,
    Track,
    Via,
    Wire,
    Pin,
    Project,
    BoardLayer,
    ControlRole,
    ElectricalType,
    NetLabel,
)
from klincad.core.netlist import (
    Netlist,
    NetlistIssue,
    NetlistIssueSeverity,
    NetlistIssueType,
    PinRef,
    extract_netlist,
    compute_pin_absolute_position,
)


class DrcSeverity(str, Enum):
    ERROR = "ERROR"
    WARNING = "WARNING"
    INFO = "INFO"


@dataclass(frozen=True)
class DrcFinding:
    code: str
    severity: DrcSeverity
    message: str
    object_ref: Optional[str] = None
    target: Optional[str] = None
    location: Optional[Point2D] = None
    net_name: Optional[str] = None


DrcIssue = DrcFinding


@dataclass
class DrcConfig:
    min_clearance_mm: float = 0.2
    min_track_width_mm: float = 0.2
    min_via_drill_mm: float = 0.3
    min_via_diameter_mm: float = 0.6
    power_proximity_mm: float = 2.0
    max_recommended_voltage_drop_v: float = 0.25


@dataclass
class DrcReport:
    findings: List[DrcFinding] = field(default_factory=list)
    errors: List[DrcFinding] = field(default_factory=list)
    warnings: List[DrcFinding] = field(default_factory=list)
    has_errors: bool = False

def _point_dist_to_seg(p: Point2D, a: Point2D, b: Point2D) -> float:
    dx = b.x - a.x
    dy = b.y - a.y
    len_sq = dx*dx + dy*dy
    if len_sq == 0.0:
        return math.hypot(p.x - a.x, p.y - a.y)
    t = ((p.x - a.x)*dx + (p.y - a.y)*dy) / len_sq
    t = max(0.0, min(1.0, t))
    proj_x = a.x + t*dx
    proj_y = a.y + t*dy
    return math.hypot(p.x - proj_x, p.y - proj_y)


def _dist_point_to_segment(p: Point2D, a: Point2D, b: Point2D) -> float:
    return _point_dist_to_seg(p, a, b)


def _segments_touch_or_intersect(a1: Point2D, b1: Point2D, a2: Point2D, b2: Point2D, tol: float = 1e-6) -> bool:
    d1 = min(
        _dist_point_to_segment(a1, a2, b2),
        _dist_point_to_segment(b1, a2, b2),
        _dist_point_to_segment(a2, a1, b1),
        _dist_point_to_segment(b2, a1, b1),
    )
    if d1 <= tol:
        return True
    denom = (a1.x - b1.x)*(b2.y - a2.y) - (a1.y - b1.y)*(b2.x - a2.x)
    if abs(denom) < 1e-12:
        return False
    t = ((a2.x - a1.x)*(b2.y - b1.y) - (a2.y - a1.y)*(b2.x - b1.x)) / denom
    u = ((a2.x - a1.x)*(b1.y - a1.y) - (a2.y - a1.y)*(b1.x - a1.x)) / denom
    len1 = math.hypot(a1.x - a2.x, a1.y - a2.y)
    len2 = math.hypot(b1.x - b2.x, b1.y - b2.y)
    tol_t = tol / len1 if len1 > 0 else 0.0
    tol_u = tol / len2 if len2 > 0 else 0.0
    return (-tol_t <= t <= 1.0 + tol_t) and (-tol_u <= u <= 1.0 + tol_u)


def run_drc(project: Project, config: Optional[DrcConfig] = None) -> DrcReport:
    report = DrcReport()
    if config is not None:
        cfg = config
    else:
        # Sin config explícita: reglas persistidas del proyecto (JSON).
        r = project.design_rules
        cfg = DrcConfig(min_clearance_mm=r.min_clearance_mm,
                        min_track_width_mm=r.min_track_width_mm,
                        min_via_drill_mm=r.min_via_drill_mm,
                        min_via_diameter_mm=r.min_via_diameter_mm,
                        power_proximity_mm=r.power_proximity_mm,
                        max_recommended_voltage_drop_v=r.max_recommended_voltage_drop_v)
    netlist = extract_netlist(project.schematic)

    # --- A) Floating pins -------------------------------------------------
    for fp in netlist.floating_pins:
        loc = fp.absolute_position
        report.findings.append(DrcFinding(
            code="FLOATING_PIN",
            severity=NetlistIssueSeverity.WARNING,
            message=f"El pin '{fp.component_ref}.{fp.pin_id}' ({fp.pin_name}) no tiene conexión eléctrica (flotante).",
            object_ref=fp.component_ref,
            location=loc,
        ))

    # --- B) Netlist issues ------------------------------------------------
    for issue in netlist.issues:
        net_name = issue.net_name if issue.net_name else ""
        sev = DrcSeverity(issue.severity.value) if hasattr(issue.severity, "value") else DrcSeverity.WARNING
        report.findings.append(DrcFinding(
            code=issue.issue_type.value,
            severity=sev,
            message=issue.message,
            net_name=net_name,
        ))

    # --- C) Geometric checks: tracks --------------------------------------
    board = project.board if project.board is not None else None
    if board is not None:
        for trk in board.tracks:
            if trk.width_mm < cfg.min_track_width_mm:
                report.findings.append(DrcFinding(
                    code="TRACK_WIDTH_TOO_SMALL",
                    severity=DrcSeverity.ERROR,
                    message=f"Track '{trk.start}->{trk.end}' width {trk.width_mm}mm < min {cfg.min_track_width_mm}mm",
                    location=Point2D(trk.start.x, trk.start.y),
                ))

        # --- D) Vias: diameter & drill ------------------------------------
        for v in board.vias:
            if v.diameter_mm < cfg.min_via_diameter_mm:
                report.findings.append(DrcFinding(
                    code="VIA_DIAMETER_TOO_SMALL",
                    severity=DrcSeverity.ERROR,
                    message=f"Via '{v.position}' diameter {v.diameter_mm}mm < min {cfg.min_via_diameter_mm}mm",
                    location=Point2D(v.position.x, v.position.y),
                ))
            if v.drill_mm >= v.diameter_mm:
                report.findings.append(DrcFinding(
                    code="VIA_DRILL_TOO_BIG",
                    severity=DrcSeverity.ERROR,
                    message=f"Via '{v.position}' drill {v.drill_mm}mm >= diameter {v.diameter_mm}mm",
                    location=Point2D(v.position.x, v.position.y),
                ))
            if v.drill_mm < cfg.min_via_drill_mm:
                report.findings.append(DrcFinding(
                    code="VIA_DRILL_TOO_SMALL",
                    severity=DrcSeverity.WARNING,
                    message=f"Via '{v.position}' drill {v.drill_mm}mm < min {cfg.min_via_drill_mm}mm",
                    location=Point2D(v.position.x, v.position.y),
                ))


        # --- E) Clearance track<->pad center ------------------------------
        for trk in board.tracks:
            for fp in board.footprints:
                closest = min(
                    fp.footprint.pads,
                    key=lambda pad: math.hypot(trk.start.x - pad.position.x, trk.start.y - pad.position.y),
                )
                dist = math.hypot(trk.start.x - closest.position.x, trk.start.y - closest.position.y)
                if dist < cfg.min_clearance_mm:
                    report.findings.append(DrcFinding(
                        code="CLEARANCE_INSUFFICIENT_TRACK_PAD",
                        severity=DrcSeverity.WARNING,
                        message=f"Track '{trk.start}->{trk.end}' near pad '{closest.position}' distance {dist:.3f}mm < min {cfg.min_clearance_mm}mm",
                        location=Point2D(trk.start.x, trk.start.y),
                    ))

    # --- F) Power proximity vs signal nets (ADC/ENC/etc.) -------------
    power_pins = []
    signal_pins = []
    signal_roles = (ControlRole.ENC, ControlRole.ADC, ControlRole.PWM, ControlRole.BUS)
    for comp in project.schematic.components:
        for pin in comp.pins:
            pos = compute_pin_absolute_position(comp, pin)
            if pin.role == ControlRole.PWR or pin.electrical_type == ElectricalType.POWER:
                power_pins.append((comp.ref, pin.number, pos))
            elif pin.role in signal_roles:
                signal_pins.append((comp.ref, pin.number, pos))

    for (pc, pnum, pos) in power_pins:
        for (sc, snum, spos) in signal_pins:
            dist = math.hypot(pos.x - spos.x, pos.y - spos.y)
            if dist < cfg.power_proximity_mm:
                report.findings.append(DrcFinding(
                    code="POWER_PROXIMITY",
                    severity=DrcSeverity.WARNING,
                    message=f"Potencia '{pc}.{pnum}' ({pos}) cerca de señal '{sc}.{snum}' ({spos}) distancia {dist:.3f}mm < power_proximity_mm={cfg.power_proximity_mm}",
                    location=pos,
                ))

    # --- G) Voltage drop estimate placeholder -------------------------
    if board is not None and cfg.max_recommended_voltage_drop_v > 0:
        for trk in board.tracks:
            if trk.start is not None and trk.end is not None and trk.width_mm > 5.0:
                report.findings.append(DrcFinding(
                    code="POWER_VOLTAGE_DROP_WARNING",
                    severity=DrcSeverity.INFO,
                    message="Track largo/grueso puede tener caída de tensión; revisar corriente y resistencia.",
                    location=Point2D(trk.start.x, trk.start.y),
                ))

    # Orden determinista de hallazgos
    report.findings.sort(key=lambda f: (f.code, f.severity.value, f.message, f.object_ref or ""))
    report.errors = [f for f in report.findings if f.severity == DrcSeverity.ERROR]
    report.warnings = [f for f in report.findings if f.severity == DrcSeverity.WARNING]
    report.has_errors = any(f.severity == DrcSeverity.ERROR for f in report.findings)
    return report


