"""Editor interactivo de PCB de 2 capas (MT-12): canvas PySide6 sobre el modelo core.

Grilla y snap deterministas en mm de modelo; capas ``F_CU``/``B_CU``,
contorno, silkscreen, pads y vias. Toda mutacion pasa por metodos tipados
que sincronizan ``Project.board`` (``PcbBoard``) y emiten
``projectChanged`` — la UI nunca toca el nucleo salvo via el modelo.
"""
from __future__ import annotations

import copy
import math
from enum import Enum
from typing import Dict, List, Optional, Sequence

from PySide6.QtCore import QEvent, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import (
    QBrush, QColor, QFont, QPainter, QPainterPath, QPen, QPolygonF,
)
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDoubleSpinBox, QGraphicsEllipseItem,
    QGraphicsItem, QGraphicsLineItem, QGraphicsPathItem,
    QGraphicsPolygonItem, QGraphicsRectItem, QGraphicsScene,
    QGraphicsView, QHBoxLayout, QLabel, QLineEdit, QPushButton,
    QScrollArea, QVBoxLayout, QWidget,
)

from klincad.core.library import get_footprint, list_footprints
from klincad.core.model import (
    BoardLayer, CopperZone, PcbBoard, PlacedFootprint, Point2D, Project,
    Track, Via,
)
from klincad.drc.engine import DrcReport, run_drc
from klincad.ui.i18n import tr
from klincad.ui.schematic_editor import (
    DEFAULT_GRID_MM, FINE_ROTATION_STEP_DEG, ROTATION_STEP_DEG,
    ROTATION_STEPS_DEG, _EditHistoryMixin, _SelectionCommitMixin,
    _event_pos, _focus_is_text_editor, _rotate_point, normalize_rotation_deg,
    snap_point_to_grid, snap_value_to_grid,
)
from klincad.ui.theme import CANVAS_COLORS as _CANVAS

ROLE_KIND = Qt.UserRole
ROLE_REF = Qt.UserRole + 1
ROLE_INDEX = Qt.UserRole + 2
PAD_SNAP_TOLERANCE_MM = 1.0
DEFAULT_BOARD_WIDTH_MM = 100.0
DEFAULT_BOARD_HEIGHT_MM = 80.0
COPPER_LAYERS = (BoardLayer.F_CU, BoardLayer.B_CU)

__all__ = [
    "PcbEditor", "PcbScene", "PcbEditorMode", "PcbMode",
    "PAD_SNAP_TOLERANCE_MM", "DEFAULT_BOARD_WIDTH_MM",
    "DEFAULT_BOARD_HEIGHT_MM", "snap_point_to_grid", "snap_value_to_grid",
]


class PcbEditorMode(str, Enum):
    SELECT = "SELECT"
    PLACE_FOOTPRINT = "PLACE_FOOTPRINT"
    PLACE_TRACK = "PLACE_TRACK"
    PLACE_VIA = "PLACE_VIA"
    PLACE_ZONE = "PLACE_ZONE"


PcbMode = PcbEditorMode


# _rotate_point se importa de schematic_editor (cuadrante exacto para 90°).


def _footprint_bounds(fp: PlacedFootprint) -> QRectF:
    if not fp.footprint.pads:
        return QRectF(-2.5, -2.5, 5.0, 5.0)
    min_x = min(p.position.x - p.width_mm / 2.0 for p in fp.footprint.pads)
    max_x = max(p.position.x + p.width_mm / 2.0 for p in fp.footprint.pads)
    min_y = min(p.position.y - p.height_mm / 2.0 for p in fp.footprint.pads)
    max_y = max(p.position.y + p.height_mm / 2.0 for p in fp.footprint.pads)
    pad_x, pad_y = 1.27, 1.27
    return QRectF(float(min_x - pad_x), float(min_y - pad_y),
                  float((max_x - min_x) + 2 * pad_x),
                  float((max_y - min_y) + 2 * pad_y))
class _PlacedFootprintItem(QGraphicsRectItem):
    """Outline del footprint; pads rotan con el item (origen = posicion)."""

    def __init__(self, placed: PlacedFootprint, bounds: QRectF) -> None:
        super().__init__(bounds)
        self.placed = placed
        self.setFlag(QGraphicsItem.ItemIsSelectable, True)
        # Sin ItemIsMovable: drag único del editor (snap + offset), ver
        # SchematicEditor; con ambos había doble desplazamiento.
        self.setData(ROLE_KIND, "footprint")
        self.setData(ROLE_REF, placed.ref)
        self.setPos(float(placed.position.x), float(placed.position.y))
        self.setRotation(float(placed.rotation_deg))
        self.setZValue(3)

    def paint(self, painter: QPainter, option, widget=None) -> None:  # type: ignore[override]
        placed = self.placed
        painter.save()
        selected = bool(self.isSelected())
        top = placed.layer is BoardLayer.F_CU
        ink = (QColor(_CANVAS["pcb_highlight"]) if selected
               else QColor(_CANVAS["pcb_fp_top" if top else "pcb_fp_bottom"]))
        painter.setPen(QPen(ink, 0.55 if selected else 0.3))
        if selected:
            painter.setBrush(QBrush(QColor(46, 211, 163, 70)))
        else:
            painter.setBrush(QBrush(QColor(46, 211, 163, 45) if top
                                    else QColor(91, 176, 255, 45)))
        painter.drawRect(self.rect().adjusted(0.1, 0.1, -0.1, -0.1))
        painter.setBrush(Qt.NoBrush)
        painter.setFont(QFont("SansSerif", 2.5))
        ref_text = f"{placed.ref} {'F' if top else 'B'}:{placed.footprint.name}"
        text_origin = self.rect().topLeft() + QPointF(0.3, 2.0)
        # Fondo oscuro tras el texto: la referencia se lee igual aunque el
        # footprint caiga sobre pads amarillos o sobre el cobre de la capa.
        text_w = painter.fontMetrics().horizontalAdvance(ref_text)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QBrush(QColor(11, 18, 32, 185)))
        painter.drawRect(QRectF(text_origin.x() - 0.15, text_origin.y() - 1.9,
                                text_w + 0.5, 2.6))
        painter.setBrush(Qt.NoBrush)
        painter.setPen(QPen(ink, 0.3))
        painter.drawText(text_origin, ref_text)
        for pad in placed.footprint.pads:
            cx, cy = float(pad.position.x), float(pad.position.y)
            w, h = float(pad.width_mm), float(pad.height_mm)
            painter.setBrush(QBrush(QColor(_CANVAS["pcb_pad"])))
            painter.setPen(QPen(QColor(_CANVAS["pcb_pad_edge"]), 0.1))
            painter.drawRect(QRectF(cx - w / 2.0, cy - h / 2.0, w, h))
            if pad.drill_mm is not None:
                d = float(pad.drill_mm)
                painter.setBrush(QBrush(QColor(_CANVAS["pcb_drill"])))
                painter.drawEllipse(QPointF(cx, cy), d / 2.0, d / 2.0)
            painter.setBrush(Qt.NoBrush)
        painter.restore()


class PcbScene(QGraphicsScene):
    """Escena con grilla visible; delega el mouse al editor dueno."""

    def __init__(self, editor: "PcbEditor") -> None:
        super().__init__()
        self._editor = editor

    def drawBackground(self, painter: QPainter, rect: QRectF) -> None:  # type: ignore[override]
        super().drawBackground(painter, rect)
        editor = self._editor
        if editor is None or not editor.show_grid:
            return
        step = float(editor.grid_mm)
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

class PcbEditor(_SelectionCommitMixin, _EditHistoryMixin, QWidget):
    """Canvas PCB 2 capas: footprints, tracks, vias y zonas sobre ``Project``.

    Senales: ``projectChanged`` tras mutacion; ``footprintSelected``;
    ``trackSelected``; ``viaSelected``; ``zoneSelected``;
    ``selectionChanged``; ``activeLayerChanged`` (``BoardLayer``);
    ``drcRefreshed`` (``DrcReport``) tras refresco auto/bajo demanda.
    """

    projectChanged = Signal(object)
    boardChanged = Signal(object)
    footprintSelected = Signal(object)
    trackSelected = Signal(object)
    viaSelected = Signal(object)
    zoneSelected = Signal(object)
    selectionChanged = Signal()
    activeLayerChanged = Signal(object)
    drcRefreshed = Signal(object)

    def __init__(self, project: Optional[Project] = None,
                 grid_mm: float = DEFAULT_GRID_MM,
                 parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        if grid_mm <= 0:
            raise ValueError("grid_mm debe ser > 0.")
        self._grid_mm = float(grid_mm)
        self._show_grid = True
        self._snap_to_grid = True
        self._snap_to_pads = True
        self._mode = PcbEditorMode.SELECT
        self._active_layer = BoardLayer.F_CU
        self._project: Optional[Project] = None
        self._highlighted_refs: set = set()
        self._highlight_point: Optional[Point2D] = None
        self._pending_track_start: Optional[Point2D] = None
        self._pending_zone_points: List[Point2D] = []
        self._track_preview: Optional[QGraphicsPathItem] = None
        self._zone_preview: Optional[QGraphicsPolygonItem] = None
        self._updating = False
        self._last_drc_report: Optional[DrcReport] = None
        self._ref_counters: Dict[str, int] = {}
        self._init_selection_commit()
        self._init_edit_history()
        self._fine_rotation_step_deg = FINE_ROTATION_STEP_DEG
        self._initial_fit_done = False
        self._dragging = False
        self._drag_offset = (0.0, 0.0)
        self._layers_visible: Dict[BoardLayer, bool] = {
            BoardLayer.F_CU: True, BoardLayer.B_CU: True,
            BoardLayer.EDGE_CUTS: True, BoardLayer.F_SILKS: True,
            BoardLayer.B_SILKS: True, BoardLayer.F_MASK: True,
            BoardLayer.B_MASK: True, BoardLayer.THRU_HOLE: True,
        }

        self.scene = PcbScene(self)
        self.scene.setBackgroundBrush(QBrush(QColor(_CANVAS["background"])))
        self.view = QGraphicsView(self.scene, self)
        self.view.setRenderHint(QPainter.Antialiasing)
        self.view.setDragMode(QGraphicsView.RubberBandDrag)
        self.view.setTransformationAnchor(QGraphicsView.AnchorUnderMouse)
        self.view.setResizeAnchor(QGraphicsView.AnchorUnderMouse)
        # Los eventos reales llegan al viewport de la vista (hija), no a este
        # contenedor: sin eventFilter, drag/rueda nunca verían el mouse real.
        self.view.viewport().installEventFilter(self)
        self._panning = False
        self._pan_last = None
        self._track_path: List[Point2D] = []

        self.footprint_combo = QComboBox()
        self.footprint_combo.addItems(list_footprints())
        # Elección del usuario -> colocar directo con un clic en el canvas.
        self.footprint_combo.activated.connect(
            lambda _i: self.set_mode(PcbEditorMode.PLACE_FOOTPRINT))
        self.layer_combo = QComboBox()
        self.layer_combo.addItems([layer.value for layer in COPPER_LAYERS])
        self.track_width_spin = QDoubleSpinBox()
        self.track_width_spin.setRange(0.01, 100.0)
        self.track_width_spin.setDecimals(3)
        self.track_width_spin.setValue(0.25)
        self.track_net_edit = QLineEdit()
        self.track_net_edit.setPlaceholderText(tr("pcb.track_net.placeholder"))
        self.via_diameter_spin = QDoubleSpinBox()
        self.via_diameter_spin.setRange(0.01, 100.0)
        self.via_diameter_spin.setDecimals(3)
        self.via_diameter_spin.setValue(0.8)
        self.via_drill_spin = QDoubleSpinBox()
        self.via_drill_spin.setRange(0.01, 100.0)
        self.via_drill_spin.setDecimals(3)
        self.via_drill_spin.setValue(0.4)
        self.via_net_edit = QLineEdit()
        self.via_net_edit.setPlaceholderText(tr("pcb.via_net.placeholder"))
        self.zone_net_edit = QLineEdit("GND")
        self.zone_net_edit.setPlaceholderText(tr("pcb.zone_net.placeholder"))
        self.grid_spin = QDoubleSpinBox()
        self.grid_spin.setRange(0.05, 50.0)
        self.grid_spin.setDecimals(3)
        self.grid_spin.setValue(self._grid_mm)
        self.grid_check = QCheckBox(tr("pcb.grid"))
        self.grid_check.setChecked(True)
        self.snap_grid_check = QCheckBox(tr("pcb.snap_grid"))
        self.snap_grid_check.setChecked(True)
        self.snap_pads_check = QCheckBox(tr("pcb.snap_pads"))
        self.snap_pads_check.setChecked(True)
        self.f_cu_check = QCheckBox("F_CU")
        self.f_cu_check.setChecked(True)
        self.b_cu_check = QCheckBox("B_CU")
        self.b_cu_check.setChecked(True)
        self.rotate_btn = QPushButton(tr("sch.rotate"))
        self._fine_step_label = QLabel(tr("sch.fine_step"))
        self.fine_rotation_spin = QDoubleSpinBox()
        self.fine_rotation_spin.setRange(0.1, 90.0)
        self.fine_rotation_spin.setDecimals(1)
        self.fine_rotation_spin.setSuffix("°")
        self.fine_rotation_spin.setValue(FINE_ROTATION_STEP_DEG)
        self.fine_rotation_spin.setToolTip(tr("sch.fine_step.tooltip"))
        self.flip_btn = QPushButton(tr("pcb.flip"))
        self.delete_btn = QPushButton(tr("sch.delete"))
        self.drc_btn = QPushButton(tr("pcb.drc"))
        self.drc_btn.setToolTip(tr("pcb.drc"))
        self.select_mode_btn = QPushButton(tr("sch.select_mode"))
        self.footprint_mode_btn = QPushButton(tr("pcb.footprint_mode"))
        self.track_mode_btn = QPushButton(tr("pcb.track_mode"))
        self.via_mode_btn = QPushButton(tr("pcb.via_mode"))
        self.zone_mode_btn = QPushButton(tr("pcb.zone_mode"))
        self.track_mode_btn.setToolTip(tr("pcb.track_mode"))
        self.select_mode_btn.setToolTip(tr("sch.select_mode"))
        self.rotate_btn.setToolTip(tr("sch.rotate"))
        self.delete_btn.setToolTip(tr("sch.delete"))
        self.orthogonal_check = QCheckBox(tr("pcb.orthogonal"))
        self.orthogonal_check.setChecked(True)
        self.orthogonal_check.setToolTip(tr("pcb.orthogonal.tooltip"))
        self.orthogonal_check.toggled.connect(self.set_orthogonal)
        self.mode_label = QLabel(tr("pcb.mode.format").format(
            tr("pcb.mode.default"), BoardLayer.F_CU.value))
        self.mode_label.setObjectName("MutedHint")
        self.mode_label.setToolTip(tr("pcb.mode.tooltip"))
        self._layer_label = QLabel(tr("pcb.layer"))
        self._track_width_label = QLabel(tr("pcb.track_width"))
        self._via_diameter_label = QLabel(tr("pcb.via_diameter"))
        self._via_drill_label = QLabel(tr("pcb.via_drill"))
        self._zone_net_label = QLabel(tr("pcb.zone_net"))
        self._grid_mm_label = QLabel(tr("pcb.grid_mm"))

        toolbar = QHBoxLayout()
        toolbar.setContentsMargins(6, 4, 6, 4)
        toolbar.setSpacing(6)
        toolbar.addWidget(self.footprint_combo)
        toolbar.addWidget(self.footprint_mode_btn)
        toolbar.addWidget(self.track_mode_btn)
        toolbar.addWidget(self.via_mode_btn)
        toolbar.addWidget(self.zone_mode_btn)
        # select_mode_btn / rotate_btn / delete_btn: deduplicados (Esc/R/Supr);
        # nunca añadidos a la barra (ver nota en SchematicEditor).
        toolbar.addWidget(self.flip_btn)
        toolbar.addWidget(self.drc_btn)
        toolbar2 = QHBoxLayout()
        toolbar2.setContentsMargins(6, 4, 6, 4)
        toolbar2.setSpacing(6)
        toolbar2.addWidget(self._layer_label)
        toolbar2.addWidget(self.layer_combo)
        toolbar2.addWidget(self._track_width_label)
        toolbar2.addWidget(self.track_width_spin)
        toolbar2.addWidget(self.track_net_edit)
        toolbar2.addWidget(self._via_diameter_label)
        toolbar2.addWidget(self.via_diameter_spin)
        toolbar2.addWidget(self._via_drill_label)
        toolbar2.addWidget(self.via_drill_spin)
        toolbar2.addWidget(self.via_net_edit)
        toolbar2.addWidget(self._zone_net_label)
        toolbar2.addWidget(self.zone_net_edit)
        toolbar3 = QHBoxLayout()
        toolbar3.setContentsMargins(6, 4, 6, 4)
        toolbar3.setSpacing(6)
        toolbar3.addWidget(self._grid_mm_label)
        toolbar3.addWidget(self.grid_spin)
        toolbar3.addWidget(self.grid_check)
        toolbar3.addWidget(self.snap_grid_check)
        toolbar3.addWidget(self.snap_pads_check)
        toolbar3.addWidget(self.f_cu_check)
        toolbar3.addWidget(self.b_cu_check)
        toolbar3.addWidget(self.orthogonal_check)
        toolbar3.addWidget(self._fine_step_label)
        toolbar3.addWidget(self.fine_rotation_spin)
        toolbar3.addWidget(self.mode_label)

        # Sin redundancia en el layout visible: Seleccionar/Rotar/Borrar ya
        # cubren el flujo con Esc/R/Supr; quedan accesibles programáticamente
        # (atributos), creados pero nunca añadidos a la barra. (Nunca
        # removeWidget+hide antes de setWidget en un QScrollArea: segfault
        # verificado en PySide6 con widget huérfano reparentado; ver
        # tests/test_ui_stability.py: test_pcb_editor_toolbar_no_remove_widget.)
        for _dup in (self.select_mode_btn, self.rotate_btn, self.delete_btn):
            _dup.hide()
        self._toolbar_dups = (self.select_mode_btn, self.rotate_btn,
                              self.delete_btn)
        _scroll_widget = QWidget()
        _scroll_layout = QVBoxLayout(_scroll_widget)
        _scroll_layout.setContentsMargins(0, 0, 0, 0)
        _scroll_layout.addLayout(toolbar)
        _scroll_layout.addLayout(toolbar2)
        _scroll_layout.addLayout(toolbar3)
        self.toolbar_scroll = QScrollArea()
        self.toolbar_scroll.setWidget(_scroll_widget)
        self.toolbar_scroll.setWidgetResizable(True)
        self.toolbar_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.toolbar_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.toolbar_scroll.setFixedHeight(110)
        _scroll_layout.setSpacing(2)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(6)
        layout.addWidget(self.toolbar_scroll)
        layout.addWidget(self.view, 1)
        # Sin tooltip largo en el viewport (paridad esquemático): con el
        # mouse quieto/lento Qt lo mostraba colgado sobre el canvas.
        self.setLayout(layout)

        self.grid_spin.valueChanged.connect(self._on_grid_spin)
        self.grid_check.toggled.connect(self.set_show_grid)
        self.snap_grid_check.toggled.connect(self.set_snap_to_grid)
        self.snap_pads_check.toggled.connect(self.set_snap_to_pads)
        self.f_cu_check.toggled.connect(
            lambda v: self.set_layer_visible(BoardLayer.F_CU, v))
        self.b_cu_check.toggled.connect(
            lambda v: self.set_layer_visible(BoardLayer.B_CU, v))
        self.layer_combo.currentIndexChanged.connect(
            lambda _i: self.set_active_layer(
                BoardLayer(self.layer_combo.currentText())))
        self.fine_rotation_spin.valueChanged.connect(self.set_fine_rotation_step_deg)
        self.rotate_btn.clicked.connect(lambda: self.rotate_selected(self.fine_rotation_step_deg))
        self.flip_btn.clicked.connect(self.flip_selected)
        self.delete_btn.clicked.connect(self.delete_selection)
        self.drc_btn.clicked.connect(lambda: self.refresh_drc())
        self.select_mode_btn.clicked.connect(
            lambda: self.set_mode(PcbEditorMode.SELECT))
        self.footprint_mode_btn.clicked.connect(
            lambda: self.set_mode(PcbEditorMode.PLACE_FOOTPRINT))
        self.track_mode_btn.clicked.connect(
            lambda: self.set_mode(PcbEditorMode.PLACE_TRACK))
        self.via_mode_btn.clicked.connect(
            lambda: self.set_mode(PcbEditorMode.PLACE_VIA))
        self.zone_mode_btn.clicked.connect(
            lambda: self.set_mode(PcbEditorMode.PLACE_ZONE))
        self.scene.selectionChanged.connect(self._on_scene_selection_changed)

        if project is not None:
            self.set_project(project)

    # -- propiedades ------------------------------------------------------------
    @property
    def project(self) -> Optional[Project]:
        return self._project

    @property
    def board(self) -> Optional[PcbBoard]:
        return self._project.board if self._project is not None else None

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
    def snap_to_pads(self) -> bool:
        return self._snap_to_pads

    @property
    def mode(self) -> PcbEditorMode:
        return self._mode

    @property
    def active_layer(self) -> BoardLayer:
        return self._active_layer

    def is_layer_visible(self, layer: BoardLayer) -> bool:
        return bool(self._layers_visible.get(BoardLayer(layer), True))

    def set_layer_visible(self, layer: BoardLayer, visible: bool) -> None:
        layer = BoardLayer(layer)
        self._layers_visible[layer] = bool(visible)
        if not self._updating:
            self._updating = True
            try:
                if layer is BoardLayer.F_CU:
                    self.f_cu_check.setChecked(bool(visible))
                elif layer is BoardLayer.B_CU:
                    self.b_cu_check.setChecked(bool(visible))
            finally:
                self._updating = False
        self.refresh()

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

    def set_snap_to_pads(self, enabled: bool) -> None:
        self._snap_to_pads = bool(enabled)
        if not self._updating:
            self._updating = True
            try:
                self.snap_pads_check.setChecked(self._snap_to_pads)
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

    def set_active_layer(self, layer: BoardLayer) -> None:
        layer = BoardLayer(layer)
        if layer not in COPPER_LAYERS:
            raise ValueError(f"Capa activa debe ser F_CU o B_CU, recibido: {layer}")
        changed = layer is not self._active_layer
        self._active_layer = layer
        if not self._updating:
            self._updating = True
            try:
                idx = self.layer_combo.findText(layer.value)
                if idx >= 0:
                    self.layer_combo.setCurrentIndex(idx)
            finally:
                self._updating = False
        if changed:
            self.activeLayerChanged.emit(layer)
            self._update_mode_label()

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
        if not self.orthogonal:
            return end
        dx, dy = end.x - start.x, end.y - start.y
        if abs(dx) >= abs(dy):
            return Point2D(end.x, start.y)
        return Point2D(start.x, end.y)

    def _update_mode_label(self) -> None:
        if hasattr(self, "mode_label"):
            names = {
                PcbEditorMode.SELECT: tr("pcb.mode.select"),
                PcbEditorMode.PLACE_FOOTPRINT: tr("pcb.mode.place_footprint"),
                PcbEditorMode.PLACE_TRACK: tr("pcb.mode.place_track"),
                PcbEditorMode.PLACE_VIA: tr("pcb.mode.place_via"),
                PcbEditorMode.PLACE_ZONE: tr("pcb.mode.place_zone"),
            }
            self.mode_label.setText(tr("pcb.mode.format").format(
                names.get(self._mode, tr("pcb.mode.default")),
                self._active_layer.value))

    def set_mode(self, mode: PcbEditorMode) -> None:
        self._mode = PcbEditorMode(mode)
        self._cancel_track_preview()
        self._cancel_zone_preview()
        self.view.setDragMode(
            QGraphicsView.RubberBandDrag if self._mode is PcbEditorMode.SELECT
            else QGraphicsView.NoDrag)
        self._update_mode_label()

    def retranslate_ui(self) -> None:
        """Re-aplica el idioma actual conservando modo/capa y valores."""
        self.track_net_edit.setPlaceholderText(tr("pcb.track_net.placeholder"))
        self.via_net_edit.setPlaceholderText(tr("pcb.via_net.placeholder"))
        self.zone_net_edit.setPlaceholderText(tr("pcb.zone_net.placeholder"))
        self.grid_check.setText(tr("pcb.grid"))
        self.snap_grid_check.setText(tr("pcb.snap_grid"))
        self.snap_pads_check.setText(tr("pcb.snap_pads"))
        self.rotate_btn.setText(tr("sch.rotate"))
        self.rotate_btn.setToolTip(tr("sch.rotate"))
        self.flip_btn.setText(tr("pcb.flip"))
        self.delete_btn.setText(tr("sch.delete"))
        self.delete_btn.setToolTip(tr("sch.delete"))
        self.drc_btn.setText(tr("pcb.drc"))
        self.drc_btn.setToolTip(tr("pcb.drc"))
        self.select_mode_btn.setText(tr("sch.select_mode"))
        self.select_mode_btn.setToolTip(tr("sch.select_mode"))
        self.footprint_mode_btn.setText(tr("pcb.footprint_mode"))
        self.track_mode_btn.setText(tr("pcb.track_mode"))
        self.track_mode_btn.setToolTip(tr("pcb.track_mode"))
        self.via_mode_btn.setText(tr("pcb.via_mode"))
        self.zone_mode_btn.setText(tr("pcb.zone_mode"))
        self.orthogonal_check.setText(tr("pcb.orthogonal"))
        self.orthogonal_check.setToolTip(tr("pcb.orthogonal.tooltip"))
        self._fine_step_label.setText(tr("sch.fine_step"))
        self.fine_rotation_spin.setToolTip(tr("sch.fine_step.tooltip"))
        self.mode_label.setToolTip(tr("pcb.mode.tooltip"))
        self._layer_label.setText(tr("pcb.layer"))
        self._track_width_label.setText(tr("pcb.track_width"))
        self._via_diameter_label.setText(tr("pcb.via_diameter"))
        self._via_drill_label.setText(tr("pcb.via_drill"))
        self._zone_net_label.setText(tr("pcb.zone_net"))
        self._grid_mm_label.setText(tr("pcb.grid_mm"))
        pass  # viewport sin tooltip (ver __init__)
        self._update_mode_label()

    # -- snap -------------------------------------------------------------------
    def pad_absolute_position(self, placed: PlacedFootprint, pad) -> Point2D:
        rotated = _rotate_point(pad.position, float(placed.rotation_deg))
        return Point2D(round(float(placed.position.x + rotated.x), 9),
                       round(float(placed.position.y + rotated.y), 9))

    def pad_absolute_positions(self, ref: str) -> Dict[str, Point2D]:
        placed = self.get_placed_footprint(ref)
        if placed is None:
            return {}
        return {pad.number: self.pad_absolute_position(placed, pad)
                for pad in placed.footprint.pads}

    def snap_position(self, point: Point2D,
                      exclude_ref: Optional[str] = None) -> Point2D:
        """Pad (<= tolerancia) gana; si no, grilla; si no, crudo redondeado."""
        if self.board is not None and self._snap_to_pads:
            best: Optional[Point2D] = None
            best_dist = PAD_SNAP_TOLERANCE_MM
            for placed in self.board.footprints:
                if placed.ref == exclude_ref:
                    continue
                for pad in placed.footprint.pads:
                    abs_pos = self.pad_absolute_position(placed, pad)
                    dist = math.hypot(point.x - abs_pos.x, point.y - abs_pos.y)
                    if dist <= best_dist:
                        best, best_dist = abs_pos, dist
            if best is not None:
                return best
        if self._snap_to_grid:
            return snap_point_to_grid(point, self._grid_mm)
        return Point2D(round(float(point.x), 9), round(float(point.y), 9))

    # -- proyecto / placa / render ------------------------------------------------
    def ensure_board(self, width_mm: float = DEFAULT_BOARD_WIDTH_MM,
                     height_mm: float = DEFAULT_BOARD_HEIGHT_MM) -> PcbBoard:
        """Crea ``PcbBoard`` si falta (100x80 mm por defecto); si existe, la deja."""
        if self._project is None:
            raise ValueError("Sin proyecto activo para crear la placa PCB.")
        if self._project.board is None:
            self._project.board = PcbBoard(width_mm=float(width_mm),
                                           height_mm=float(height_mm))
        return self._project.board

    def set_project(self, project: Optional[Project]) -> None:
        self._project = project
        self._highlighted_refs = set()
        self._highlight_point = None
        self._cancel_track_preview()
        self._cancel_zone_preview()
        self._reset_edit_history()
        self._seed_ref_counters()
        self.refresh()

    def refresh(self) -> None:
        """Reconstruye la escena desde el modelo (unica fuente de verdad)."""
        keep_ref = None
        try:
            sel = self.selected_placed_footprint()
            keep_ref = sel.ref if sel is not None else None
        except Exception:
            keep_ref = None
        self._cancel_track_preview()
        self._cancel_zone_preview()
        self._updating = True
        try:
            self.scene.clear()
            board = self.board
            if board is None:
                return
            self._add_board_outline(board)
            self._add_zones(board)
            self._add_tracks(board)
            self._add_vias(board)
            self._add_footprints(board)
            self._add_highlight_marker()
        finally:
            self._updating = False
        if keep_ref:
            self._updating = True
            try:
                for item in self.scene.items():
                    if isinstance(item, _PlacedFootprintItem) and item.data(ROLE_REF) == keep_ref:
                        item.setSelected(True)
                        break
            finally:
                self._updating = False

    def _add_board_outline(self, board: PcbBoard) -> None:
        if not self.is_layer_visible(BoardLayer.EDGE_CUTS):
            return
        item = QGraphicsRectItem(0.0, 0.0, float(board.width_mm),
                                 float(board.height_mm))
        item.setPen(QPen(QColor(_CANVAS["pcb_outline"]), 0.4))
        item.setBrush(QBrush(QColor(_CANVAS["pcb_board_fill"])))
        item.setData(ROLE_KIND, "board_outline")
        item.setZValue(0)
        self.scene.addItem(item)

    def _add_zones(self, board: PcbBoard) -> None:
        for idx, zone in enumerate(board.copper_zones):
            if not self.is_layer_visible(zone.layer):
                continue
            polygon = QPolygonF([QPointF(float(p.x), float(p.y))
                                 for p in zone.points])
            item = QGraphicsPolygonItem(polygon)
            color = _CANVAS["pcb_zone_f"] if zone.layer is BoardLayer.F_CU else _CANVAS["pcb_zone_b"]
            item.setPen(QPen(QColor(color), 0.3))
            item.setBrush(QBrush(QColor(color)))
            item.setOpacity(0.35)
            item.setFlag(QGraphicsItem.ItemIsSelectable, True)
            item.setData(ROLE_KIND, "zone")
            item.setData(ROLE_INDEX, idx)
            item.setZValue(1)
            self.scene.addItem(item)

    def _add_tracks(self, board: PcbBoard) -> None:
        for idx, track in enumerate(board.tracks):
            if not self.is_layer_visible(track.layer):
                continue
            item = QGraphicsLineItem(float(track.start.x), float(track.start.y),
                                     float(track.end.x), float(track.end.y))
            color = _CANVAS["pcb_f_cu"] if track.layer is BoardLayer.F_CU else _CANVAS["pcb_b_cu"]
            item.setPen(QPen(QColor(color), max(float(track.width_mm), 0.05)))
            item.setFlag(QGraphicsItem.ItemIsSelectable, True)
            item.setData(ROLE_KIND, "track")
            item.setData(ROLE_INDEX, idx)
            item.setZValue(2)
            self.scene.addItem(item)

    def _add_vias(self, board: PcbBoard) -> None:
        if not self.is_layer_visible(BoardLayer.THRU_HOLE):
            return
        for idx, via in enumerate(board.vias):
            item = QGraphicsEllipseItem()
            d = float(via.diameter_mm)
            item.setRect(float(via.position.x) - d / 2.0,
                         float(via.position.y) - d / 2.0, d, d)
            item.setPen(QPen(QColor(_CANVAS["background"]), 0.15))
            item.setBrush(QBrush(QColor(_CANVAS["pcb_via"])))
            item.setFlag(QGraphicsItem.ItemIsSelectable, True)
            item.setData(ROLE_KIND, "via")
            item.setData(ROLE_INDEX, idx)
            item.setZValue(4)
            self.scene.addItem(item)

    def _add_footprints(self, board: PcbBoard) -> None:
        for placed in board.footprints:
            if not self.is_layer_visible(placed.layer):
                continue
            if not self.is_layer_visible(BoardLayer.F_SILKS if placed.layer is BoardLayer.F_CU else BoardLayer.B_SILKS):
                continue
            item = _PlacedFootprintItem(placed, _footprint_bounds(placed))
            if placed.ref in self._highlighted_refs:
                item.setPen(QPen(QColor(_CANVAS["pcb_highlight"]), 0.6))
            self.scene.addItem(item)

    def _add_highlight_marker(self) -> None:
        if self._highlight_point is None:
            return
        loc = self._highlight_point
        item = QGraphicsEllipseItem(float(loc.x) - 1.0, float(loc.y) - 1.0,
                                    2.0, 2.0)
        item.setPen(QPen(QColor(_CANVAS["pcb_highlight"]), 0.4))
        item.setBrush(QBrush(QColor(255, 107, 122, 70)))
        item.setData(ROLE_KIND, "highlight")
        item.setZValue(10)
        self.scene.addItem(item)

    def _seed_ref_counters(self) -> None:
        self._ref_counters = {}
        if self.board is None:
            return
        for placed in self.board.footprints:
            prefix = "".join(c for c in placed.ref if c.isalpha()).upper() or "FP"
            suffix = "".join(c for c in placed.ref if c.isdigit())
            num = int(suffix) if suffix else 1
            self._ref_counters[prefix] = max(
                self._ref_counters.get(prefix, 0), num)

    def _next_ref(self, footprint_name: str) -> str:
        prefix = "".join(c for c in footprint_name if c.isalpha()).upper() or "FP"
        existing = {fp.ref for fp in self.board.footprints} if self.board else set()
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
            if self._project.board is not None:
                self.boardChanged.emit(self._project.board)

    # Hooks del mixin de commit de drag (snap -> modelo -> refresh).
    def _apply_drag_position(self, ref: str, new_pos: Point2D):
        placed = self.get_placed_footprint(ref)
        if placed is None:
            return None
        self._push_history()
        placed.position = self.snap_position(new_pos, exclude_ref=ref)
        return placed

    def _focus_ref_after_drag(self, ref: str) -> None:
        self.focus_footprint(ref)

    # -- historial / portapapeles (hooks del mixin) ------------------------------
    def _history_snapshot(self):
        return copy.deepcopy(self._project.board) if (
            self._project is not None and self._project.board is not None) else None

    def _history_restore(self, snapshot) -> None:
        if self._project is not None:
            # Renombre único: espejo de SchematicEditor (ref PCB -> esquemático).
            if snapshot is not None and self._project.board is not None:
                cur = [f.ref for f in self._project.board.footprints]
                new = [f.ref for f in snapshot.footprints]
                gone = [r for r in cur if r not in new]
                appeared = [r for r in new if r not in cur]
                if len(gone) == 1 and len(appeared) == 1 and all(
                        c.ref != appeared[0]
                        for c in self._project.schematic.components):
                    for comp in self._project.schematic.components:
                        if comp.ref == gone[0]:
                            comp.ref = appeared[0]
                    try:
                        it = self._selected_footprint_item()
                        if it is not None and it.placed.ref == gone[0]:
                            it.placed.ref = appeared[0]
                            it.setData(ROLE_REF, appeared[0])
                    except Exception:
                        pass
            self._project.board = snapshot
        self._seed_ref_counters()

    def _after_history_restore(self) -> None:
        self.footprintSelected.emit(None)

    def _clipboard_capture(self):
        fps = self.selected_placed_footprints()
        tracks = self.selected_tracks()
        vias = self.selected_vias()
        zones = self.selected_zones()
        if not (fps or tracks or vias or zones):
            return None
        return ("selection", {
            "footprints": copy.deepcopy(fps),
            "tracks": copy.deepcopy(tracks),
            "vias": copy.deepcopy(vias),
            "zones": copy.deepcopy(zones),
        })

    def _clipboard_paste(self, kind: str, payload) -> bool:
        if self._project is None:
            return False
        if kind == "footprint":
            payload = {"footprints": [payload]}
        elif kind == "track":
            payload = {"tracks": [payload]}
        elif kind == "via":
            payload = {"vias": [payload]}
        elif kind == "zone":
            payload = {"zones": [payload]}
        elif kind != "selection" or not isinstance(payload, dict):
            return False
        fps = list(payload.get("footprints") or [])
        tracks = list(payload.get("tracks") or [])
        vias = list(payload.get("vias") or [])
        zones = list(payload.get("zones") or [])
        if not (fps or tracks or vias or zones):
            return False
        board = self.ensure_board()
        off = 2.54
        used = {f.ref for f in board.footprints}
        track0, via0, zone0 = len(board.tracks), len(board.vias), len(board.copper_zones)
        new_refs = []
        for copied in fps:
            while copied.ref in used:
                prefix = "".join(c for c in copied.ref if c.isalpha()).upper() or "FP"
                suffix = "".join(c for c in copied.ref if c.isdigit())
                copied.ref = f"{prefix}{(int(suffix) if suffix else 1) + 1}"
            used.add(copied.ref)
            new_refs.append(copied.ref)
        self._push_history()  # un solo undo-step para todo el pegado
        for copied in fps:
            copied.position = self.snap_position(
                Point2D(copied.position.x + off, copied.position.y + off),
                exclude_ref=copied.ref)
            board.footprints.append(copied)
        kept_tracks = 0
        for copied in tracks:
            copied.start = self.snap_position(Point2D(copied.start.x + off, copied.start.y + off))
            copied.end = self.snap_position(Point2D(copied.end.x + off, copied.end.y + off))
            if copied.start == copied.end:
                continue
            board.tracks.append(copied)
            kept_tracks += 1
        for copied in vias:
            copied.position = self.snap_position(
                Point2D(copied.position.x + off, copied.position.y + off))
            board.vias.append(copied)
        for copied in zones:
            copied.points = [self.snap_position(Point2D(p.x + off, p.y + off))
                             for p in copied.points]
            board.copper_zones.append(copied)
        if not (fps or kept_tracks or vias or zones):
            return False
        self.refresh()
        self._emit_project_changed()
        self._updating = True
        try:
            self.scene.clearSelection()  # refresh preservó la selección previa
            for item in self.scene.items():
                k = item.data(ROLE_KIND)
                if k == "footprint" and item.data(ROLE_REF) in new_refs:
                    item.setSelected(True)
                elif k == "track" and track0 <= (item.data(ROLE_INDEX) or -1) < track0 + kept_tracks:
                    item.setSelected(True)
                elif k == "via" and via0 <= (item.data(ROLE_INDEX) or -1) < via0 + len(vias):
                    item.setSelected(True)
                elif k == "zone" and zone0 <= (item.data(ROLE_INDEX) or -1) < zone0 + len(zones):
                    item.setSelected(True)
        finally:
            self._updating = False
        return True

    # -- consultas ------------------------------------------------------------------
    def refreshed_drc(self) -> Optional[DrcReport]:
        """Alias de conveniencia para el ultimo reporte emitido por ``refresh_drc``."""
        return getattr(self, "_last_drc_report", None)

    def get_placed_footprint(self, ref: Optional[str]) -> Optional[PlacedFootprint]:
        if self.board is None or not ref:
            return None
        for placed in self.board.footprints:
            if placed.ref == ref:
                return placed
        return None

    def selected_placed_footprint(self) -> Optional[PlacedFootprint]:
        item = self._selected_footprint_item()
        return item.placed if item is not None else None

    # Alias estilo MT-11.
    selected_footprint = selected_placed_footprint

    def selected_track(self) -> Optional[Track]:
        if self.board is None:
            return None
        for item in self.scene.selectedItems():
            if item.data(ROLE_KIND) == "track":
                idx = item.data(ROLE_INDEX)
                if isinstance(idx, int) and 0 <= idx < len(self.board.tracks):
                    return self.board.tracks[idx]
        return None

    def selected_via(self) -> Optional[Via]:
        if self.board is None:
            return None
        for item in self.scene.selectedItems():
            if item.data(ROLE_KIND) == "via":
                idx = item.data(ROLE_INDEX)
                if isinstance(idx, int) and 0 <= idx < len(self.board.vias):
                    return self.board.vias[idx]
        return None

    def selected_zone(self) -> Optional[CopperZone]:
        if self.board is None:
            return None
        for item in self.scene.selectedItems():
            if item.data(ROLE_KIND) == "zone":
                idx = item.data(ROLE_INDEX)
                if isinstance(idx, int) and 0 <= idx < len(self.board.copper_zones):
                    return self.board.copper_zones[idx]
        return None

    def selected_placed_footprints(self) -> list:
        refs, out = set(), []
        for item in self.scene.selectedItems():
            if isinstance(item, _PlacedFootprintItem) and item.placed.ref not in refs:
                refs.add(item.placed.ref)
                out.append(item.placed)
        return out

    def _selected_list(self, kind: str, seq) -> list:
        idxs = {item.data(ROLE_INDEX) for item in self.scene.selectedItems()
                if item.data(ROLE_KIND) == kind and isinstance(item.data(ROLE_INDEX), int)}
        return [seq[i] for i in sorted(idxs) if 0 <= i < len(seq)]

    def selected_tracks(self) -> list:
        return self._selected_list("track", self.board.tracks) if self.board else []

    def selected_vias(self) -> list:
        return self._selected_list("via", self.board.vias) if self.board else []

    def selected_zones(self) -> list:
        return self._selected_list("zone", self.board.copper_zones) if self.board else []

    def _selected_footprint_item(self) -> Optional[_PlacedFootprintItem]:
        for item in self.scene.selectedItems():
            if isinstance(item, _PlacedFootprintItem):
                return item
        return None

    # -- foco / resaltado ---------------------------------------------------------
    def focus_footprint(self, ref: Optional[str]) -> Optional[PlacedFootprint]:
        """Selecciona y centra ``ref`` (o limpia si es None/inexistente)."""
        if not ref:
            self.clear_selection()
            return None
        placed = self.get_placed_footprint(ref)
        if placed is None:
            return None
        for item in list(self.scene.items()):
            try:
                matched = (isinstance(item, _PlacedFootprintItem)
                           and item.data(ROLE_REF) == ref)
            except RuntimeError:
                continue
            if matched:
                try:
                    cur = self.selected_placed_footprint()
                    if cur is None or cur.ref != ref:
                        self.scene.clearSelection()
                        item.setSelected(True)
                    rect = item.sceneBoundingRect()
                except RuntimeError:
                    return placed
                try:
                    if not rect.isEmpty():
                        self.view.centerOn(rect.center())
                except RuntimeError:
                    pass
                return placed
        return placed

    def highlight_footprint(self, ref: Optional[str]) -> Optional[PlacedFootprint]:
        """Resalta sin cambiar la seleccion (p. ej. hallazgo DRC/traduccion ref)."""
        self._highlighted_refs = {ref} if ref else set()
        self.refresh()
        return self.get_placed_footprint(ref) if ref else None

    def highlight_location(self, location: Optional[Point2D]) -> None:
        """Marca un punto DRC en rojo y centra la vista si hay ubicacion."""
        self._highlight_point = location
        self.refresh()
        if location is not None:
            self.view.centerOn(float(location.x), float(location.y))

    def clear_highlight(self) -> None:
        if self._highlighted_refs or self._highlight_point is not None:
            self._highlighted_refs = set()
            self._highlight_point = None
            self.refresh()

    def clear_selection(self) -> None:
        self.scene.clearSelection()

    def _on_scene_selection_changed(self) -> None:
        if self._updating:
            return
        try:
            self.scene.selectedItems()
        except RuntimeError:
            return
        placed = self.selected_placed_footprint()
        self.footprintSelected.emit(placed)
        self.trackSelected.emit(self.selected_track())
        self.viaSelected.emit(self.selected_via())
        self.zoneSelected.emit(self.selected_zone())
        if placed is not None:
            self._highlighted_refs = set()
        self.selectionChanged.emit()

    # -- mutaciones tipadas (sincronizan el modelo) -------------------------------
    def place_footprint(self, footprint_name: str, position: Point2D,
                        rotation_deg: float = 0.0,
                        ref: Optional[str] = None,
                        layer: Optional[BoardLayer] = None) -> PlacedFootprint:
        if self._project is None:
            raise ValueError("Sin proyecto activo para colocar el footprint.")
        footprint = copy.deepcopy(get_footprint(footprint_name))
        snapped = self.snap_position(position)
        placed_ref = ref.strip() if ref else self._next_ref(footprint.name)
        if not placed_ref:
            raise ValueError("La referencia del footprint no puede estar vacia.")
        if self.get_placed_footprint(placed_ref) is not None:
            raise ValueError(f"PlacedFootprint con 'ref' duplicado: '{placed_ref}'.")
        if not math.isfinite(float(rotation_deg)):
            raise ValueError("rotation_deg debe ser finito.")
        placed = PlacedFootprint(
            ref=placed_ref, footprint=footprint, position=snapped,
            rotation_deg=normalize_rotation_deg(rotation_deg),
            layer=BoardLayer(layer) if layer is not None else self._active_layer)
        self._push_history()
        board = self.ensure_board()
        board.footprints.append(placed)
        self.refresh()
        self._emit_project_changed()
        self.focus_footprint(placed.ref)
        return placed

    def place_footprint_from_ui(self, position: Point2D) -> PlacedFootprint:
        return self.place_footprint(self.footprint_combo.currentText(), position)

    def move_footprint(self, ref: str, new_position: Point2D) -> Optional[PlacedFootprint]:
        placed = self.get_placed_footprint(ref)
        if placed is None:
            return None
        self._push_history()
        placed.position = self.snap_position(new_position, exclude_ref=ref)
        self.refresh()
        self._emit_project_changed()
        self.focus_footprint(placed.ref)
        return placed

    def rotate_footprint(self, ref: str, rotation_deg: float) -> Optional[PlacedFootprint]:
        placed = self.get_placed_footprint(ref)
        if placed is None:
            return None
        new_rotation = normalize_rotation_deg(rotation_deg)
        self._push_history()
        placed.rotation_deg = new_rotation
        self.refresh()
        self._emit_project_changed()
        self.focus_footprint(placed.ref)
        return placed

    def rotate_track(self, track: Track, delta_deg: float) -> Optional[Track]:
        if self.board is None or track not in self.board.tracks:
            return None
        if not math.isfinite(float(delta_deg)):
            raise ValueError("delta_deg debe ser finito.")
        cx = (float(track.start.x) + float(track.end.x)) / 2.0
        cy = (float(track.start.y) + float(track.end.y)) / 2.0
        rotated: List[Point2D] = []
        for point in (track.start, track.end):
            rel = _rotate_point(
                Point2D(float(point.x) - cx, float(point.y) - cy),
                float(delta_deg))
            rotated.append(Point2D(round(cx + rel.x, 9), round(cy + rel.y, 9)))
        if rotated[0] == rotated[1]:
            return None
        self._push_history()
        track.start, track.end = rotated[0], rotated[1]
        idx = self.board.tracks.index(track)
        self.refresh()
        # Restaurar la selección de la pista (refresh reconstruye la escena)
        # para poder seguir rotando con R sin reseleccionar.
        self._updating = True
        try:
            for item in self.scene.items():
                if item.data(ROLE_KIND) == "track" and item.data(ROLE_INDEX) == idx:
                    item.setSelected(True)
                    break
        finally:
            self._updating = False
        self._emit_project_changed()
        return track

    def rotate_selected(self, delta_deg: Optional[float] = None):
        """Rota la selección por ``delta_deg`` (default: paso fino del editor).

        Si hay footprint seleccionado rota ese; si no, rota la pista.
        Devuelve el ``PlacedFootprint``/``Track`` rotado o ``None``.
        """
        step = self.fine_rotation_step_deg if delta_deg is None else float(delta_deg)
        placed = self.selected_placed_footprint()
        if placed is not None:
            new_rotation = normalize_rotation_deg(
                float(placed.rotation_deg) + step)
            return self.rotate_footprint(placed.ref, new_rotation)
        track = self.selected_track()
        if track is not None:
            return self.rotate_track(track, step)
        return None

    def rotate_selected_coarse(self):
        """Rota la selección 90° (pedido explícito de ``Shift+R``)."""
        return self.rotate_selected(ROTATION_STEP_DEG)

    def flip_footprint(self, ref: str) -> Optional[PlacedFootprint]:
        placed = self.get_placed_footprint(ref)
        if placed is None:
            return None
        self._push_history()
        placed.layer = (BoardLayer.B_CU if placed.layer is BoardLayer.F_CU
                        else BoardLayer.F_CU)
        self.refresh()
        self._emit_project_changed()
        self.focus_footprint(placed.ref)
        return placed

    def flip_selected(self) -> Optional[PlacedFootprint]:
        placed = self.selected_placed_footprint()
        if placed is None:
            return None
        return self.flip_footprint(placed.ref)

    def add_track(self, start: Point2D, end: Point2D,
                  width_mm: Optional[float] = None,
                  layer: Optional[BoardLayer] = None,
                  net_name: Optional[str] = None) -> Track:
        if self._project is None:
            raise ValueError("Sin proyecto activo para crear la pista.")
        s = self.snap_position(start)
        e = self.snap_position(end)
        track_layer = BoardLayer(layer) if layer is not None else self._active_layer
        if track_layer not in COPPER_LAYERS:
            raise ValueError(f"Track solo puede estar en F_CU o B_CU, recibido: {track_layer}")
        width = float(self.track_width_spin.value() if width_mm is None else width_mm)
        track = Track(start=s, end=e, width_mm=width, layer=track_layer,
                      net_name=(net_name.strip() if net_name and net_name.strip() else None))
        self._push_history()
        board = self.ensure_board()
        board.tracks.append(track)
        self.refresh()
        self._emit_project_changed()
        return track

    def add_track_from_ui(self, start: Point2D, end: Point2D) -> Track:
        return self.add_track(start, end, layer=self._active_layer,
                              net_name=self.track_net_edit.text().strip() or None)

    def add_via(self, position: Point2D,
                diameter_mm: Optional[float] = None,
                drill_mm: Optional[float] = None,
                net_name: Optional[str] = None) -> Via:
        if self._project is None:
            raise ValueError("Sin proyecto activo para crear la via.")
        diameter = float(self.via_diameter_spin.value() if diameter_mm is None else diameter_mm)
        drill = float(self.via_drill_spin.value() if drill_mm is None else drill_mm)
        via = Via(position=self.snap_position(position), diameter_mm=diameter,
                  drill_mm=drill,
                  net_name=(net_name.strip() if net_name and net_name.strip() else None))
        self._push_history()
        board = self.ensure_board()
        board.vias.append(via)
        self.refresh()
        self._emit_project_changed()
        return via

    def add_via_from_ui(self, position: Point2D) -> Via:
        return self.add_via(position, net_name=self.via_net_edit.text().strip() or None)

    def edit_via(self, via: Via, diameter_mm: Optional[float] = None,
                 drill_mm: Optional[float] = None,
                 net_name: Optional[str] = None,
                 position: Optional[Point2D] = None) -> Via:
        """Edita una via del board (valida con ``Via`` antes de mutar)."""
        if self.board is None or via not in self.board.vias:
            raise ValueError("Via no encontrada en la placa.")
        new_diameter = float(via.diameter_mm if diameter_mm is None else diameter_mm)
        new_drill = float(via.drill_mm if drill_mm is None else drill_mm)
        new_position = (via.position if position is None
                        else self.snap_position(position))
        new_net = via.net_name if net_name is None else (net_name.strip() or None)
        Via(position=new_position, diameter_mm=new_diameter,
            drill_mm=new_drill, net_name=new_net)  # valida
        via.position = new_position
        via.diameter_mm = new_diameter
        via.drill_mm = new_drill
        via.net_name = new_net
        self.refresh()
        self._emit_project_changed()
        return via

    def add_copper_zone(self, points: Sequence[Point2D],
                        net_name: str = "GND",
                        layer: Optional[BoardLayer] = None,
                        clearance_mm: float = 0.2) -> CopperZone:
        if self._project is None:
            raise ValueError("Sin proyecto activo para crear la zona.")
        zone_layer = BoardLayer(layer) if layer is not None else self._active_layer
        if zone_layer not in COPPER_LAYERS:
            raise ValueError(f"CopperZone debe pertenecer a F_CU o B_CU, recibido: {zone_layer}")
        name = (net_name or "").strip()
        if not name:
            raise ValueError("El 'net_name' de CopperZone no puede estar vacio.")
        snapped = [self.snap_position(p) for p in points]
        zone = CopperZone(layer=zone_layer, points=list(snapped), net_name=name,
                          clearance_mm=float(clearance_mm))
        self._push_history()
        board = self.ensure_board()
        board.copper_zones.append(zone)
        self.refresh()
        self._emit_project_changed()
        return zone

    def add_zone_from_ui(self, points: Sequence[Point2D]) -> CopperZone:
        return self.add_copper_zone(points, net_name=self.zone_net_edit.text(),
                                    layer=self._active_layer)

    # Alias semantico de plano de masa/cobre.
    add_ground_plane = add_copper_zone

    def delete_selection(self) -> bool:
        """Borra TODA la selección múltiple en un solo undo-step."""
        if self.board is None:
            return False
        fps, tracks, vias, zones = (self.selected_placed_footprints(),
                                    self.selected_tracks(), self.selected_vias(),
                                    self.selected_zones())
        if not (fps or tracks or vias or zones):
            return False
        self._push_history()  # un único snapshot: Ctrl+Z restaura todo
        board = self.board
        refs = {f.ref for f in fps}
        board.footprints = [f for f in board.footprints if f.ref not in refs]
        tids = {id(t) for t in tracks}
        board.tracks = [t for t in board.tracks if id(t) not in tids]
        vids = {id(v) for v in vias}
        board.vias = [v for v in board.vias if id(v) not in vids]
        zids = {id(z) for z in zones}
        board.copper_zones = [z for z in board.copper_zones if id(z) not in zids]
        self._highlighted_refs -= refs
        self.refresh()
        self.footprintSelected.emit(None)
        self._emit_project_changed()
        return True

    def remove_footprint(self, ref: str) -> bool:
        placed = self.get_placed_footprint(ref)
        if placed is None or self.board is None:
            return False
        self.board.footprints.remove(placed)
        self._highlighted_refs.discard(ref)
        self.refresh()
        self._emit_project_changed()
        return True

    def remove_track(self, track: Track) -> bool:
        if self.board is None or track not in self.board.tracks:
            return False
        self.board.tracks.remove(track)
        self.refresh()
        self._emit_project_changed()
        return True

    def remove_via(self, via: Via) -> bool:
        if self.board is None or via not in self.board.vias:
            return False
        self.board.vias.remove(via)
        self.refresh()
        self._emit_project_changed()
        return True

    def remove_zone(self, zone: CopperZone) -> bool:
        if self.board is None or zone not in self.board.copper_zones:
            return False
        self.board.copper_zones.remove(zone)
        self.refresh()
        self._emit_project_changed()
        return True

    # -- DRC ----------------------------------------------------------------------
    def refresh_drc(self) -> DrcReport:
        """Ejecuta ``run_drc`` sobre el proyecto y emite ``drcRefreshed``."""
        if self._project is None:
            raise ValueError("Sin proyecto activo para ejecutar DRC.")
        self.ensure_board()
        report = run_drc(self._project)
        self._last_drc_report = report
        self.drcRefreshed.emit(report)
        return report

    # -- zoom / paneo -------------------------------------------------------------
    def zoom_factor(self) -> float:
        try:
            return float(self.view.transform().m11())
        except Exception:
            return 1.0

    def zoom_in(self, factor: float = 1.2) -> None:
        cur = self.zoom_factor()
        f = min(float(factor), 40.0 / max(cur, 1e-9))
        if f > 1.0:
            self.view.scale(f, f)

    def zoom_out(self, factor: float = 1.2) -> None:
        cur = self.zoom_factor()
        f = max(1.0 / float(factor), 0.05 / max(cur, 1e-9))
        if f < 1.0:
            self.view.scale(f, f)

    def reset_zoom(self) -> None:
        self.view.resetTransform()
        self.fit_view()

    def board_content_rect(self) -> QRectF:
        """Rect útil para encuadrar: contorno del board o, sin contorno,
        la unión footprint/pads/pistas/vías/zonas (nunca el rect enorme
        de escena con previews)."""
        b = self.board
        view_rect = self.view.viewport().rect() if hasattr(self, "view") else None
        if b is not None:
            outline = getattr(b, "outline_mm", None)
            try:
                ow = float(getattr(outline, "width_mm", 0.0) or 0.0)
                oh = float(getattr(outline, "height_mm", 0.0) or 0.0)
            except Exception:
                ow = oh = 0.0
            if ow > 0 and oh > 0:
                return QRectF(0.0, 0.0, ow, oh).adjusted(-2.0, -2.0, 2.0, 2.0)
            rect = None
            for fp in b.footprints or []:
                try:
                    r = _footprint_bounds(fp).translated(
                        float(fp.position.x), float(fp.position.y))
                    rect = r if rect is None else rect.united(r)
                except Exception:
                    continue
            for t in b.tracks or []:
                try:
                    r = QRectF(min(t.start.x, t.end.x) - t.width_mm,
                               min(t.start.y, t.end.y) - t.width_mm,
                               abs(t.end.x - t.start.x) + 2 * t.width_mm,
                               abs(t.end.y - t.start.y) + 2 * t.width_mm)
                    rect = r if rect is None else rect.united(r)
                except Exception:
                    continue
            for v in b.vias or []:
                r = QRectF(v.position.x - v.diameter_mm, v.position.y - v.diameter_mm,
                           2 * v.diameter_mm, 2 * v.diameter_mm)
                rect = r if rect is None else rect.united(r)
            for z in b.copper_zones or []:
                if z.points:
                    xs = [p.x for p in z.points]
                    ys = [p.y for p in z.points]
                    r = QRectF(min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys))
                    rect = r if rect is None else rect.united(r)
            if rect is not None and not rect.isEmpty():
                return rect.adjusted(-3.0, -3.0, 3.0, 3.0)
            rect = QRectF(0.0, 0.0, float(b.width_mm or 100.0), float(b.height_mm or 80.0))
            return rect.adjusted(-2.0, -2.0, 2.0, 2.0)
        rect = self.scene.itemsBoundingRect()
        if rect.isEmpty():
            return QRectF(0.0, 0.0, DEFAULT_BOARD_WIDTH_MM, DEFAULT_BOARD_HEIGHT_MM)
        return rect.adjusted(-5.0, -5.0, 5.0, 5.0)

    def fit_view(self) -> None:
        rect = self.board_content_rect()
        self.view.resetTransform()
        self.view.fitInView(rect, Qt.KeepAspectRatio)
        # Guarda: viewport aún sin tamaño (offscreen/test) -> zoom 1 útil.
        if self.zoom_factor() <= 0.01:
            self.view.scale(1.0, 1.0)

    reset_view = fit_view

    def _bump_track_path(self, point: Point2D) -> None:
        if not getattr(self, "_track_path", None):
            self._track_path = [point]
            return
        last = self._track_path[-1]
        if point == last:
            return
        elbow = self._orthogonalize(last, point)
        if elbow != last:
            self._track_path.append(elbow)
        if point != elbow:
            self._track_path.append(point)

    def _flush_track_path(self, end: Point2D) -> None:
        points = list(getattr(self, "_track_path", []) or [])
        if self._pending_track_start is not None and (not points or points[0] != self._pending_track_start):
            points = [self._pending_track_start] + points
        if not points:
            points = [end]
        if end != points[-1]:
            last = points[-1]
            elbow = self._orthogonalize(last, end)
            if elbow != last:
                points.append(elbow)
            if end != elbow:
                points.append(end)
        self._cancel_track_preview()
        for a, b in zip(points, points[1:]):
            if a != b:
                try:
                    self.add_track_from_ui(a, b)
                except ValueError:
                    pass

    def _update_track_preview(self, current: Point2D) -> None:
        path = list(getattr(self, "_track_path", []) or [])
        if self._pending_track_start is not None and self._pending_track_start not in path:
            path = [self._pending_track_start] + path
        if not path:
            return
        points = path + [current]
        if self._track_preview is None:
            self._track_preview = self.scene.addPath(QPainterPath(),
                                                     self._track_pen_dashed())
            self._track_preview.setZValue(20)
        try:
            pp = QPainterPath()
            if points:
                pp.moveTo(float(points[0].x), float(points[0].y))
                for p in points[1:]:
                    pp.lineTo(float(p.x), float(p.y))
            self._track_preview.setPath(pp)
            self._track_preview.setPen(self._track_pen_dashed())
        except Exception:
            pass

    def _track_pen_dashed(self) -> QPen:
        pen = self._track_pen()
        pen.setStyle(Qt.DashLine)
        return pen

    # -- mouse / teclado ----------------------------------------------------------
    def _cancel_track_preview(self) -> None:
        self._pending_track_start = None
        self._track_path = []
        if self._track_preview is not None:
            try:
                self.scene.removeItem(self._track_preview)
            except RuntimeError:
                pass
            self._track_preview = None

    def _cancel_zone_preview(self) -> None:
        self._pending_zone_points = []
        if self._zone_preview is not None:
            self.scene.removeItem(self._zone_preview)
            self._zone_preview = None

    def _scene_point(self, scene_pos: QPointF) -> Point2D:
        return Point2D(round(float(scene_pos.x()), 9),
                       round(float(scene_pos.y()), 9))

    def _track_pen(self) -> QPen:
        color = _CANVAS["pcb_f_cu"] if self._active_layer is BoardLayer.F_CU else _CANVAS["pcb_b_cu"]
        return QPen(QColor(color), max(float(self.track_width_spin.value()), 0.05))

    def showEvent(self, event) -> None:  # type: ignore[override]
        """Encuadra la placa una sola vez al mostrarse (viewport ya sized).

        Antes el fit solo corría por acción del usuario (``Ctrl+0``): al
        abrir/pestaña PCB la vista quedaba a zoom 1 con la placa de
        100×80 mm fuera de encuadre. Se hace un único fit guardado por
        ``_initial_fit_done``: nunca se repite al re-mostrar (no pisa el
        zoom/paneo elegido por el usuario).
        """
        super().showEvent(event)
        if getattr(self, "_initial_fit_done", False):
            return
        self._initial_fit_done = True
        try:
            self.fit_view()
        except Exception:
            pass

    def eventFilter(self, watched, event) -> bool:  # type: ignore[override]
        """Reenvía mouse/rueda del viewport a los handlers del editor.

        El viewport acepta el press (selección/rubber-band) y el contenedor
        nunca recibía eventos reales; los handlers existentes hacen todo el
        trabajo y aquí solo se delega, sin consumir el evento.
        """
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
        try:
            if event.button() == Qt.MiddleButton:
                self._panning = True
                self._pan_last = _event_pos(event)
                event.accept()
                return
        except Exception:
            pass
        pos = self.view.mapToScene(_event_pos(event))
        point = self._scene_point(pos)
        if self._mode is PcbEditorMode.PLACE_FOOTPRINT:
            self.place_footprint_from_ui(self.snap_position(point))
            self.set_mode(PcbEditorMode.SELECT)
            return
        if self._mode is PcbEditorMode.PLACE_TRACK:
            snapped = self.snap_position(point)
            if self._pending_track_start is None:
                self._pending_track_start = snapped
                self._track_path = [snapped]
                self._update_track_preview(snapped)
            else:
                self._bump_track_path(snapped)
                self._update_track_preview(snapped)
            return
        if self._mode is PcbEditorMode.PLACE_VIA:
            self.add_via_from_ui(self.snap_position(point))
            return
        if self._mode is PcbEditorMode.PLACE_ZONE:
            snapped = self.snap_position(point)
            if self._pending_zone_points and snapped == self._pending_zone_points[0]:
                points = list(self._pending_zone_points)
                self._cancel_zone_preview()
                if len(points) >= 3:
                    try:
                        self.add_zone_from_ui(points)
                    except ValueError:
                        self._pending_zone_points = []
                return
            self._pending_zone_points.append(snapped)
            if len(self._pending_zone_points) >= 3:
                if self._zone_preview is not None:
                    self.scene.removeItem(self._zone_preview)
                polygon = QPolygonF([QPointF(float(p.x), float(p.y))
                                     for p in self._pending_zone_points])
                self._zone_preview = QGraphicsPolygonItem(polygon)
                self._zone_preview.setPen(QPen(QColor(_CANVAS["pcb_zone_f"]), 0.3, Qt.DashLine))
                self.scene.addItem(self._zone_preview)
            return
        super().mousePressEvent(event)
        # El primer clic puede caer sobre un ítem aún no seleccionado (la
        # vista selecciona *después* del eventFilter): si el seleccionado
        # no está bajo el cursor, buscar el footprint en la escena.
        self._dragging = False
        if self._mode is PcbEditorMode.SELECT:
            try:
                item = self._selected_footprint_item()
                sp = self.view.mapToScene(_event_pos(event))
                if item is not None and not item.contains(sp):
                    item = None
                if item is None:
                    for cand in self.scene.items(sp):
                        if isinstance(cand, _PlacedFootprintItem):
                            item = cand
                            break
                if item is not None:
                    self._drag_offset = (float(item.pos().x()) - float(sp.x()),
                                         float(item.pos().y()) - float(sp.y()))
                    self._dragging = True
                    self._drag_snapshot = copy.deepcopy(item.placed)
            except Exception:
                self._dragging = False

    def mouseDoubleClickEvent(self, event) -> None:  # type: ignore[override]
        if self._mode is PcbEditorMode.PLACE_TRACK and self._pending_track_start is not None:
            snapped = self.snap_position(self._scene_point(self.view.mapToScene(_event_pos(event))))
            self._flush_track_path(snapped)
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
        if self._mode is not PcbEditorMode.SELECT or self.board is None:
            return
        item = self._selected_footprint_item()
        if item is None:
            return
        self._note_drag_from_item(item, item.placed.position)
        self.commit_pending_drag()

    def mouseMoveEvent(self, event) -> None:  # type: ignore[override]
        if getattr(self, "_dragging", False) and self._mode is PcbEditorMode.SELECT:
            try:
                item = self._selected_footprint_item()
                if item is not None:
                    raw = self._scene_point(self.view.mapToScene(_event_pos(event)))
                    ox, oy = getattr(self, "_drag_offset", (0.0, 0.0))
                    raw = Point2D(raw.x + ox, raw.y + oy)
                    snapped = self.snap_position(raw, exclude_ref=item.placed.ref)
                    item.setPos(float(snapped.x), float(snapped.y))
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
        if (self._mode is PcbEditorMode.PLACE_TRACK
                and self._pending_track_start is not None):
            snapped = self.snap_position(
                self._scene_point(self.view.mapToScene(_event_pos(event))))
            self._update_track_preview(snapped)

    def wheelEvent(self, event) -> None:  # type: ignore[override]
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
            if self._mode is PcbEditorMode.PLACE_ZONE and len(self._pending_zone_points) >= 3:
                points = list(self._pending_zone_points)
                self._cancel_zone_preview()
                try:
                    self.add_zone_from_ui(points)
                except ValueError:
                    pass
                event.accept()
                return
            if self._mode is PcbEditorMode.PLACE_TRACK and self._pending_track_start is not None:
                # Esc fija los tramos ya colocados y sale limpio a SELECT.
                self._flush_track_path(self._track_path[-1] if getattr(self, "_track_path", None) else self._pending_track_start)
                self.set_mode(PcbEditorMode.SELECT)
                event.accept()
                return
            if self._mode is not PcbEditorMode.SELECT:
                self.set_mode(PcbEditorMode.SELECT)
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
            # Ctrl+R: retrocede el paso fino configurable.
            if self.rotate_selected(-self.fine_rotation_step_deg) is not None:
                event.accept()
                return
        if key == Qt.Key_R and not is_ctrl:
            # R simple: paso fino configurable (default 5°); rota la pista
            # seleccionada cuando no hay footprint seleccionado.
            if self.rotate_selected(self.fine_rotation_step_deg) is not None:
                event.accept()
                return
        if key == Qt.Key_F:
            if self.selected_placed_footprint() is not None:
                if self.flip_selected() is not None:
                    event.accept()
                    return
            self.set_active_layer(BoardLayer.B_CU if self._active_layer is BoardLayer.F_CU else BoardLayer.F_CU)
            event.accept()
            return
        if key == Qt.Key_W:
            self.set_mode(PcbEditorMode.PLACE_TRACK)
            event.accept()
            return
        if key == Qt.Key_Z and not is_ctrl:
            # Z simple (sin Ctrl): herramienta de zona (Ctrl+Z sigue siendo
            # deshacer vía handle_edit_shortcut, evaluado antes).
            self.set_mode(PcbEditorMode.PLACE_ZONE)
            event.accept()
            return
        if key == Qt.Key_P:
            self.set_mode(PcbEditorMode.PLACE_FOOTPRINT)
            event.accept()
            return
        if key == Qt.Key_V and not is_ctrl:
            self.set_mode(PcbEditorMode.PLACE_VIA)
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
        if key == Qt.Key_S and self._mode is not PcbEditorMode.PLACE_ZONE:
            if self._mode is PcbEditorMode.PLACE_TRACK and self._pending_track_start is not None:
                # S = fijar la pista en curso (como Esc) y volver a SELECT.
                self._flush_track_path(self._track_path[-1] if getattr(self, "_track_path", None) else self._pending_track_start)
            self.set_mode(PcbEditorMode.SELECT)
            event.accept()
            return
        super().keyPressEvent(event)












