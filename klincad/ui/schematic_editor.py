"""Editor interactivo de esquemático (MT-11): canvas PySide6 sobre el modelo core.

Grilla y snap deterministas en mm de modelo; sin ruteo de PCB (MT-12).
Toda mutación pasa por métodos tipados que sincronizan ``Project.schematic``
y emiten ``projectChanged`` — la UI nunca toca el núcleo salvo vía modelo.
"""
from __future__ import annotations

import copy
import math
from enum import Enum
from typing import Dict, List, Optional, Tuple

from PySide6.QtCore import QEvent, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import (
    QBrush, QColor, QFont, QFontMetricsF, QPainter, QPainterPath, QPen, QPolygonF,
)
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QDoubleSpinBox, QGraphicsEllipseItem,
    QGraphicsItem, QGraphicsLineItem, QGraphicsPathItem, QGraphicsRectItem, QGraphicsScene,
    QGraphicsTextItem, QGraphicsView, QHBoxLayout, QLabel, QLineEdit,
    QPlainTextEdit, QPushButton, QScrollArea, QVBoxLayout, QWidget,
)

from klincad.core.library import (
    default_value_for, get_symbol, list_symbol_categories, list_symbols,
    search_symbols,
)
from klincad.core.model import (
    Component, ControlRole, NetLabel, Pin, Point2D, Project, Wire,
)
from klincad.core.netlist import compute_pin_absolute_position
from klincad.ui.i18n import CATEGORY_ALL_VALUES, tr
from klincad.ui.theme import CANVAS_COLORS as _CANVAS

ROLE_KIND = Qt.UserRole
ROLE_REF = Qt.UserRole + 1
ROLE_INDEX = Qt.UserRole + 2
DEFAULT_GRID_MM = 1.0
PIN_SNAP_TOLERANCE_MM = 1.0
_BOUND_MARGIN_MM = 5.08
MIN_ZOOM = 0.05
MAX_ZOOM = 40.0


def _focus_is_text_editor(widget: QWidget) -> bool:
    """True si el foco está en un editor de texto/número (no disparar atajos).

    Todo ``QComboBox``/``QDoubleSpinBox``/``QLineEdit``/``QPlainTextEdit`` cuenta: teclear
    ``W/S/R/+/0`` ahí debe escribir, no cambiar modo/zoom/borrar.
    """
    try:
        app = QApplication.instance()
        focus = app.focusWidget() if app is not None else None
    except Exception:
        return False
    w = focus
    while w is not None:
        if isinstance(w, (QLineEdit, QPlainTextEdit, QComboBox, QDoubleSpinBox)):
            return True
        if w is widget:
            break
        w = w.parentWidget()  # type: ignore[assignment]
    return False


def _set_combo_text_safely(combo: QComboBox, index: int) -> None:
    if index >= 0:
        combo.setCurrentIndex(index)
    else:
        combo.setCurrentIndex(-1)


def snap_value_to_grid(value: float, grid_mm: float) -> float:
    """Redondeo-half-up determinista a múltiplo de ``grid_mm`` (9 decimales)."""
    if grid_mm <= 0:
        raise ValueError("grid_mm debe ser > 0.")
    snapped = math.floor(value / grid_mm + 0.5) * grid_mm
    return round(float(snapped), 9)


def snap_point_to_grid(point: Point2D, grid_mm: float) -> Point2D:
    return Point2D(snap_value_to_grid(point.x, grid_mm),
                   snap_value_to_grid(point.y, grid_mm))


ROTATION_STEP_DEG = 90.0
FINE_ROTATION_STEP_DEG = 5.0
ROTATION_STEPS_DEG = (1.0, 5.0, 15.0, 45.0, 90.0)


def normalize_rotation_deg(value: float) -> float:
    """Normaliza a [0, 360) con redondeo a 9 decimales (sin deriva de float)."""
    if not math.isfinite(float(value)):
        raise ValueError("rotation_deg debe ser finito.")
    result = round(float(value) % 360.0, 9)
    return 0.0 if result == 360.0 else result


def _event_pos(event):
    """Punto entero del evento de mouse (``position()`` en Qt6; ``pos()`` legacy)."""
    try:
        return event.position().toPoint()
    except Exception:
        return event.pos()


class EditorMode(str, Enum):
    SELECT = "SELECT"
    PLACE_COMPONENT = "PLACE_COMPONENT"
    PLACE_WIRE = "PLACE_WIRE"
    PLACE_NET_LABEL = "PLACE_NET_LABEL"


def _rotate_point(point: Point2D, rotation_deg: float) -> Point2D:
    # Cuadrante exacto para múltiplos de 90°: cos/sin de float deja residuos
    # (p. ej. cos(90°)≈6e-17) que desalinearían pines de la grilla.
    quadrant = round(float(rotation_deg) / 90.0) % 4 if float(rotation_deg) % 90.0 == 0.0 else None
    if quadrant is not None:
        x, y = float(point.x), float(point.y)
        if quadrant == 0:
            return Point2D(x, y)
        if quadrant == 1:
            return Point2D(-y, x)
        if quadrant == 2:
            return Point2D(-x, -y)
        return Point2D(y, -x)
    rad = math.radians(rotation_deg)
    cos_a, sin_a = math.cos(rad), math.sin(rad)
    return Point2D(point.x * cos_a - point.y * sin_a,
                   point.x * sin_a + point.y * cos_a)


# Ancho aprox. de un carácter de la fuente de etiquetas de pin (mm).
# Solo fallback: el ancho real se mide con QFontMetricsF (ver text_width_mm);
# asumir 1.15 dejaba el texto FUERA del boundingRect del ítem y Qt no
# repintaba esa zona al rotar/borrar -> restos/carteles pegados en pantalla.
_PIN_LABEL_CHAR_MM = 1.15

# Fuentes de pintura del símbolo (pt) y cabecera reservada para ref/valor.
REF_FONT_PT = 4.2
VALUE_FONT_PT = 3.6
PIN_FONT_PT = 3.0
NET_LABEL_FONT_PT = 3.4
_SYMBOL_HEADER_MM = 12.5  # ref (baseline +5.5) + valor (+11.0) sin pisarse


def text_width_mm(text: str, font_pt: float) -> float:
    """Ancho real de ``text`` en unidades de escena (mm) para ``font_pt``."""
    s = str(text or "")
    if not s:
        return 0.0
    try:
        return float(QFontMetricsF(QFont("SansSerif", float(font_pt)))
                     .horizontalAdvance(s))
    except Exception:
        return len(s) * _PIN_LABEL_CHAR_MM

# Designadores de referencia convencionales (IEEE 315 / práctica KiCad):
# se derivan del símbolo colocado, no de su nombre libre. Clave = nombre
# de símbolo en mayúsculas; prefijos exactos ganan sobre los genéricos.
REF_PREFIX_BY_SYMBOL: Dict[str, str] = {
    "R": "R", "C": "C", "L": "L", "D": "D", "LED": "LED", "Q": "Q",
    "MOSFET": "Q", "J": "J", "J_CAN": "J", "J_I2C": "J", "J_SPI": "J",
    "J_UART": "J", "J_RS485": "J", "J_PWR": "J", "J_PWM": "J", "J_ENC": "J",
    "J_ANALOG": "J", "J_TERM": "J", "J_GEN": "J", "BUS": "J", "SWD": "J",
    "SW": "SW", "SW_USER": "SW", "SW_RESET": "SW", "Y": "Y", "TP": "TP",
    "FUSE": "F", "DZ": "D", "DSCH": "D", "TVS": "D", "MTR": "M",
    "ENC_BLOCK": "ENC", "RLY": "K", "OPAMP": "U", "COMP": "U",
    "LDO": "U", "REG": "U", "PWR": "U", "MCU": "U", "CAN_XCVR": "U",
    "X485": "U", "USB_UART": "U", "OPTO": "U", "SENS": "U", "SENS_ADC": "U",
    "SENS_TEMP": "U", "DRV": "U", "DRV_DC": "U", "DRV_PWM": "U",
    "DRV_STEP": "U", "HBRIDGE": "U",
}
# Prefijos por familia cuando el símbolo exacto no está en la tabla.
_REF_PREFIX_START_CONT: Tuple[Tuple[str, str], ...] = (
    ("MOSFET", "Q"), ("LED", "LED"), ("ENC", "ENC"), ("SW", "SW"),
    ("TP", "TP"), ("J_", "J"), ("J", "J"), ("DRV", "U"), ("SENS", "U"),
    ("RLY", "K"), ("FUSE", "F"), ("MTR", "M"),
)


def ref_prefix_for_symbol(symbol_name: str) -> str:
    """Prefijo de referencia convencional (``U``/``R``/``C``…) para un símbolo."""
    name = (symbol_name or "").strip().upper()
    if not name:
        return "U"
    if name in REF_PREFIX_BY_SYMBOL:
        return REF_PREFIX_BY_SYMBOL[name]
    for start, prefix in _REF_PREFIX_START_CONT:
        if name.startswith(start):
            return prefix
    if name[0] in "RCLDQYUJKFMTP":
        return name[0] if name[0] != "T" else "TP"
    return "U"


def symbol_display_label(symbol_name: str) -> str:
    """Etiqueta legible de paleta: ``CODIGO — Nombre legible (prefijo ref)``."""
    code = (symbol_name or "").strip()
    if not code:
        return ""
    try:
        desc = (get_symbol(code).description or "").strip()
    except Exception:
        return code
    prefix = ref_prefix_for_symbol(code)
    return f"{code} — {desc} ({prefix})" if desc else f"{code} ({prefix})"


def _fill_symbol_combo(combo: QComboBox, names) -> None:
    """Llena ``combo`` conservando el texto canónico como ``itemText``.

    Contrato legacy (tests/colocación): ``itemText``/``currentText`` siguen
    siendo el código canónico; el nombre legible va en ``Qt.ToolTipRole`` y
    el código canónico también en ``Qt.UserRole`` (``itemData``).
    """
    for code in names:
        combo.addItem(str(code))
        idx = combo.count() - 1
        combo.setItemData(idx, str(code), Qt.UserRole)
        combo.setItemData(idx, symbol_display_label(str(code)), Qt.ToolTipRole)


def _pin_side(pin: Pin, comp: Component) -> str:
    xs = sorted({round(float(p.position.x), 6) for p in comp.pins} or [0.0])
    if len(xs) <= 1:
        return "R"
    cx = float(pin.position.x)
    if abs(cx - xs[0]) < 0.01:
        return "L"
    if abs(cx - xs[-1]) < 0.01:
        return "R"
    return "R" if cx > (xs[0] + xs[-1]) / 2.0 else "L"


def _pin_label(pin: Pin, comp: Component) -> Tuple[str, str]:
    """Texto y lado ('L'/'R') de la etiqueta de un pin (convención schematic).

    Izquierda en la columna extrema izquierda; derecha en el resto. Para
    conectores de una columna todos van a la derecha pero el layout
    (``pin_label_layout``) garantiza separación vertical aunque el paso
    entre pines sea menor que el alto de la fuente.
    """
    side = _pin_side(pin, comp)
    label = f"{pin.number}:{pin.name}" if pin.name else f"{pin.number}"
    return label, side


# Separación vertical mínima entre etiquetas de pin en la misma columna (mm).
# 4.2 > paso típico 2.54 + alto de fuente 3pt (~2.2 mm): nunca se amontonan.
_PIN_LABEL_MIN_DY_MM = 4.2
# Margen horizontal: distancia pin → texto (mm). 5.4 despega la etiqueta
# del cuerpo del símbolo (stub 1.8 + halo 0.6 + aire), sin tocar vecinos.
_PIN_LABEL_MARGIN_X_MM = 5.4
# Holgura del halo que rodea cada etiqueta de pin (mm, por lado).
_PIN_LABEL_HALO_MM = 0.6


def pin_label_layout(
    comp: Component,
) -> Dict[str, Tuple[str, str, float, float]]:
    """Layout determinista sin solape: {number: (label, side, tx, ty_text)}.

    ``tx`` es el origen X del texto; ``ty_text`` la baseline Y. Las
    etiquetas de una misma columna comparten ``tx`` por lado y se
    reasignan a ``_PIN_LABEL_MIN_DY_MM`` cuando el paso real entre pines
    es menor (p. ej. pines a 2.54 mm con fuente de 3 pt ≈ 2.2 mm + halo).
    Si el pin tiene vecinos arriba/abajo en la misma columna con paso
    suficiente, la etiqueta queda centrada en el pin (sin desplazamiento).
    """
    result: Dict[str, Tuple[str, str, float, float]] = {}
    by_side: Dict[str, List[Pin]] = {"L": [], "R": []}
    for pin in comp.pins:
        _, side = _pin_label(pin, comp)
        by_side.setdefault(side, []).append(pin)
    for side, pins in by_side.items():
        ordered = sorted(pins, key=lambda p: (float(p.position.y), str(p.number)))
        ys = [float(p.position.y) for p in ordered]
        if len(ys) > 1:
            # Bloque centrado sobre los pines (sin deriva acumulativa).
            spread = _PIN_LABEL_MIN_DY_MM * (len(ys) - 1)
            if ys[-1] - ys[0] < spread:
                shift = (ys[0] + ys[-1]) / 2.0 - (ys[0] + spread / 2.0)
                ys = [y + shift for y in ys]
            for i in range(1, len(ys)):
                if ys[i] < ys[i - 1] + _PIN_LABEL_MIN_DY_MM:
                    ys[i] = ys[i - 1] + _PIN_LABEL_MIN_DY_MM
        for pin, cy in zip(ordered, ys):
            label, _s = _pin_label(pin, comp)
            cx = float(pin.position.x)
            w = text_width_mm(label, PIN_FONT_PT)
            tx = cx - _PIN_LABEL_MARGIN_X_MM - w if side == "L" else cx + _PIN_LABEL_MARGIN_X_MM
            result[str(pin.number)] = (label, side, tx, cy + 1.0)
    return result


def symbol_header_geometry(comp: Component) -> Tuple[str, str, float, float, float]:
    """(ref_text, value, baseline_ref, baseline_value, ancho) de la cabecera.

    Baselines relativas a ``r.top()``: ref a +5.5 y valor a +11.0, con
    holgura vertical real si hay valor (nunca se pisa con el cuerpo, que
    arranca en +12.5). ``ancho`` es el texto más ancho medido con métricas
    reales, para que el boundingRect lo contenga siempre.
    """
    ref_text = f"{comp.ref} {comp.symbol_name}".strip()
    value = str(comp.value or "")
    w = max(text_width_mm(ref_text, REF_FONT_PT),
            text_width_mm(value, VALUE_FONT_PT) if value else 0.0)
    return ref_text, value, 5.5, 11.0, w


def _component_item_for(editor, ref: str):
    """Item de escena de ``ref`` (helper para tests/drag)."""
    for item in editor.scene.items():
        if isinstance(item, _ComponentItem) and item.data(ROLE_REF) == ref:
            return item
    return None


# --- Net labels: geometría/dedupe compartidos (paint y tests) ---------------
NET_LABEL_CHAR_MM = 1.35
NET_LABEL_STUB_MM = 2.2   # largo de la línea de ancla desde el origen del label
NET_LABEL_H_MM = 2.6      # alto del fondo del texto


def net_label_anchor(net: NetLabel) -> Tuple[float, float]:
    return (float(net.position.x), float(net.position.y))


def net_label_stub_end(net: NetLabel) -> Tuple[float, float]:
    ax, ay = net_label_anchor(net)
    return (ax + NET_LABEL_STUB_MM, ay)


def net_label_text_rect(net: NetLabel) -> QRectF:
    ax, ay = net_label_anchor(net)
    ex = ax + NET_LABEL_STUB_MM
    w = max(text_width_mm(getattr(net, "name", "") or "", NET_LABEL_FONT_PT) + 0.6, 1.0)
    return QRectF(ex, ay - NET_LABEL_H_MM / 2.0, w, NET_LABEL_H_MM)


def net_label_key(net: NetLabel) -> Tuple[str, float, float]:
    ax, ay = net_label_anchor(net)
    return ((getattr(net, "name", "") or "").strip().upper(), round(ax, 3), round(ay, 3))


def dedupe_net_labels(nets) -> List[NetLabel]:
    """Descarta duplicados visuales exactos (mismo texto y misma ancla)."""
    seen: set = set()
    out: List[NetLabel] = []
    for n in nets or []:
        k = net_label_key(n)
        if k in seen:
            continue
        seen.add(k)
        out.append(n)
    return out


class _SelectionCommitMixin:
    """Commit seguro de un drag: nunca borra el ítem durante el evento.

    La selección llegaba a `refresh()` (scene.clear) dentro de
    mouseRelease/signal con el ítem aún en uso por Qt -> crashes al
    interactuar. Aquí solo se registra el desplazamiento; el commit
    ordenado lo hace `commit_pending_drag()` tras procesar el evento.
    """

    def _init_selection_commit(self) -> None:
        self._pending_drag = None  # (ref, Point2D)

    def _note_drag_from_item(self, item, model_pos: Point2D) -> None:
        try:
            new_pos = Point2D(round(float(item.pos().x()), 9),
                              round(float(item.pos().y()), 9))
        except Exception:
            return
        if new_pos != model_pos:
            self._pending_drag = (item.data(ROLE_REF), new_pos)

    def commit_pending_drag(self) -> bool:
        pending = getattr(self, "_pending_drag", None)
        self._pending_drag = None
        if not pending:
            return False
        ref, new_pos = pending
        if not ref:
            return False
        moved = self._apply_drag_position(ref, new_pos)  # implementado por subclase
        if moved is not None:
            self.refresh()
            self._emit_project_changed()
            self._focus_ref_after_drag(ref)
        return moved is not None


class _EditHistoryMixin:
    """Undo/redo por snapshots deepcopy del modelo + portapapeles interno.

    La subclase implementa ``_history_snapshot``/``_history_restore`` y los
    hooks de portapapeles; cada mutación llama ``_push_history()`` ANTES de
    tocar el modelo. Undo/redo restauran, refrescan y emiten projectChanged.
    """

    def _init_edit_history(self) -> None:
        self._undo_stack: list = []
        self._redo_stack: list = []
        self._clipboard_data = None
        self._history_suppress = False

    def _reset_edit_history(self) -> None:
        self._undo_stack = []
        self._redo_stack = []
        self._clipboard_data = None

    def can_undo(self) -> bool:
        return bool(getattr(self, "_undo_stack", None))

    def can_redo(self) -> bool:
        return bool(getattr(self, "_redo_stack", None))

    def _push_history(self) -> None:
        if getattr(self, "_history_suppress", False):
            return
        if not hasattr(self, "_undo_stack"):
            self._init_edit_history()
        self._undo_stack.append(copy.deepcopy(self._history_snapshot()))
        if len(self._undo_stack) > 200:
            self._undo_stack.pop(0)
        self._redo_stack.clear()

    def _restore_snapshot(self, snapshot) -> None:
        self._history_suppress = True
        try:
            self._history_restore(copy.deepcopy(snapshot))
        finally:
            self._history_suppress = False
        self.refresh()
        self._emit_project_changed()
        hook = getattr(self, "_after_history_restore", None)
        if hook is not None:
            hook()

    def undo(self) -> bool:
        if not getattr(self, "_undo_stack", None):
            return False
        current = copy.deepcopy(self._history_snapshot())
        previous = self._undo_stack.pop()
        self._redo_stack.append(current)
        self._restore_snapshot(previous)
        return True

    def redo(self) -> bool:
        if not getattr(self, "_redo_stack", None):
            return False
        current = copy.deepcopy(self._history_snapshot())
        nxt = self._redo_stack.pop()
        self._undo_stack.append(current)
        self._restore_snapshot(nxt)
        return True

    def copy_selection(self) -> bool:
        captured = self._clipboard_capture()
        if captured is None:
            return False
        self._clipboard_data = copy.deepcopy(captured)
        return True

    def cut_selection(self) -> bool:
        if not self.copy_selection():
            return False
        return bool(self.delete_selection())

    def paste_selection(self) -> bool:
        data = getattr(self, "_clipboard_data", None)
        if not data:
            return False
        kind, payload = data
        return bool(self._clipboard_paste(kind, copy.deepcopy(payload)))

    def has_clipboard(self) -> bool:
        return getattr(self, "_clipboard_data", None) is not None

    def handle_edit_shortcut(self, key, modifiers) -> bool:
        """Atajos Ctrl+Z/Y/C/X/V (+Ctrl+Shift+Z). True si se consumió.

        Llamar desde ``keyPressEvent`` ANTES de las teclas simples (R/W/P/S)
        y después de la guarda de foco en editor de texto (``_focus_is_text_editor``).
        """
        if not (modifiers & Qt.ControlModifier):
            return False
        shift = bool(modifiers & Qt.ShiftModifier)
        if key == Qt.Key_Z:
            if shift:
                return bool(self.redo())
            return bool(self.undo())
        if key == Qt.Key_Y:
            return bool(self.redo())
        if key == Qt.Key_C:
            return bool(self.copy_selection())
        if key == Qt.Key_X:
            return bool(self.cut_selection())
        if key == Qt.Key_V:
            return bool(self.paste_selection())
        return False


class _ComponentItem(QGraphicsRectItem):
    """Rectángulo del componente; pines rotan con el ítem (origen = posición)."""

    def __init__(self, component: Component, bounds: QRectF) -> None:
        super().__init__(bounds)
        self.component = component
        self.setCacheMode(QGraphicsItem.NoCache)
        self.setFlag(QGraphicsItem.ItemIsSelectable, True)
        # Sin ItemIsMovable: el drag lo hace solo el editor (snap + offset
        # de agarre). Con ambos, Qt y el editor movían el ítem a la vez
        # (doble desplazamiento / deformación al arrastrar).
        self.setData(ROLE_KIND, "component")
        self.setData(ROLE_REF, component.ref)
        self.setPos(float(component.position.x), float(component.position.y))
        self.setRotation(float(component.rotation_deg))
        self.setZValue(2)

    def paint(self, painter: QPainter, option, widget=None) -> None:  # type: ignore[override]
        comp = self.component
        painter.save()
        selected = bool(self.isSelected())
        r = self.rect()
        ink = (QColor(_CANVAS["schematic_selected"]) if selected
               else QColor(_CANVAS["schematic_ink"]))
        pen = QPen(ink, 0.55 if selected else 0.35)
        pen.setCosmetic(False)
        painter.setPen(pen)
        # Sin caja translúcida de fondo: el cuerpo del símbolo ES el dibujo;
        # la selección se marca solo con borde punteado exterior (no tapa).
        body_fill = QColor(_CANVAS["schematic_body_fill"])
        if not selected:
            body_fill.setAlpha(120)
            painter.setBrush(QBrush(body_fill))
        else:
            painter.setBrush(Qt.NoBrush)
        self._draw_body(painter, pen, r)
        painter.setBrush(Qt.NoBrush)
        if selected:
            sel_pen = QPen(QColor(_CANVAS["schematic_selected"]), 0.45, Qt.DashLine)
            sel_pen.setCosmetic(False)
            painter.setPen(sel_pen)
            painter.drawRect(r.adjusted(0.25, 0.25, -0.25, -0.25))
        ref_text, value_text, base_ref, base_value, _hw = symbol_header_geometry(comp)
        painter.setFont(QFont("SansSerif", REF_FONT_PT))
        painter.setPen(QPen(ink, 0.3))
        painter.drawText(r.topLeft() + QPointF(0.6, base_ref), ref_text)
        if value_text:
            painter.setFont(QFont("SansSerif", VALUE_FONT_PT))
            painter.drawText(r.topLeft() + QPointF(0.6, base_value), value_text)
        # Stubs a pines + puntos + etiquetas (lado por columna, sin solape).
        layout = pin_label_layout(comp)
        for pin in list(comp.pins):
            cx, cy = float(pin.position.x), float(pin.position.y)
            label, side, tx, ty_text = layout.get(
                str(pin.number), _pin_label(pin, comp) + (cx + 2.4, cy + 1.0))
            painter.setPen(QPen(QColor(_CANVAS["schematic_pin"]), 0.3))
            if side == "L":
                painter.drawLine(QPointF(cx, cy), QPointF(cx + 1.8, cy))
            else:
                painter.drawLine(QPointF(cx - 1.8, cy), QPointF(cx, cy))
            painter.setBrush(QBrush(QColor(_CANVAS["schematic_pin_dot"])))
            painter.setPen(QPen(QColor(_CANVAS["schematic_pin_dot"]), 0.15))
            painter.drawEllipse(QPointF(cx, cy), 0.55, 0.55)
            painter.setBrush(Qt.NoBrush)
            painter.setFont(QFont("SansSerif", PIN_FONT_PT))
            painter.setPen(QPen(QColor(_CANVAS["schematic_ink"]), 0.2))
            # Halo oscuro centrado en la baseline reasignada por el layout.
            halo = QColor(11, 18, 32, 160)
            painter.setPen(Qt.NoPen)
            painter.setBrush(QBrush(halo))
            painter.drawRect(QRectF(tx - _PIN_LABEL_HALO_MM, ty_text - 1.4 - _PIN_LABEL_HALO_MM,
                                    text_width_mm(label, PIN_FONT_PT) + 2.0 * _PIN_LABEL_HALO_MM,
                                    2.2 + 2.0 * _PIN_LABEL_HALO_MM))
            painter.setBrush(Qt.NoBrush)
            painter.setPen(QPen(QColor(_CANVAS["schematic_ink"]), 0.2))
            painter.drawText(QPointF(tx, ty_text), label)
        painter.restore()

    def _draw_body(self, painter: QPainter, pen: QPen, r: QRectF) -> None:
        name = (self.component.symbol_name or "").upper()
        xs = [float(p.position.x) for p in self.component.pins]
        ys = [float(p.position.y) for p in self.component.pins]
        if not xs:
            return
        x0, x1 = min(xs) + 1.8, max(xs) - 1.8
        if x1 - x0 < 4.0:
            x0, x1 = min(xs) - 1.0, max(xs) + 1.0
            if x1 - x0 < 4.0:
                c = (x0 + x1) / 2.0
                x0, x1 = c - 2.0, c + 2.0
        y_top, y_bot = r.top() + _SYMBOL_HEADER_MM, r.bottom() - 1.5
        if y_bot - y_top < 4.0:
            y_top, y_bot = min(ys) - 2.0, max(ys) + 3.0
        cy = (y_top + y_bot) / 2.0
        painter.setPen(pen)
        if name in ("R", "C", "D", "LED", "TVS", "TP", "L", "Y", "SW",
                    "DSCH", "DZ", "MTR", "FUSE") and len(xs) == 2 and abs(ys[0] - ys[1]) < 0.01:
            if name == "R":
                body = QPolygonF()
                x, y = x0, cy
                body.append(QPointF(x, y))
                x += 0.8
                up = True
                seg = max((x1 - x0 - 1.6) / 6.0, 0.2)
                for _ in range(6):
                    body.append(QPointF(x, y - 1.6 if up else y + 1.6))
                    x += seg
                    up = not up
                body.append(QPointF(x1, cy))
                painter.drawPolyline(body)
            elif name == "C":
                mx = (x0 + x1) / 2.0
                painter.drawLine(QPointF(x0, cy), QPointF(mx - 0.55, cy))
                painter.drawLine(QPointF(mx + 0.55, cy), QPointF(x1, cy))
                painter.drawLine(QPointF(mx - 0.55, cy - 2.2), QPointF(mx - 0.55, cy + 2.2))
                painter.drawLine(QPointF(mx + 0.55, cy - 2.2), QPointF(mx + 0.55, cy + 2.2))
            elif name == "TP":
                painter.drawEllipse(QPointF((x0 + x1) / 2, cy), 1.6, 1.6)
                painter.drawLine(QPointF(x0, cy), QPointF(x1, cy))
            elif name == "L":
                painter.drawLine(QPointF(x0, cy), QPointF(x0 + 0.8, cy))
                bumps = 4
                step = max((x1 - x0 - 1.6) / bumps, 0.4)
                for i in range(bumps):
                    painter.drawEllipse(QPointF(x0 + 0.8 + step * (i + 0.5), cy), step / 2.0, 1.8)
                painter.drawLine(QPointF(x1 - 0.8, cy), QPointF(x1, cy))
            elif name == "Y":  # cristal IEC: dos placas con ticks en los extremos
                mx = (x0 + x1) / 2.0
                painter.drawLine(QPointF(x0, cy), QPointF(mx - 0.55, cy))
                painter.drawLine(QPointF(mx + 0.55, cy), QPointF(x1, cy))
                for px in (mx - 0.55, mx + 0.55):
                    painter.drawLine(QPointF(px, cy - 2.2), QPointF(px, cy + 2.2))
                    painter.drawLine(QPointF(px - 0.7, cy - 2.2), QPointF(px + 0.7, cy - 2.2))
                    painter.drawLine(QPointF(px - 0.7, cy + 2.2), QPointF(px + 0.7, cy + 2.2))
            elif name == "SW":
                painter.drawLine(QPointF(x0, cy), QPointF(x0 + 0.8, cy))
                painter.drawLine(QPointF(x0 + 0.8, cy), QPointF(x1 - 0.8, cy - 2.4))
                painter.drawEllipse(QPointF(x0 + 0.8, cy), 0.45, 0.45)
                painter.drawEllipse(QPointF(x1 - 0.8, cy), 0.45, 0.45)
                painter.drawLine(QPointF(x1 - 0.8, cy), QPointF(x1, cy))
            elif name == "FUSE":
                painter.drawRect(QRectF(x0 + 0.8, cy - 1.4, max(x1 - x0 - 1.6, 1.0), 2.8))
                painter.drawLine(QPointF(x0, cy), QPointF(x0 + 0.8, cy))
                painter.drawLine(QPointF(x1 - 0.8, cy), QPointF(x1, cy))
            elif name == "MTR":
                painter.drawEllipse(QPointF((x0 + x1) / 2, cy), max((x1 - x0) / 4.0, 1.5), 2.4)
                painter.setFont(QFont("SansSerif", 3.5))
                painter.drawText(QPointF((x0 + x1) / 2 - 0.9, cy + 1.2), "M")
            else:  # D / LED / TVS / DSCH / DZ
                mx = (x0 + x1) / 2.0
                painter.drawLine(QPointF(x0, cy), QPointF(mx - 1.8, cy))
                painter.drawLine(QPointF(mx + 1.8, cy), QPointF(x1, cy))
                tri = QPolygonF([QPointF(mx - 1.8, cy - 2.2), QPointF(mx - 1.8, cy + 2.2),
                                 QPointF(mx + 1.8, cy)])
                painter.drawPolygon(tri)
                painter.drawLine(QPointF(mx + 1.8, cy - 2.2), QPointF(mx + 1.8, cy + 2.2))
                painter.setFont(QFont("SansSerif", 3.5))
                painter.drawText(QPointF(mx - 1.0, cy - 2.8), "+")
                if name == "DZ":
                    painter.drawLine(QPointF(mx + 1.8, cy - 2.2), QPointF(mx + 2.6, cy - 2.8))
                    painter.drawLine(QPointF(mx + 1.8, cy + 2.2), QPointF(mx + 2.6, cy + 2.8))
                if name == "LED":
                    for ax0, ay0 in ((mx - 0.6, cy - 3.4), (mx + 0.8, cy - 3.4)):
                        ax1, ay1 = ax0 + 1.6, ay0 - 1.2
                        painter.drawLine(QPointF(ax0, ay0), QPointF(ax1, ay1))
                        painter.drawLine(QPointF(ax1, ay1), QPointF(ax1 - 1.0, ay1))
                        painter.drawLine(QPointF(ax1, ay1), QPointF(ax1, ay1 + 1.0))
                if name == "TVS":
                    painter.drawLine(QPointF(mx + 1.8, cy - 2.2), QPointF(mx + 2.8, cy - 2.2))
                    painter.drawLine(QPointF(mx + 1.8, cy + 2.2), QPointF(mx + 2.8, cy + 2.2))
            return
        if name in ("Q", "MOSFET") and len(xs) >= 3:
            pins_by_num = {str(p.number): p for p in self.component.pins}
            if name == "Q":
                base = pins_by_num.get("1")
                emit = pins_by_num.get("2")
                coll = pins_by_num.get("3")
                bx = x0 + 0.6
                ex = x1 - 1.0
                ey_top = y_top + 2.0
                ey_bot = y_bot - 2.0
                ey_mid = cy if coll is not None else ey_top
                painter.drawLine(QPointF(bx, y_top), QPointF(bx, y_bot))
                painter.drawLine(QPointF(x0, cy), QPointF(bx, cy))
                if coll is not None:
                    painter.drawLine(QPointF(bx, ey_top), QPointF(ex, ey_top))
                if emit is not None:
                    ey = ey_bot
                    painter.drawLine(QPointF(bx, ey), QPointF(ex, ey))
                    arrow = QPolygonF([QPointF(ex, ey), QPointF(ex - 1.4, ey - 0.7),
                                       QPointF(ex - 1.4, ey + 0.7)])
                    painter.drawPolygon(arrow)
                    painter.drawLine(QPointF(ex, ey), QPointF(x1, ey))
                if coll is not None:
                    painter.drawLine(QPointF(ex, ey_top), QPointF(x1, ey_top))
                _ = (base, ey_mid)
            else:  # MOSFET: gate aislado, canal S/D y flecha en fuente.
                gate_x = x0 + 0.6
                chan_x = gate_x + 1.4
                painter.drawLine(QPointF(gate_x, y_top), QPointF(gate_x, y_bot))
                painter.drawLine(QPointF(x0, cy), QPointF(gate_x, cy))
                painter.drawLine(QPointF(chan_x, y_top + 2.0), QPointF(chan_x, y_bot - 2.0))
                painter.drawLine(QPointF(chan_x, y_top + 2.0), QPointF(x1 - 1.0, y_top + 2.0))
                painter.drawLine(QPointF(chan_x, y_bot - 2.0), QPointF(x1 - 1.0, y_bot - 2.0))
                sy = y_bot - 2.0
                arrow = QPolygonF([QPointF(chan_x + 1.4, sy), QPointF(chan_x + 1.4, sy - 0.7),
                                   QPointF(chan_x + 2.6, sy - 0.35), QPointF(chan_x + 1.4, sy + 0.7)])
                painter.drawPolygon(arrow)
                painter.drawLine(QPointF(x1 - 1.0, sy), QPointF(x1, sy))
                # Body diode estilizado entre S y D (canal N).
                dy = cy + 3.2
                tri = QPolygonF([QPointF(chan_x + 0.8, dy - 0.7), QPointF(chan_x + 0.8, dy + 0.7),
                                 QPointF(chan_x + 2.0, dy)])
                painter.drawPolygon(tri)
                painter.drawLine(QPointF(chan_x + 2.0, dy - 0.7), QPointF(chan_x + 2.0, dy + 0.7))
            return
        if name in ("OPAMP", "COMP"):
            # Triángulo clásico: entradas a la izquierda, salida en el ápice.
            tri = QPolygonF([QPointF(x0, y_top), QPointF(x0, y_bot),
                             QPointF(x1, cy)])
            painter.drawPolygon(tri)
            return
        # IC / conector / regulador: caja con borde.
        painter.drawRect(QRectF(x0, y_top, max(x1 - x0, 1.0), max(y_bot - y_top, 1.0)))


class _NetLabelItem(QGraphicsRectItem):
    """Etiqueta de red: ancla en el origen + stub + fondo con texto asociado.

    El origen del ítem ES la posición del ``NetLabel`` en el modelo; el
    texto nunca queda suelto ni duplicado: ``refresh`` dibuja una sola
    vez por (texto, ancla) vía ``dedupe_net_labels``.
    """

    def __init__(self, net: NetLabel, index: int) -> None:
        rect = net_label_text_rect(net)
        super().__init__(QRectF(
            NET_LABEL_STUB_MM, -NET_LABEL_H_MM / 2.0, rect.width(), rect.height()))
        self.net_label = net
        self.setCacheMode(QGraphicsItem.NoCache)
        self.setPos(float(net.position.x), float(net.position.y))
        self.setFlag(QGraphicsItem.ItemIsSelectable, True)
        self.setData(ROLE_KIND, "net_label")
        self.setData(ROLE_INDEX, index)
        self.setZValue(3)
        # Hit-area: incluye el stub desde la ancla para agarrar fácil.
        self.setRect(QRectF(0.0, -NET_LABEL_H_MM / 2.0,
                            NET_LABEL_STUB_MM + rect.width(), rect.height()))

    def paint(self, painter: QPainter, option, widget=None) -> None:  # type: ignore[override]
        painter.save()
        ink = QColor(_CANVAS["schematic_selected"]) if self.isSelected() else QColor(_CANVAS["net_label"])
        # Stub de ancla: línea corta que une el origen con el fondo del texto.
        _stub_pen = QPen(ink, 0.35); _stub_pen.setCosmetic(False)
        painter.setPen(_stub_pen)
        painter.drawLine(QPointF(0.0, 0.0), QPointF(NET_LABEL_STUB_MM, 0.0))
        bg = QRectF(NET_LABEL_STUB_MM, -NET_LABEL_H_MM / 2.0,
                    max(text_width_mm(self.net_label.name or "", NET_LABEL_FONT_PT) + 0.6, 1.0),
                    NET_LABEL_H_MM)
        painter.setBrush(QBrush(QColor(11, 18, 32, 190)))
        _bg_pen = QPen(ink, 0.3); _bg_pen.setCosmetic(False)
        painter.setPen(_bg_pen)
        painter.drawRect(bg)
        painter.setBrush(Qt.NoBrush)
        painter.setFont(QFont("SansSerif", NET_LABEL_FONT_PT))
        painter.setPen(QPen(ink, 0.2))
        painter.drawText(QPointF(bg.left() + 0.3, bg.center().y() + 1.0),
                         self.net_label.name or "")
        painter.restore()


class SchematicScene(QGraphicsScene):
    """Escena con grilla visible; delega el mouse al editor dueño."""

    def __init__(self, editor: "SchematicEditor") -> None:
        super().__init__()
        self._editor = editor

    def drawBackground(self, painter: QPainter, rect: QRectF) -> None:  # type: ignore[override]
        super().drawBackground(painter, rect)
        editor = self._editor
        if editor is None or not editor.show_grid:
            return
        step = float(editor.grid_mm)
        # Grilla sobria sobre azul-noche: fina cada paso, marcada cada 5.
        minor = QPen(QColor(_CANVAS["grid_minor"]), 0.05)
        major = QPen(QColor(_CANVAS["grid_major"]), 0.08)
        left = math.floor(rect.left() / step) * step
        top = math.floor(rect.top() / step) * step
        idx = int(round(left / step)) if step else 0
        x = left
        while x <= rect.right():
            painter.setPen(major if idx % 5 == 0 else minor)
            painter.drawLine(QPointF(x, rect.top()), QPointF(x, rect.bottom()))
            x = round(x + step, 9)
            idx += 1
        idx = int(round(top / step)) if step else 0
        y = top
        while y <= rect.bottom():
            painter.setPen(major if idx % 5 == 0 else minor)
            painter.drawLine(QPointF(rect.left(), y), QPointF(rect.right(), y))
            y = round(y + step, 9)
            idx += 1


class SchematicEditor(_SelectionCommitMixin, _EditHistoryMixin, QWidget):
    """Canvas de esquemático: componentes, cables y etiquetas sobre ``Project``.

    Seriales: ``projectChanged`` tras toda mutación; ``componentSelected``
    con el componente (o ``None``); ``selectionChanged``. Los modos de
    colocación se arman con los widgets (``symbol_combo``,
    ``net_label_name_edit``) o programáticamente.
    """

    projectChanged = Signal(object)
    componentSelected = Signal(object)
    selectionChanged = Signal()
    wireSelected = Signal(object)
    netLabelSelected = Signal(object)

    def __init__(self, project: Optional[Project] = None,
                 grid_mm: float = DEFAULT_GRID_MM,
                 parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        if grid_mm <= 0:
            raise ValueError("grid_mm debe ser > 0.")
        self._grid_mm = float(grid_mm)
        self._show_grid = True
        self._snap_to_grid = True
        self._snap_to_pins = True
        self._mode = EditorMode.SELECT
        self._project: Optional[Project] = None
        self._highlighted_refs: set = set()
        self._highlight_point: Optional[Point2D] = None
        self._pending_wire_start: Optional[Point2D] = None
        self._wire_preview: Optional[QGraphicsPathItem] = None
        self._updating = False
        self._panning = False
        self._pan_last = None
        self._ref_counters: Dict[str, int] = {}
        self._init_selection_commit()
        self._init_edit_history()
        self._armed_symbol: Optional[str] = None
        self._fine_rotation_step_deg = FINE_ROTATION_STEP_DEG

        self.scene = SchematicScene(self)
        self.scene.setBackgroundBrush(QBrush(QColor(_CANVAS["background"])))
        self.view = QGraphicsView(self.scene, self)
        self.view.setRenderHint(QPainter.Antialiasing)
        self.view.setDragMode(QGraphicsView.RubberBandDrag)
        self.view.setTransformationAnchor(QGraphicsView.AnchorUnderMouse)
        self.view.setResizeAnchor(QGraphicsView.AnchorUnderMouse)
        # Los eventos reales llegan al viewport de la vista (hija), no a este
        # contenedor: sin eventFilter, drag/rueda nunca verían el mouse real.
        self.view.viewport().installEventFilter(self)
        self._wire_path: List[Point2D] = []
        self._dragging = False

        self.symbol_combo = QComboBox()
        _fill_symbol_combo(self.symbol_combo, list_symbols())
        self.symbol_combo.setToolTip(tr("sch.symbol.tooltip"))
        self.symbol_filter_edit = QLineEdit()
        self.symbol_filter_edit.setPlaceholderText(tr("sch.filter.placeholder"))
        self.symbol_filter_edit.setToolTip(tr("sch.filter.tooltip"))
        self.symbol_category_combo = QComboBox()
        self.symbol_category_combo.addItems([tr("sch.category.all")] + list_symbol_categories())
        self.symbol_category_combo.setToolTip(tr("sch.category.tooltip"))
        self.symbol_filter_edit.textChanged.connect(self._refilter_symbols)
        self.symbol_category_combo.currentTextChanged.connect(
            lambda _t: self._refilter_symbols())
        self.symbol_info_label = QLabel("")
        self.symbol_combo.currentTextChanged.connect(self._on_symbol_choice)
        # Doble clic en el selector/buscador: coloca directo (arma + foco al canvas).
        self.symbol_combo.view().installEventFilter(self)
        self.symbol_combo.installEventFilter(self)
        self.net_label_name_edit = QLineEdit("GND")
        self.wire_net_name_edit = QLineEdit()
        self.wire_net_name_edit.setPlaceholderText(tr("sch.wire_net.placeholder"))
        self.grid_spin = QDoubleSpinBox()
        self.grid_spin.setRange(0.05, 50.0)
        self.grid_spin.setDecimals(3)
        self.grid_spin.setValue(self._grid_mm)
        self.grid_check = QCheckBox(tr("sch.grid"))
        self.grid_check.setChecked(True)
        self.snap_grid_check = QCheckBox(tr("sch.snap_grid"))
        self.snap_grid_check.setChecked(True)
        self.snap_pins_check = QCheckBox(tr("sch.snap_pins"))
        self.snap_pins_check.setChecked(True)
        self.rotate_btn = QPushButton(tr("sch.rotate"))
        self.rotate_btn.setToolTip(tr("sch.rotate"))
        self._fine_step_label = QLabel(tr("sch.fine_step"))
        self.fine_rotation_spin = QDoubleSpinBox()
        self.fine_rotation_spin.setRange(0.1, 90.0)
        self.fine_rotation_spin.setDecimals(1)
        self.fine_rotation_spin.setSuffix("°")
        self.fine_rotation_spin.setValue(FINE_ROTATION_STEP_DEG)
        self.fine_rotation_spin.setToolTip(tr("sch.fine_step.tooltip"))
        self.delete_btn = QPushButton(tr("sch.delete"))
        self.delete_btn.setToolTip(tr("sch.delete"))
        self.select_mode_btn = QPushButton(tr("sch.select_mode"))
        self.select_mode_btn.setToolTip(tr("sch.select_mode"))
        self.component_mode_btn = QPushButton(tr("sch.component_mode"))
        self.component_mode_btn.setToolTip(tr("sch.component_mode.tooltip"))
        self.wire_mode_btn = QPushButton(tr("sch.wire_mode"))
        self.wire_mode_btn.setToolTip(tr("sch.wire_mode"))
        self.net_label_mode_btn = QPushButton(tr("sch.net_label_mode"))
        self.net_label_mode_btn.setToolTip(tr("sch.net_label_mode.tooltip"))
        self.orthogonal_check = QCheckBox(tr("sch.orthogonal"))
        self.orthogonal_check.setChecked(True)
        self.orthogonal_check.setToolTip(tr("sch.orthogonal.tooltip"))
        self.orthogonal_check.toggled.connect(self.set_orthogonal)
        self.mode_label = QLabel(tr("sch.mode.default"))
        self.mode_label.setObjectName("MutedHint")
        self.mode_label.setToolTip(tr("sch.mode.tooltip"))
        self._grid_mm_label = QLabel(tr("sch.grid_mm"))
        self._wire_net_label = QLabel(tr("sch.wire_net_label"))

        toolbar = QHBoxLayout()
        toolbar.setContentsMargins(6, 4, 6, 4)
        toolbar.setSpacing(6)
        toolbar.addWidget(self.symbol_filter_edit)
        toolbar.addWidget(self.symbol_category_combo)
        toolbar.addWidget(self.symbol_combo)
        toolbar.addWidget(self.symbol_info_label)
        toolbar.addWidget(self.component_mode_btn)
        toolbar.addWidget(self.wire_mode_btn)
        toolbar.addWidget(self.net_label_name_edit)
        toolbar.addWidget(self.net_label_mode_btn)
        # select_mode_btn / rotate_btn / delete_btn: ver nota de deduplicación.
        toolbar.addWidget(self._grid_mm_label)
        toolbar.addWidget(self.grid_spin)
        toolbar.addWidget(self.grid_check)
        toolbar.addWidget(self.snap_grid_check)
        toolbar.addWidget(self.snap_pins_check)
        toolbar.addWidget(self.orthogonal_check)
        toolbar.addWidget(self._fine_step_label)
        toolbar.addWidget(self.fine_rotation_spin)
        toolbar.addWidget(self.mode_label)
        # Sin redundancia en el layout visible: Seleccionar/Rotar/Borrar ya
        # cubren el flujo con Esc/R/Supr; quedan accesibles programáticamente
        # (atributos), creados pero nunca añadidos a la barra. (Nunca
        # removeWidget+hide antes de setWidget en un QScrollArea: segfault
        # verificado en PySide6 con widget huérfano reparentado.)
        for _dup in (self.select_mode_btn, self.rotate_btn, self.delete_btn):
            _dup.hide()
        self._toolbar_dups = (self.select_mode_btn, self.rotate_btn,
                              self.delete_btn)
        self.toolbar_scroll = QScrollArea()
        _tb_widget = QWidget()
        _tb_widget.setLayout(toolbar)
        self.toolbar_scroll.setWidget(_tb_widget)
        self.toolbar_scroll.setWidgetResizable(True)
        self.toolbar_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.toolbar_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.toolbar_scroll.setFixedHeight(44)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(6)
        layout.addWidget(self.toolbar_scroll)
        # Net del cable en la misma fila de scroll (no aplasta el canvas).
        self._net_row = QHBoxLayout()
        self._net_row.setContentsMargins(6, 0, 6, 0)
        self._net_row.setSpacing(6)
        self._net_row.addWidget(self._wire_net_label)
        self._net_row.addWidget(self.wire_net_name_edit)
        layout.addLayout(self._net_row)
        layout.addWidget(self.view, 1)
        # Sin tooltip largo en el viewport: con el mouse quieto/lento Qt lo
        # mostraba y quedaba colgado sobre el canvas. Los atajos viven en el
        # menú de acciones y en tooltips breves de botones (toolbar).
        self.setLayout(layout)

        self.grid_spin.valueChanged.connect(self._on_grid_spin)
        self.grid_check.toggled.connect(self.set_show_grid)
        self.snap_grid_check.toggled.connect(self.set_snap_to_grid)
        self.snap_pins_check.toggled.connect(self.set_snap_to_pins)
        self.fine_rotation_spin.valueChanged.connect(self.set_fine_rotation_step_deg)
        self.rotate_btn.clicked.connect(lambda: self.rotate_selected(self.fine_rotation_step_deg))
        self.delete_btn.clicked.connect(self.delete_selection)
        self.select_mode_btn.clicked.connect(lambda: self.set_mode(EditorMode.SELECT))
        self.component_mode_btn.clicked.connect(
            lambda: self.set_mode(EditorMode.PLACE_COMPONENT))
        self.wire_mode_btn.clicked.connect(
            lambda: self.set_mode(EditorMode.PLACE_WIRE))
        self.net_label_mode_btn.clicked.connect(
            lambda: self.set_mode(EditorMode.PLACE_NET_LABEL))
        self.scene.selectionChanged.connect(self._on_scene_selection_changed)

        if project is not None:
            self.set_project(project)

    # -- propiedades ------------------------------------------------------------
    @property
    def project(self) -> Optional[Project]:
        return self._project

    @property
    def grid_mm(self) -> float:
        return self._grid_mm

    @property
    def fine_rotation_step_deg(self) -> float:
        return float(getattr(self, "_fine_rotation_step_deg", FINE_ROTATION_STEP_DEG))

    def set_fine_rotation_step_deg(self, step_deg: float) -> float:
        step = float(step_deg)
        if not math.isfinite(step) or step <= 0:
            raise ValueError("El paso fino de rotación debe ser > 0.")
        self._fine_rotation_step_deg = step
        if not self._updating:
            self._updating = True
            try:
                self.fine_rotation_spin.setValue(step)
            finally:
                self._updating = False
        return step

    @property
    def show_grid(self) -> bool:
        return self._show_grid

    @property
    def snap_to_grid(self) -> bool:
        return self._snap_to_grid

    @property
    def snap_to_pins(self) -> bool:
        return self._snap_to_pins

    @property
    def mode(self) -> EditorMode:
        return self._mode

    @property
    def schematic(self):
        return self._project.schematic if self._project is not None else None

    def set_show_grid(self, visible: bool) -> None:
        self._show_grid = bool(visible)
        if not self._updating:
            self._updating = True
            try:
                self.grid_check.setChecked(self._show_grid)
            finally:
                self._updating = False
        self.scene.update()

    def set_snap_to_grid(self, enabled: bool) -> None:
        self._snap_to_grid = bool(enabled)
        if not self._updating:
            self._updating = True
            try:
                self.snap_grid_check.setChecked(self._snap_to_grid)
            finally:
                self._updating = False

    def set_snap_to_pins(self, enabled: bool) -> None:
        self._snap_to_pins = bool(enabled)
        if not self._updating:
            self._updating = True
            try:
                self.snap_pins_check.setChecked(self._snap_to_pins)
            finally:
                self._updating = False

    def set_grid_mm(self, grid_mm: float) -> None:
        if grid_mm <= 0:
            raise ValueError("grid_mm debe ser > 0.")
        self._grid_mm = float(grid_mm)
        if not self._updating:
            self._updating = True
            try:
                self.grid_spin.setValue(self._grid_mm)
            finally:
                self._updating = False
        self.scene.update()

    def _on_grid_spin(self, value: float) -> None:
        if self._updating:
            return
        self.set_grid_mm(float(value))

    # -- ortogonal / filtro / modo ------------------------------------------------
    _orthogonal = True

    def set_orthogonal(self, enabled: bool) -> None:
        self._orthogonal = bool(enabled)
        if not self._updating:
            self._updating = True
            try:
                self.orthogonal_check.setChecked(self._orthogonal)
            finally:
                self._updating = False

    @property
    def orthogonal(self) -> bool:
        return bool(getattr(self, "_orthogonal", True))

    def _orthogonalize(self, start: Point2D, end: Point2D) -> Point2D:
        """Ajusta ``end`` a horizontal/vertical (eje dominante) desde ``start``."""
        if not self.orthogonal:
            return end
        dx, dy = end.x - start.x, end.y - start.y
        if abs(dx) >= abs(dy):
            return Point2D(end.x, start.y)
        return Point2D(start.x, end.y)

    def _orthogonal_elbow(self, start: Point2D, end: Point2D) -> Optional[Point2D]:
        """Codo único o ``None`` según la *dirección* del tramo (no inyecta).

        - Sin ``Ortogonal``: ``None`` (tramo directo clic → clic).
        - Tramo ya alineado (horizontal/vertical): ``None``.
        - Desde un pin: primer tramo **horizontal hacia afuera** del cuerpo
          (izquierda en columna izquierda, derecha en el resto); nunca
          dobla hacia arriba/abajo como primer paso.
        - Entre vértices ya colocados (punto vacío): horizontal primero
          hacia ``end.x`` y luego vertical. Nunca baja en vertical desde
          el vértice clicado por dominancia del dy al mover el mouse
          (caída automática); el vértice queda como origen exacto del
          tramo y el único codo es ``(end.x, start.y)``.
        """
        if not self.orthogonal or start == end:
            return None
        dx, dy = end.x - start.x, end.y - start.y
        if abs(dx) < 1e-9 or abs(dy) < 1e-9:
            return None
        is_first_vertex = (len(self._wire_path) <= 1
                           and self._pending_wire_start is not None
                           and start == self._pending_wire_start)
        if is_first_vertex and self._project is not None:
            for comp in self._project.schematic.components:
                for pin in comp.pins:
                    if compute_pin_absolute_position(comp, pin) == start:
                        out_dx = -1.0 if _pin_side(pin, comp) == "L" else 1.0
                        return (Point2D(end.x, start.y) if dx * out_dx > 0
                                else Point2D(start.x, end.y))
        # Horizontal-primero siempre (pin y punto vacío): el primer tramo
        # sale en horizontal desde ``start`` exacto; jamás vertical desde
        # el clic por dominancia de dy (ej. (30,10)->(33,30) no debe bajar
        # a (30,30) antes de avanzar).
        return Point2D(end.x, start.y)

    def _refilter_symbols(self) -> None:
        keep = self.symbol_combo.currentText()
        cat = self.symbol_category_combo.currentText()
        results = search_symbols(
            self.symbol_filter_edit.text(),
            category=None if cat in ("",) + tuple(CATEGORY_ALL_VALUES) else cat)
        self._updating = True
        try:
            self.symbol_combo.clear()
            _fill_symbol_combo(self.symbol_combo, results)
            idx = self.symbol_combo.findText(keep)
            if idx >= 0:
                self.symbol_combo.setCurrentIndex(idx)
        finally:
            self._updating = False
        self._suppress_symbol_autoarm = True
        try:
            self._on_symbol_choice(self.symbol_combo.currentText())
        finally:
            self._suppress_symbol_autoarm = False

    def arm_current_symbol(self, name: Optional[str] = None) -> Optional[str]:
        """Arma el símbolo elegido para colocarlo con un clic en el canvas."""
        symbol = name or self.symbol_combo.currentText()
        if not symbol:
            return None
        self._armed_symbol = symbol
        self.set_mode(EditorMode.PLACE_COMPONENT)
        return symbol

    armed_symbol = arm_current_symbol

    def _on_symbol_choice(self, name: str) -> None:
        if not name:
            self.symbol_info_label.setText("")
            return
        try:
            sym = get_symbol(name)
        except KeyError:
            self.symbol_info_label.setText("")
            return
        self._armed_symbol = sym.name
        # Elección manual del usuario: armar colocación directa en el canvas
        # (sin exigir segundo clic en "Componente (P)"). El filtro programático
        # usa _updating/_suppress_symbol_autoarm como guarda.
        if not getattr(self, "_updating", False) and not getattr(
                self, "_suppress_symbol_autoarm", False):
            self.set_mode(EditorMode.PLACE_COMPONENT)
            try:
                self.view.viewport().setFocus()
            except Exception:
                pass
        roles = ", ".join(sorted({p.role.value for p in sym.pins
                                   if p.role is not ControlRole.UNSPECIFIED}))
        self.symbol_info_label.setText(
            f"{symbol_display_label(sym.name)} · {sym.default_footprint_name or '—'}"
            + (f" · {roles}" if roles else ""))

    def set_mode(self, mode: EditorMode) -> None:
        self._mode = EditorMode(mode)
        self._cancel_wire_preview()
        self.view.setDragMode(
            QGraphicsView.RubberBandDrag if self._mode is EditorMode.SELECT
            else QGraphicsView.NoDrag)
        labels = {
            EditorMode.SELECT: tr("sch.mode.select"),
            EditorMode.PLACE_COMPONENT: tr("sch.mode.place_component"),
            EditorMode.PLACE_WIRE: tr("sch.mode.place_wire"),
            EditorMode.PLACE_NET_LABEL: tr("sch.mode.place_net_label"),
        }
        if hasattr(self, "mode_label"):
            self.mode_label.setText(labels.get(self._mode, tr("sch.mode.default")))

    def retranslate_ui(self) -> None:
        """Re-aplica el idioma actual conservando selección y filtros."""
        self.symbol_combo.setToolTip(tr("sch.symbol.tooltip"))
        self.symbol_filter_edit.setPlaceholderText(tr("sch.filter.placeholder"))
        self.symbol_filter_edit.setToolTip(tr("sch.filter.tooltip"))
        self.symbol_category_combo.setToolTip(tr("sch.category.tooltip"))
        self.wire_net_name_edit.setPlaceholderText(tr("sch.wire_net.placeholder"))
        self.grid_check.setText(tr("sch.grid"))
        self.snap_grid_check.setText(tr("sch.snap_grid"))
        self.snap_pins_check.setText(tr("sch.snap_pins"))
        self.rotate_btn.setText(tr("sch.rotate"))
        self.rotate_btn.setToolTip(tr("sch.rotate"))
        self.delete_btn.setText(tr("sch.delete"))
        self.delete_btn.setToolTip(tr("sch.delete"))
        self.select_mode_btn.setText(tr("sch.select_mode"))
        self.select_mode_btn.setToolTip(tr("sch.select_mode"))
        self.component_mode_btn.setText(tr("sch.component_mode"))
        self.component_mode_btn.setToolTip(tr("sch.component_mode.tooltip"))
        self.wire_mode_btn.setText(tr("sch.wire_mode"))
        self.wire_mode_btn.setToolTip(tr("sch.wire_mode"))
        self.net_label_mode_btn.setText(tr("sch.net_label_mode"))
        self.net_label_mode_btn.setToolTip(tr("sch.net_label_mode.tooltip"))
        self.orthogonal_check.setText(tr("sch.orthogonal"))
        self.orthogonal_check.setToolTip(tr("sch.orthogonal.tooltip"))
        self._fine_step_label.setText(tr("sch.fine_step"))
        self.fine_rotation_spin.setToolTip(tr("sch.fine_step.tooltip"))
        self.mode_label.setToolTip(tr("sch.mode.tooltip"))
        self._grid_mm_label.setText(tr("sch.grid_mm"))
        self._wire_net_label.setText(tr("sch.wire_net_label"))
        pass  # viewport sin tooltip (ver __init__)
        # Centinela "Todas/All": solo cambia el texto visible.
        if self.symbol_category_combo.count():
            self.symbol_category_combo.setItemText(0, tr("sch.category.all"))
        self.set_mode(self._mode)

    # -- snap -------------------------------------------------------------------
    def snap_position(self, point: Point2D,
                      exclude_ref: Optional[str] = None) -> Point2D:
        """Pin (<= tolerancia) gana; si no, grilla; si no, crudo redondeado."""
        if self._project is not None and self._snap_to_pins:
            best: Optional[Point2D] = None
            best_dist = PIN_SNAP_TOLERANCE_MM
            for comp in self._project.schematic.components:
                if comp.ref == exclude_ref:
                    continue
                for pin in comp.pins:
                    abs_pos = compute_pin_absolute_position(comp, pin)
                    dist = math.hypot(point.x - abs_pos.x, point.y - abs_pos.y)
                    if dist <= best_dist:
                        best, best_dist = abs_pos, dist
            if best is not None:
                return best
        if self._snap_to_grid:
            return snap_point_to_grid(point, self._grid_mm)
        return Point2D(round(float(point.x), 9), round(float(point.y), 9))

    def pin_absolute_positions(self, ref: str) -> Dict[str, Point2D]:
        comp = self.get_component(ref)
        if comp is None:
            return {}
        return {pin.number: compute_pin_absolute_position(comp, pin)
                for pin in comp.pins}


    # -- proyecto / render ------------------------------------------------------
    def set_project(self, project: Optional[Project]) -> None:
        self._project = project
        self._highlighted_refs = set()
        self._highlight_point = None
        self._cancel_wire_preview()
        self._reset_edit_history()
        self._seed_ref_counters()
        self.refresh()

    def refresh(self) -> None:
        """Reconstruye la escena desde el modelo (única fuente de verdad)."""
        # Preserva la selección a través de la reconstrucción (fix sync panel).
        keep_ref = None
        try:
            sel = self.selected_component()
            keep_ref = sel.ref if sel is not None else None
        except Exception:
            keep_ref = None
        self._cancel_wire_preview()
        self._updating = True
        try:
            self.scene.clear()
            if self._project is None:
                self.scene.selectionChanged.disconnect(
                    self._on_scene_selection_changed)
                self.scene.selectionChanged.connect(
                    self._on_scene_selection_changed)
                return
            sch = self._project.schematic
            for idx, wire in enumerate(sch.wires):
                item = QGraphicsLineItem(float(wire.start.x), float(wire.start.y),
                                         float(wire.end.x), float(wire.end.y))
                item.setPen(QPen(QColor(_CANVAS["schematic_wire"]), 0.25))
                item.setFlag(QGraphicsItem.ItemIsSelectable, True)
                item.setData(ROLE_KIND, "wire")
                item.setData(ROLE_INDEX, idx)
                item.setZValue(1)
                self.scene.addItem(item)
            for comp in sch.components:
                item = _ComponentItem(comp, self._component_bounds(comp))
                if comp.ref in self._highlighted_refs:
                    item.setPen(QPen(QColor(_CANVAS["schematic_highlight"]), 0.6))
                    item.setBrush(QBrush(QColor(255, 107, 122, 55)))
                self.scene.addItem(item)
            for label in dedupe_net_labels(sch.net_labels):
                # Índice real en el modelo (dedupe visual no muta el modelo).
                idx = sch.net_labels.index(label)
                self.scene.addItem(_NetLabelItem(label, idx))
            self._add_highlight_marker()
        finally:
            self._updating = False
        if keep_ref:
            self._updating = True
            try:
                for item in self.scene.items():
                    if isinstance(item, _ComponentItem) and item.data(ROLE_REF) == keep_ref:
                        item.setSelected(True)
                        break
            finally:
                self._updating = False

    @staticmethod
    def _component_bounds(comp: Component) -> QRectF:
        if not comp.pins:
            return QRectF(-_BOUND_MARGIN_MM, -_BOUND_MARGIN_MM,
                          2 * _BOUND_MARGIN_MM, 2 * _BOUND_MARGIN_MM)
        xs = [p.position.x for p in comp.pins]
        ys = [p.position.y for p in comp.pins]
        min_x, max_x = min(xs) - 2.0, max(xs) + 2.0
        # Incluye el ancho REAL medido de pin labels y de la cabecera
        # ref/valor: si el texto queda fuera del rect, Qt no daña esa zona
        # al rotar/borrar y quedan fragmentos/carteles en el canvas.
        max_y = max(ys) + 3.0
        layout = pin_label_layout(comp)
        for pin in comp.pins:
            label, side, tx, ty_text = layout[str(pin.number)]
            if side == "L":
                min_x = min(min_x, tx - _PIN_LABEL_HALO_MM - 0.3)
            else:
                max_x = max(max_x, tx + text_width_mm(label, PIN_FONT_PT)
                            + _PIN_LABEL_HALO_MM + 0.3)
            max_y = max(max_y, ty_text + 1.2 + _PIN_LABEL_HALO_MM)
        _ref_text, _val_text, _br, _bv, header_w = symbol_header_geometry(comp)
        min_x = min(min_x, -2.0)  # pin 1 típico en x=0: cabecera desde -2
        max_x = max(max_x, -2.0 + header_w + 0.6)
        # Cabecera (ref/valor) + holgura sobre el cuerpo y bajo los pines.
        min_y = min(ys) - _SYMBOL_HEADER_MM - 2.0
        if max_x - min_x < 6.0:
            pad = (6.0 - (max_x - min_x)) / 2.0
            min_x, max_x = min_x - pad, max_x + pad
        return QRectF(float(min_x), float(min_y),
                      float(max_x - min_x), float(max_y - min_y))

    def _seed_ref_counters(self) -> None:
        self._ref_counters = {}
        if self._project is None:
            return
        for comp in self._project.schematic.components:
            prefix = "".join(c for c in comp.ref if c.isalpha()).upper() or "COMP"
            suffix = "".join(c for c in comp.ref if c.isdigit())
            num = int(suffix) if suffix else 1
            self._ref_counters[prefix] = max(
                self._ref_counters.get(prefix, 0), num)

    def _next_ref(self, symbol_name: str) -> str:
        prefix = ref_prefix_for_symbol(symbol_name)
        existing = ({c.ref for c in self._project.schematic.components}
                    if self._project is not None else set())
        n = self._ref_counters.get(prefix, 0)
        while True:
            n += 1
            candidate = f"{prefix}{n}"
            if candidate not in existing:
                self._ref_counters[prefix] = n
                return candidate

    def _emit_project_changed(self) -> None:
        if self._project is not None:
            self.projectChanged.emit(self._project)

    # -- historial / portapapeles (hooks del mixin) ------------------------------
    def _history_snapshot(self):
        return copy.deepcopy(self._project.schematic) if self._project is not None else None

    def _history_restore(self, snapshot) -> None:
        if self._project is not None and snapshot is not None:
            # Renombre único (panel Propiedades): propagar al footprint PCB
            # vinculado para que undo/redo no dejen refs divergentes.
            cur = [c.ref for c in self._project.schematic.components]
            new = [c.ref for c in snapshot.components]
            gone = [r for r in cur if r not in new]
            appeared = [r for r in new if r not in cur]
            if len(gone) == 1 and len(appeared) == 1:
                board = self._project.board
                if board is not None and all(
                        fp.ref != appeared[0] for fp in board.footprints):
                    for fp in board.footprints:
                        if fp.ref == gone[0]:
                            fp.ref = appeared[0]
                # refresh() captura keep_ref del ítem viejo: renombrarlo
                # conserva la selección sobre la ref restaurada.
                try:
                    it = self._selected_component_item()
                    if it is not None and it.component.ref == gone[0]:
                        it.component.ref = appeared[0]
                        it.setData(ROLE_REF, appeared[0])
                except Exception:
                    pass
            self._project.schematic = snapshot
        self._seed_ref_counters()

    def _after_history_restore(self) -> None:
        if self._project is not None:
            try:
                refs = [c.ref for c in self._project.schematic.components]
                if refs and self.selected_component() is None:
                    # La selección previa ya no existe tras el restore.
                    self.componentSelected.emit(None)
            except Exception:
                pass

    def _clipboard_capture(self):
        comps = self.selected_components()
        wires = self.selected_wires()
        labels = self.selected_net_labels()
        if not (comps or wires or labels):
            return None
        return ("selection", {
            "components": copy.deepcopy(comps),
            "wires": copy.deepcopy(wires),
            "net_labels": copy.deepcopy(labels),
        })

    def _clipboard_paste(self, kind: str, payload) -> bool:
        if self._project is None:
            return False
        # Compat: payloads simples legacy se envuelven como selección.
        if kind == "component":
            payload = {"components": [payload]}
        elif kind == "wire":
            payload = {"wires": [payload]}
        elif kind == "net_label":
            payload = {"net_labels": [payload]}
        elif kind != "selection" or not isinstance(payload, dict):
            return False
        comps = list(payload.get("components") or [])
        wires = list(payload.get("wires") or [])
        labels = list(payload.get("net_labels") or [])
        if not (comps or wires or labels):
            return False
        off = 2.54
        used = {c.ref for c in self._project.schematic.components}
        wire0 = len(self._project.schematic.wires)
        label0 = len(self._project.schematic.net_labels)
        new_refs = []
        for copied in comps:
            while copied.ref in used:
                prefix = "".join(c for c in copied.ref if c.isalpha()).upper() or "COMP"
                suffix = "".join(c for c in copied.ref if c.isdigit())
                copied.ref = f"{prefix}{(int(suffix) if suffix else 1) + 1}"
            used.add(copied.ref)
            new_refs.append(copied.ref)
        self._push_history()  # un solo undo-step para todo el pegado
        sch = self._project.schematic
        for copied in comps:
            copied.position = self.snap_position(
                Point2D(copied.position.x + off, copied.position.y + off),
                exclude_ref=copied.ref)
            sch.components.append(copied)
        kept_wires = 0
        for copied in wires:
            copied.start = self.snap_position(Point2D(copied.start.x + off, copied.start.y + off))
            copied.end = self.snap_position(Point2D(copied.end.x + off, copied.end.y + off))
            if copied.start == copied.end:
                continue
            sch.wires.append(copied)
            kept_wires += 1
        for copied in labels:
            copied.position = self.snap_position(
                Point2D(copied.position.x + off, copied.position.y + off))
            sch.net_labels.append(copied)
        if not (comps or kept_wires or labels):
            return False
        self.refresh()
        self._emit_project_changed()
        # Seleccionar lo pegado (guard _updating: sin efectos colaterales).
        self._updating = True
        try:
            self.scene.clearSelection()  # refresh preservó la selección previa
            for item in self.scene.items():
                k = item.data(ROLE_KIND)
                if k == "component" and item.data(ROLE_REF) in new_refs:
                    item.setSelected(True)
                elif k == "wire" and wire0 <= (item.data(ROLE_INDEX) or -1) < wire0 + kept_wires:
                    item.setSelected(True)
                elif k == "net_label" and label0 <= (item.data(ROLE_INDEX) or -1) < label0 + len(labels):
                    item.setSelected(True)
        finally:
            self._updating = False
        return True

    # Hooks del mixin de commit de drag (snap -> modelo -> refresh).
    def _apply_drag_position(self, ref: str, new_pos: Point2D):
        comp = self.get_component(ref)
        if comp is None:
            return None
        self._push_history()
        comp.position = self.snap_position(new_pos, exclude_ref=ref)
        return comp

    def _focus_ref_after_drag(self, ref: str) -> None:
        self.focus_component(ref)

    # -- consultas ----------------------------------------------------------------
    def get_component(self, ref: Optional[str]) -> Optional[Component]:
        if self._project is None or not ref:
            return None
        for comp in self._project.schematic.components:
            if comp.ref == ref:
                return comp
        return None

    def selected_component(self) -> Optional[Component]:
        item = self._selected_component_item()
        return item.component if item is not None else None

    def selected_wire(self) -> Optional[Wire]:
        if self._project is None:
            return None
        for item in self.scene.selectedItems():
            if item.data(ROLE_KIND) == "wire":
                idx = item.data(ROLE_INDEX)
                if isinstance(idx, int) and 0 <= idx < len(
                        self._project.schematic.wires):
                    return self._project.schematic.wires[idx]
        return None

    def selected_net_label(self) -> Optional[NetLabel]:
        if self._project is None:
            return None
        for item in self.scene.selectedItems():
            if item.data(ROLE_KIND) == "net_label":
                idx = item.data(ROLE_INDEX)
                if isinstance(idx, int) and 0 <= idx < len(
                        self._project.schematic.net_labels):
                    return self._project.schematic.net_labels[idx]
        return None

    def _selected_component_item(self) -> Optional[_ComponentItem]:
        for item in self.scene.selectedItems():
            if isinstance(item, _ComponentItem):
                return item
        return None


    # -- foco / selección ---------------------------------------------------------
    def focus_component(self, ref: Optional[str]) -> Optional[Component]:
        """Selecciona y centra ``ref`` (o limpia si es None/inexistente)."""
        if not ref:
            self.clear_selection()
            return None
        comp = self.get_component(ref)
        if comp is None:
            return None
        for item in list(self.scene.items()):
            try:
                matched = (isinstance(item, _ComponentItem)
                           and item.data(ROLE_REF) == ref)
            except RuntimeError:
                continue
            if matched:
                try:
                    cur = self.selected_component()
                    if cur is None or cur.ref != ref:
                        self.scene.clearSelection()
                        item.setSelected(True)
                    rect = item.sceneBoundingRect()
                except RuntimeError:
                    return comp
                try:
                    if not rect.isEmpty():
                        self.view.centerOn(rect.center())
                except RuntimeError:
                    pass
                return comp
        return comp

    # -- marcador visual DRC (único, reemplazable, limpiable) -------------------
    ROLE_MARKER = "highlight_marker"

    def _remove_highlight_markers(self) -> None:
        """Quita TODOS los marcadores previos (nunca quedan duplicados)."""
        try:
            items = list(self.scene.items())
        except Exception:
            return
        for item in items:
            try:
                if item.data(ROLE_KIND) in (self.ROLE_MARKER, "highlight"):
                    self.scene.removeItem(item)
            except Exception:
                continue

    def highlight_marker_items(self):
        """Ítems del marcador DRC vigente (0 o 1 grupo arrow/circle/cross)."""
        try:
            return [i for i in self.scene.items()
                    if i.data(ROLE_KIND) == self.ROLE_MARKER]
        except Exception:
            return []

    def _add_highlight_marker(self) -> None:
        """Un solo marcador claro: círculo + cruz + flecha apuntando al punto.

        Reemplaza cualquier marcador anterior (invariante tras refresh y
        tras cambiar de fila DRC). No seleccionable ni arrastrable.
        """
        self._remove_highlight_markers()
        loc = getattr(self, "_highlight_point", None)
        if loc is None:
            return
        x, y = float(loc.x), float(loc.y)
        color = QColor(_CANVAS["schematic_highlight"])
        pen = QPen(color, 0.5)
        pen.setCosmetic(False)
        # Círculo alrededor del punto (radio 2.8 mm: visible sin tapar el pin).
        circle = QGraphicsEllipseItem(x - 2.8, y - 2.8, 5.6, 5.6)
        circle.setPen(pen)
        circle.setBrush(QBrush(QColor(255, 107, 122, 45)))
        circle.setData(ROLE_KIND, self.ROLE_MARKER)
        circle.setData(ROLE_INDEX, "circle")
        circle.setFlag(QGraphicsItem.ItemIsSelectable, False)
        circle.setZValue(10)
        self.scene.addItem(circle)
        # Cruz central sobre el punto exacto.
        cross_path = QPainterPath()
        cross_path.moveTo(x - 1.8, y)
        cross_path.lineTo(x + 1.8, y)
        cross_path.moveTo(x, y - 1.8)
        cross_path.lineTo(x, y + 1.8)
        cross = QGraphicsPathItem(cross_path)
        cross.setPen(pen)
        cross.setData(ROLE_KIND, self.ROLE_MARKER)
        cross.setData(ROLE_INDEX, "cross")
        cross.setFlag(QGraphicsItem.ItemIsSelectable, False)
        cross.setZValue(11)
        self.scene.addItem(cross)
        # Flecha desde arriba-izquierda apuntando al punto (hacia (x,y)).
        tip = QPointF(x - 0.6, y - 0.6)
        tail = QPointF(x - 6.0, y - 6.0)
        arrow_path = QPainterPath()
        arrow_path.moveTo(tail.x(), tail.y())
        arrow_path.lineTo(tip.x(), tip.y())
        arrow_path.moveTo(tip.x() - 2.2, tip.y() + 0.2)
        arrow_path.lineTo(tip.x(), tip.y())
        arrow_path.lineTo(tip.x() + 0.2, tip.y() - 2.2)
        arrow = QGraphicsPathItem(arrow_path)
        arrow_pen = QPen(color, 0.5)
        arrow_pen.setCosmetic(False)
        arrow.setPen(arrow_pen)
        arrow.setData(ROLE_KIND, self.ROLE_MARKER)
        arrow.setData(ROLE_INDEX, "arrow")
        arrow.setFlag(QGraphicsItem.ItemIsSelectable, False)
        arrow.setZValue(11)
        self.scene.addItem(arrow)
        self._highlight_marker_point = Point2D(x, y)

    def highlight_component(self, ref: Optional[str]) -> Optional[Component]:
        """Resalta sin cambiar la selección (p. ej. hallazgo DRC)."""
        self._highlighted_refs = {ref} if ref else set()
        self.refresh()
        return self.get_component(ref) if ref else None

    def highlight_location(self, location: Optional[Point2D]) -> None:
        """Marca un punto DRC y centra la vista en esquemático (como PCB)."""
        self._highlight_point = location
        self._highlighted_refs = set()
        self.refresh()
        if location is not None:
            self.view.centerOn(float(location.x), float(location.y))

    def resolve_finding_point(self, finding) -> Optional[Point2D]:
        """Punto de escena para un hallazgo DRC (location > pin > componente).

        - ``finding.location`` si existe.
        - Si no, el pin indicado por ``target`` (``"U1.3"``) o el primer pin
          del componente ``object_ref``: así el marcador apunta al pin.
        - Si no hay pin, el centro del componente referenciado.
        """
        loc = getattr(finding, "location", None)
        if loc is not None:
            return Point2D(float(loc.x), float(loc.y))
        ref, pin_number = self._finding_ref_pin(finding)
        if ref is None:
            return None
        comp = self.get_component(ref) if ref else None
        if comp is None:
            return None
        if comp.pins:
            pin = None
            if pin_number:
                pin = next((p for p in comp.pins if str(p.number) == pin_number), None)
            pin = pin or comp.pins[0]
            return compute_pin_absolute_position(comp, pin)
        return Point2D(float(comp.position.x), float(comp.position.y))

    def _finding_ref_pin(self, finding):
        """(ref, pin) de un hallazgo: object_ref/target o ``'REF.pin'`` del mensaje."""
        import re
        ref = getattr(finding, "object_ref", None) or None
        target = str(getattr(finding, "target", "") or "")
        pin_number = None
        cand = target.split(".")[0].strip() if target else ""
        if "." in target:
            tail = target.split(".", 1)[1].strip()
            if tail:
                pin_number = tail.split()[0].strip()
        if not ref and cand and self.get_component(cand) is not None:
            ref = cand
        if pin_number is None or not ref:
            m = re.search(r"'([A-Za-z]+[0-9]+)\.([A-Za-z0-9]+)'",
                          str(getattr(finding, "message", "") or ""))
            if m and self.get_component(m.group(1)) is not None:
                ref = ref or m.group(1)
                if pin_number is None:
                    pin_number = m.group(2)
        return ref, pin_number

    def highlight_finding(self, finding) -> Optional[Point2D]:
        """Centra la vista en el hallazgo y dibuja el marcador único.

        Cada fila seleccionada mueve el marcador: se resuelve el punto
        (location > pin REF.pin > componente), se selecciona el componente
        **bajo guarda** para que la señal de selección no borre el marcador
        recién puesto, y se recentra. Sin punto resoluble no queda marcador
        residual de la fila anterior.
        """
        if finding is None:
            self.clear_highlight()
            return None
        ref, _pin = self._finding_ref_pin(finding)
        point = self.resolve_finding_point(finding)
        self._highlight_point = point
        self._highlighted_refs = {ref} if ref else set()
        self.refresh()
        if ref:
            self._updating = True
            try:
                self.focus_component(ref)
            except Exception:
                pass
            finally:
                self._updating = False
            # focus_component no debe borrar el marcador: reasegurar.
            self._highlight_point = point
            self._highlighted_refs = {ref} if ref else set()
            if point is not None and not self.highlight_marker_items():
                self._add_highlight_marker()
        if point is not None:
            try:
                self.view.centerOn(float(point.x), float(point.y))
            except Exception:
                pass
        return point

    def clear_highlight(self) -> None:
        had_refs = bool(getattr(self, "_highlighted_refs", None))
        had_point = getattr(self, "_highlight_point", None) is not None
        if not (had_refs or had_point):
            self._remove_highlight_markers()
            return
        self._highlighted_refs = set()
        self._highlight_point = None
        self._highlight_marker_point = None
        # Sin refresh: basta quitar el marcador y repintar (la selección
        # y el resto de la escena no cambian al deseleccionar DRC).
        self._remove_highlight_markers()
        try:
            self.scene.update()
        except Exception:
            self.refresh()

    def clear_selection(self) -> None:
        self.scene.clearSelection()

    def _on_scene_selection_changed(self) -> None:
        if self._updating:
            return
        try:
            self.scene.selectedItems()
        except RuntimeError:
            return  # escena C++ ya destruida (teardown)
        comp = self.selected_component()
        self.componentSelected.emit(comp)
        self.wireSelected.emit(self.selected_wire())
        self.netLabelSelected.emit(self.selected_net_label())
        if comp is not None:
            # Selección manual limpia el resaltado DRC (ref, punto y marcador
            # gráfico: se retira de la escena, no solo se repinta).
            had = bool(self._highlighted_refs or self._highlight_point is not None)
            self._highlighted_refs = set()
            self._highlight_point = None
            self._highlight_marker_point = None
            if had:
                self._remove_highlight_markers()
                self.scene.update()
        self.selectionChanged.emit()

    # -- mutaciones tipadas (sincronizan el modelo) -------------------------------
    def place_component(self, symbol_name: str, position: Point2D,
                        rotation_deg: float = 0.0,
                        ref: Optional[str] = None) -> Component:
        if self._project is None:
            raise ValueError("Sin proyecto activo para colocar el componente.")
        symbol = get_symbol(symbol_name)  # KeyError si no existe
        snapped = self.snap_position(position)
        comp_ref = ref.strip() if ref else self._next_ref(symbol.name)
        if not comp_ref:
            raise ValueError("La referencia del componente no puede estar vacía.")
        if self.get_component(comp_ref) is not None:
            raise ValueError(f"Componente con 'ref' duplicado: '{comp_ref}'.")
        pins = [copy.deepcopy(p) for p in symbol.pins]
        comp = Component(ref=comp_ref, symbol_name=symbol.name,
                         value=default_value_for(symbol.name),
                         footprint_name=symbol.default_footprint_name,
                         position=snapped,
                         rotation_deg=normalize_rotation_deg(rotation_deg),
                         pins=pins)
        self._push_history()
        self._project.schematic.components.append(comp)
        self.refresh()
        self._emit_project_changed()
        self.focus_component(comp.ref)
        return comp

    def place_component_from_ui(self, position: Point2D) -> Component:
        return self.place_component(self.symbol_combo.currentText(), position)

    def move_component(self, ref: str, new_position: Point2D) -> Optional[Component]:
        comp = self.get_component(ref)
        if comp is None:
            return None
        self._push_history()
        comp.position = self.snap_position(new_position, exclude_ref=ref)
        self.refresh()
        self._emit_project_changed()
        self.focus_component(comp.ref)
        return comp

    def rotate_component(self, ref: str, rotation_deg: float) -> Optional[Component]:
        comp = self.get_component(ref)
        if comp is None:
            return None
        new_rotation = normalize_rotation_deg(rotation_deg)
        self._push_history()
        comp.rotation_deg = new_rotation
        self.refresh()
        self._emit_project_changed()
        self.focus_component(comp.ref)
        return comp

    def rotate_wire(self, wire: Wire, delta_deg: float) -> Optional[Wire]:
        if self._project is None or wire not in self._project.schematic.wires:
            return None
        if not math.isfinite(float(delta_deg)):
            raise ValueError("delta_deg debe ser finito.")
        cx = (float(wire.start.x) + float(wire.end.x)) / 2.0
        cy = (float(wire.start.y) + float(wire.end.y)) / 2.0
        rotated: List[Point2D] = []
        for point in (wire.start, wire.end):
            rel = _rotate_point(
                Point2D(float(point.x) - cx, float(point.y) - cy),
                float(delta_deg))
            rotated.append(Point2D(round(cx + rel.x, 9), round(cy + rel.y, 9)))
        if rotated[0] == rotated[1]:
            return None
        self._push_history()
        wire.start, wire.end = rotated[0], rotated[1]
        idx = self._project.schematic.wires.index(wire)
        self.refresh()
        # Restaurar la selección del cable (refresh reconstruye la escena)
        # para poder seguir rotando con R sin reseleccionar.
        self._updating = True
        try:
            for item in self.scene.items():
                if item.data(ROLE_KIND) == "wire" and item.data(ROLE_INDEX) == idx:
                    item.setSelected(True)
                    break
        finally:
            self._updating = False
        self._emit_project_changed()
        return wire

    def rotate_selected(self, delta_deg: Optional[float] = None):
        """Rota la selección por ``delta_deg`` (default: paso fino del editor).

        Si hay componente seleccionado rota ese; si no, rota el cable.
        Devuelve el ``Component``/``Wire`` rotado o ``None``.
        """
        step = self.fine_rotation_step_deg if delta_deg is None else float(delta_deg)
        comp = self.selected_component()
        if comp is not None:
            new_rotation = normalize_rotation_deg(
                float(comp.rotation_deg) + step)
            return self.rotate_component(comp.ref, new_rotation)
        wire = self.selected_wire()
        if wire is not None:
            return self.rotate_wire(wire, step)
        return None

    def rotate_selected_coarse(self):
        """Rota la selección 90° (pedido explícito de ``Shift+R``)."""
        return self.rotate_selected(ROTATION_STEP_DEG)


    def add_wire(self, start: Point2D, end: Point2D,
                 net_name: Optional[str] = None) -> Wire:
        if self._project is None:
            raise ValueError("Sin proyecto activo para crear el cable.")
        s = self.snap_position(start)
        e = self.snap_position(end)
        wire = Wire(start=s, end=e,
                    net_name=(net_name.strip() if net_name and net_name.strip()
                              else None))
        self._push_history()
        self._project.schematic.wires.append(wire)
        self.refresh()
        self._emit_project_changed()
        return wire

    def add_net_label(self, name: str, position: Point2D,
                      role: ControlRole = ControlRole.NET_LABEL) -> NetLabel:
        if self._project is None:
            raise ValueError("Sin proyecto activo para crear la etiqueta.")
        label_name = (name or "").strip()
        if not label_name:
            raise ValueError("El nombre de la etiqueta de net no puede estar vacío.")
        label = NetLabel(name=label_name,
                         position=self.snap_position(position), role=role)
        self._push_history()
        self._project.schematic.net_labels.append(label)
        self.refresh()
        self._emit_project_changed()
        return label

    def selected_components(self) -> List[Component]:
        refs, out = set(), []
        for item in self.scene.selectedItems():
            ref = item.data(ROLE_REF)
            kind = item.data(ROLE_KIND)
            if kind == "component" and ref and ref not in refs:
                comp = self.get_component(ref)
                if comp is not None:
                    refs.add(ref)
                    out.append(comp)
        return out

    def selected_wires(self) -> List[Wire]:
        if self._project is None:
            return []
        idxs = {item.data(ROLE_INDEX) for item in self.scene.selectedItems()
                if item.data(ROLE_KIND) == "wire" and isinstance(item.data(ROLE_INDEX), int)}
        return [self._project.schematic.wires[i] for i in sorted(idxs)
                if 0 <= i < len(self._project.schematic.wires)]

    def selected_net_labels(self) -> List[NetLabel]:
        if self._project is None:
            return []
        idxs = {item.data(ROLE_INDEX) for item in self.scene.selectedItems()
                if item.data(ROLE_KIND) == "net_label" and isinstance(item.data(ROLE_INDEX), int)}
        return [self._project.schematic.net_labels[i] for i in sorted(idxs)
                if 0 <= i < len(self._project.schematic.net_labels)]

    def delete_selection(self) -> bool:
        """Borra TODA la selección múltiple en un solo undo-step."""
        if self._project is None:
            return False
        comps, wires, labels = (self.selected_components(), self.selected_wires(),
                                self.selected_net_labels())
        if not (comps or wires or labels):
            return False
        sch = self._project.schematic
        self._push_history()  # un único snapshot: Ctrl+Z restaura todo
        refs = {c.ref for c in comps}
        sch.components = [c for c in sch.components if c.ref not in refs]
        wids = {id(w) for w in wires}
        sch.wires = [w for w in sch.wires if id(w) not in wids]
        lids = {id(n) for n in labels}
        sch.net_labels = [n for n in sch.net_labels if id(n) not in lids]
        self._highlighted_refs -= refs
        self.refresh()
        self.componentSelected.emit(None)
        self.wireSelected.emit(None)
        self.netLabelSelected.emit(None)
        self._emit_project_changed()
        return True

    def remove_component(self, ref: str) -> bool:
        comp = self.get_component(ref)
        if comp is None or self._project is None:
            return False
        self._push_history()
        self._project.schematic.components.remove(comp)
        self._highlighted_refs.discard(ref)
        self.refresh()
        self._emit_project_changed()
        return True


    # -- mouse / teclado ----------------------------------------------------------
    # -- zoom / paneo -------------------------------------------------------------
    def zoom_factor(self) -> float:
        try:
            return float(self.view.transform().m11())
        except Exception:
            return 1.0

    def zoom_in(self, factor: float = 1.2) -> None:
        cur = self.zoom_factor()
        f = min(float(factor), MAX_ZOOM / max(cur, 1e-9))
        if f > 1.0:
            self.view.scale(f, f)

    def zoom_out(self, factor: float = 1.2) -> None:
        cur = self.zoom_factor()
        f = max(1.0 / float(factor), MIN_ZOOM / max(cur, 1e-9))
        if f < 1.0:
            self.view.scale(f, f)

    def reset_zoom(self) -> None:
        self.view.resetTransform()
        self.fit_view()

    def fit_view(self) -> None:
        rect = self.scene.itemsBoundingRect()
        if rect.isEmpty():
            rect = QRectF(-10.0, -20.0, 120.0, 80.0)
        else:
            rect = rect.adjusted(-5.0, -5.0, 5.0, 5.0)
        self.view.resetTransform()
        self.view.fitInView(rect, Qt.KeepAspectRatio)

    zoom_in_action = zoom_in
    zoom_out_action = zoom_out
    reset_view = fit_view

    def _cancel_wire_preview(self) -> None:
        self._pending_wire_start = None
        self._wire_path = []
        if self._wire_preview is not None:
            try:
                self.scene.removeItem(self._wire_preview)  # type: ignore[arg-type]
            except RuntimeError:
                pass
            self._wire_preview = None

    def escape_wire_or_mode(self) -> str:
        """Esc con cable en curso: FIJA los segmentos ya colocados y sale.

        Sin cable en curso: sale limpio a SELECT. Nunca borra cables ya
        confirmados en el modelo. Devuelve "fixed" | "mode".
        Compat: "segment"/"cancel" ya no se emiten (tests viejos migrados).
        """
        if self._pending_wire_start is not None:
            path = list(getattr(self, "_wire_path", []) or [])
            if self._pending_wire_start not in path:
                path = [self._pending_wire_start] + path
            if len(path) >= 2:
                self._flush_wire_path(path[-1])  # conserva lo ya puesto
            else:
                self._cancel_wire_preview()
            self.set_mode(EditorMode.SELECT)
            return "fixed"
        self.set_mode(EditorMode.SELECT)
        return "mode"
    # Alias legible para tests/otros llamadores.
    handle_escape = escape_wire_or_mode

    def _scene_point(self, scene_pos: QPointF) -> Point2D:
        return Point2D(round(float(scene_pos.x()), 9),
                       round(float(scene_pos.y()), 9))

    def _update_wire_preview(self, current: Point2D) -> None:
        path = list(getattr(self, "_wire_path", []) or [])
        if self._pending_wire_start is not None and self._pending_wire_start not in path:
            path = [self._pending_wire_start] + path
        if not path:
            return
        if current != path[-1]:
            # Preview fiel al cursor: con Ortogonal muestra el mismo codo
            # único que se confirmará al clicar; sin Ortogonal, directo.
            last = path[-1]
            elbow = self._orthogonal_elbow(last, current)
            points = list(path)
            if elbow is not None and elbow != last and elbow != current:
                points.append(elbow)
            points.append(current)
        else:
            points = list(path)
        if self._wire_preview is None:
            self._wire_preview = self.scene.addPath(
                QPainterPath(), QPen(QColor(_CANVAS["schematic_wire_preview"]), 0.3, Qt.DashLine))
            self._wire_preview.setZValue(20)
        try:
            pp = QPainterPath()
            if points:
                pp.moveTo(float(points[0].x), float(points[0].y))
                for p in points[1:]:
                    pp.lineTo(float(p.x), float(p.y))
            self._wire_preview.setPath(pp)
        except Exception:
            pass

    def _bump_wire_path(self, point: Point2D) -> None:
        """Agrega solo el punto clicado como vértice (sin codo inyectado)."""
        if not self._wire_path:
            self._wire_path = [point]
            return
        last = self._wire_path[-1]
        if point == last:
            return
        self._wire_path.append(point)

    def _flush_wire_path(self, end: Point2D) -> None:
        """Confirma el cable en curso respetando los puntos clicados.

        Ortogonaliza el último tramo si hace falta, ignora duplicados
        consecutivos (doble clic no crea punto cero) y hace UN solo
        ``push_history`` + ``refresh`` por cable (sin estelas por tramo).
        """
        raw = list(self._wire_path)
        if self._pending_wire_start is not None and (
                not raw or raw[0] != self._pending_wire_start):
            raw = [self._pending_wire_start] + raw
        if not raw:
            raw = [end]
        # Tramo final (cursor/doble clic): un solo codo si es punto nuevo.
        if end != raw[-1]:
            raw.append(end)
        # Ortogonal: a lo sumo un quiebre limpio por tramo clic→clic,
        # calculado al confirmar (nunca como vértice fijado en _wire_path).
        if self.orthogonal and len(raw) >= 2:
            ortho: List[Point2D] = [raw[0]]
            for a, b in zip(raw, raw[1:]):
                elbow = self._orthogonal_elbow(a, b)
                if elbow is not None and elbow != a and elbow != b:
                    ortho.append(elbow)
                ortho.append(b)
            raw = ortho
        # Compactar: sin duplicados consecutivos ni tramos cero.
        points: List[Point2D] = []
        for p in raw:
            if not points or points[-1] != p:
                points.append(p)
        self._cancel_wire_preview()
        if self._project is None or len(points) < 2:
            return
        net = self.wire_net_name_edit.text().strip() or None
        new_wires = [Wire(start=Point2D(a.x, a.y), end=Point2D(b.x, b.y),
                          net_name=net)
                     for a, b in zip(points, points[1:]) if a != b]
        if not new_wires:
            return
        self._push_history()
        self._project.schematic.wires.extend(new_wires)
        self.refresh()
        self._emit_project_changed()

    def eventFilter(self, watched, event) -> bool:  # type: ignore[override]
        """Reenvía mouse/rueda del viewport a los handlers del editor.

        El viewport acepta el press (selección/rubber-band) y el contenedor
        nunca recibía eventos reales; los handlers existentes hacen todo el
        trabajo y aquí solo se delega, sin consumir el evento.
        """
        # Doble clic en el popup del selector/buscador: arma la colocación
        # y mueve el foco al canvas para colocar con un clic (flujo intuitivo).
        try:
            if (isinstance(event, QEvent) and event.type() == QEvent.MouseButtonDblClick
                    and getattr(self, "symbol_combo", None) is not None
                    and watched is self.symbol_combo.view()):
                self.arm_current_symbol()
                try:
                    self.view.setFocus()
                except Exception:
                    pass
        except Exception:
            pass
        try:
            if isinstance(event, QEvent) and event.type() in (
                    QEvent.MouseButtonPress, QEvent.MouseButtonRelease,
                    QEvent.MouseMove, QEvent.MouseButtonDblClick,
                    QEvent.Wheel):
                if event.type() == QEvent.MouseButtonPress:
                    self.mousePressEvent(event)  # type: ignore[arg-type]
                elif event.type() == QEvent.MouseButtonRelease:
                    self.mouseReleaseEvent(event)  # type: ignore[arg-type]
                elif event.type() == QEvent.MouseMove:
                    self.mouseMoveEvent(event)  # type: ignore[arg-type]
                elif event.type() == QEvent.MouseButtonDblClick:
                    self.mouseDoubleClickEvent(event)  # type: ignore[arg-type]
                elif event.type() == QEvent.Wheel:
                    self.wheelEvent(event)  # type: ignore[arg-type]
                # Si el handler aceptó (p. ej. Ctrl+rueda), no propagar a la
                # vista (evita scroll+zoom a la vez); si no, dejar pasar (la
                # vista hace selección/rubber-band/scroll sin Ctrl).
                if getattr(event, "_klincad_handled", False):
                    return True
        except Exception:
            pass
        return super().eventFilter(watched, event)

    def mousePressEvent(self, event) -> None:  # type: ignore[override]
        # Paneo con botón central (sin interferir con selección).
        try:
            btn = event.button()
        except Exception:
            btn = None
        if btn == Qt.MiddleButton:
            self._panning = True
            self._pan_last = _event_pos(event)
            event.accept()
            return
        pos = self.view.mapToScene(_event_pos(event))
        point = self._scene_point(pos)
        if self._mode is EditorMode.PLACE_COMPONENT:
            armed = getattr(self, "_armed_symbol", None) or self.symbol_combo.currentText()
            if armed:
                self.place_component(armed, self.snap_position(point))
            else:
                self.place_component_from_ui(self.snap_position(point))
            self.set_mode(EditorMode.SELECT)
            try:
                event._klincad_handled = True  # type: ignore[attr-defined]
            except Exception:
                pass
            return
        if self._mode is EditorMode.PLACE_WIRE:
            snapped = self.snap_position(point)
            if self._pending_wire_start is None:
                self._pending_wire_start = snapped
                self._wire_path = [snapped]
                self._update_wire_preview(snapped)
            else:
                self._bump_wire_path(snapped)
                self._update_wire_preview(snapped)
            # Marcar manejado/aceptado: sin esto, el press no consumido se
            # propaga al padre y fija un segundo vértice fantasma.
            try:
                event.accept()
                event._klincad_handled = True  # type: ignore[attr-defined]
            except Exception:
                pass
            return
        if self._mode is EditorMode.PLACE_NET_LABEL:
            self.add_net_label(self.net_label_name_edit.text(),
                               self.snap_position(point))
            try:
                event.accept()
                event._klincad_handled = True  # type: ignore[attr-defined]
            except Exception:
                pass
            return
        super().mousePressEvent(event)
        # Marcar arrastre activo y offset de agarre (origen - cursor).
        # El primer clic puede caer sobre un ítem aún no seleccionado (la
        # vista selecciona *después* del eventFilter): si el seleccionado
        # no está bajo el cursor, buscar el componente en la escena.
        self._dragging = False
        if self._mode is EditorMode.SELECT:
            try:
                item = self._selected_component_item()
                sp = self.view.mapToScene(_event_pos(event))
                if item is not None and not item.contains(sp):
                    item = None
                if item is None:
                    for cand in self.scene.items(sp):
                        if isinstance(cand, _ComponentItem):
                            item = cand
                            break
                if item is not None:
                    self._drag_offset = (float(item.pos().x()) - float(sp.x()),
                                         float(item.pos().y()) - float(sp.y()))
                    self._dragging = True
                    # Snapshot: durante el drag solo se mueve el ítem; el
                    # modelo se toca una vez al soltar (sin estelas/deformación).
                    self._drag_snapshot = copy.deepcopy(item.component)
            except Exception:
                self._dragging = False

    def mouseDoubleClickEvent(self, event) -> None:  # type: ignore[override]
        if self._mode is EditorMode.PLACE_WIRE and self._pending_wire_start is not None:
            snapped = self.snap_position(self._scene_point(self.view.mapToScene(_event_pos(event))))
            self._flush_wire_path(snapped)
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

    def mouseReleaseEvent(self, event) -> None:  # type: ignore[override]
        if getattr(self, "_panning", False):
            self._panning = False
            self._pan_last = None
            event.accept()
            return
        super().mouseReleaseEvent(event)
        self._dragging = False
        if self._mode is not EditorMode.SELECT or self._project is None:
            return
        item = self._selected_component_item()
        if item is None:
            return
        # No reconstruir la escena dentro del release: registrar y commitear.
        self._note_drag_from_item(item, item.component.position)
        self.commit_pending_drag()

    def mouseMoveEvent(self, event) -> None:  # type: ignore[override]
        # Durante un drag de arrastre, snap incremental move el ítem junto
        # con el cursor (sin reconstruir la escena hasta el release).
        if getattr(self, "_dragging", False) and self._mode is EditorMode.SELECT:
            try:
                item = self._selected_component_item()
                if item is not None:
                    raw = self._scene_point(self.view.mapToScene(_event_pos(event)))
                    # El origen del ítem sigue al cursor mediante snap (con
                    # el offset de agarre para que no "salte" al origen).
                    ox, oy = getattr(self, "_drag_offset", (0.0, 0.0))
                    raw = Point2D(raw.x + ox, raw.y + oy)
                    snapped = self.snap_position(raw, exclude_ref=item.component.ref)
                    old_scene = item.sceneBoundingRect()
                    item.setPos(float(snapped.x), float(snapped.y))
                    # Repintado completo del viewport: sin arrastre fantasma
                    # ni líneas estiradas (el fondo no se cachea durante el drag).
                    try:
                        self.view.viewport().update()
                    except Exception:
                        pass
                    return
            except Exception:
                pass
        if getattr(self, "_panning", False) and self._pan_last is not None:
            try:
                cur = _event_pos(event)
                dx = int(cur.x() - self._pan_last.x())
                dy = int(cur.y() - self._pan_last.y())
                self._pan_last = cur
                h = self.view.horizontalScrollBar()
                v = self.view.verticalScrollBar()
                h.setValue(int(h.value()) - dx)
                v.setValue(int(v.value()) - dy)
                event.accept()
                return
            except Exception:
                pass
        super().mouseMoveEvent(event)
        if (self._mode is EditorMode.PLACE_WIRE
                and self._pending_wire_start is not None):
            snapped = self.snap_position(
                self._scene_point(self.view.mapToScene(_event_pos(event))))
            self._update_wire_preview(snapped)

    def wheelEvent(self, event) -> None:  # type: ignore[override]
        # Zoom suave solo con Ctrl+rueda (AnchorUnderMouse); sin Ctrl la
        # rueda desplaza la vista (scroll normal de la grilla/canvas).
        try:
            mods = event.modifiers()
        except Exception:
            mods = Qt.NoModifier
        if not (mods & Qt.ControlModifier):
            super().wheelEvent(event)
            return
        try:
            delta = event.angleDelta().y() if hasattr(event, "angleDelta") else 0
        except Exception:
            delta = 0
        if delta:
            if delta > 0:
                self.zoom_in(1.15)
            else:
                self.zoom_out(1.15)
            event.accept()
            try:
                event._klincad_handled = True  # type: ignore[attr-defined]
            except Exception:
                pass
            return
        super().wheelEvent(event)

    def keyPressEvent(self, event) -> None:  # type: ignore[override]
        if _focus_is_text_editor(self):
            super().keyPressEvent(event)
            return
        key = event.key()
        mods = event.modifiers()
        is_ctrl = bool(mods & Qt.ControlModifier)
        if is_ctrl and self.handle_edit_shortcut(key, mods):
            event.accept()
            return
        if key in (Qt.Key_Delete, Qt.Key_Backspace):
            if self.delete_selection():
                event.accept()
                return
        if key == Qt.Key_Escape:
            # Esc por etapas: deshace el último segmento -> cancela el cable
            # en curso -> sale limpio del modo. Nunca borra cables ya
            # confirmados en el modelo. Enter/doble clic lo cierran.
            self.escape_wire_or_mode()
            event.accept()
            return
        if key in (Qt.Key_Return, Qt.Key_Enter) and self._pending_wire_start is not None:
            last = self._wire_path[-1] if self._wire_path else self._pending_wire_start
            self._flush_wire_path(last)
            event.accept()
            return
        if is_ctrl and key in (Qt.Key_Plus, Qt.Key_Equal):
            self.zoom_in()
            event.accept()
            return
        if is_ctrl and key == Qt.Key_Minus:
            self.zoom_out()
            event.accept()
            return
        if is_ctrl and key == Qt.Key_0:
            self.reset_zoom()
            event.accept()
            return
        if key == Qt.Key_R and mods & Qt.ShiftModifier:
            # Shift+R (con o sin Ctrl): giro grueso de 90° (pedido explícito).
            if self.rotate_selected_coarse() is not None:
                event.accept()
                return
        if key == Qt.Key_R and is_ctrl:
            # Ctrl+R: retrocede el paso fino configurable (no entra a
            # handle_edit_shortcut, que solo maneja Z/Y/C/X/V).
            if self.rotate_selected(-self.fine_rotation_step_deg) is not None:
                event.accept()
                return
        if key == Qt.Key_R and not is_ctrl:
            # R simple: paso fino configurable (default 5°).
            if self.rotate_selected(self.fine_rotation_step_deg) is not None:
                event.accept()
                return
        if key == Qt.Key_W:
            self.set_mode(EditorMode.PLACE_WIRE)
            event.accept()
            return
        if key == Qt.Key_P:
            self.set_mode(EditorMode.PLACE_COMPONENT)
            event.accept()
            return
        if key == Qt.Key_S:
            # S = fijar el cable en curso (como Esc) y volver a SELECT.
            self.escape_wire_or_mode()
            event.accept()
            return
        if key in (Qt.Key_Plus, Qt.Key_Equal):
            self.zoom_in()
            event.accept()
            return
        if key == Qt.Key_Minus:
            self.zoom_out()
            event.accept()
            return
        if key == Qt.Key_0:
            self.reset_zoom()
            event.accept()
            return
        super().keyPressEvent(event)


__all__ = [
    "DEFAULT_GRID_MM", "PIN_SNAP_TOLERANCE_MM", "EditorMode",
    "ROTATION_STEP_DEG", "normalize_rotation_deg",
    "SchematicEditor", "SchematicScene", "snap_point_to_grid",
    "snap_value_to_grid",
]


