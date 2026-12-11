"""Regresiones de uso real (xcb): etiquetas, rotación fina, drag, IA, PCB."""
from __future__ import annotations

import os
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import Qt
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import QApplication


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication(sys.argv)

from klincad.core.library import get_symbol
from klincad.core.model import (
    Component, NetLabel, Pin, Point2D, Project,
)
from klincad.ui.properties_panel import PropertiesPanel
from klincad.ui.schematic_editor import (
    FINE_ROTATION_STEP_DEG, SchematicEditor, _component_item_for,
    dedupe_net_labels, net_label_anchor, net_label_stub_end,
    net_label_text_rect, pin_label_layout,
)


def _enc_comp() -> Component:
    sym = get_symbol("ENC_BLOCK")
    return Component(ref="ENC1", symbol_name=sym.name,
                     position=Point2D(0.0, 0.0),
                     pins=[Pin(number=p.number, name=p.name,
                               electrical_type=p.electrical_type,
                               position=Point2D(p.position.x, p.position.y),
                               role=p.role) for p in sym.pins])


def _key(widget, key, mods=Qt.NoModifier):
    widget.keyPressEvent(QKeyEvent(QKeyEvent.KeyPress, key, mods))


def test_pin_labels_single_column_no_overlap():
    comp = _enc_comp()
    layout = pin_label_layout(comp)
    for side in ("L", "R"):
        ys = sorted(v[3] for v in layout.values() if v[1] == side)
        for a, b in zip(ys, ys[1:]):
            assert b - a >= 3.2 - 1e-9
    # Orden por Y conservado dentro de cada columna/lado.
    for side in ("L", "R"):
        items = [(k, v[3]) for k, v in layout.items() if v[1] == side]
        ordered = [k for k, _ in sorted(items, key=lambda kv: kv[1])]
        expected = [str(p.number) for p in sorted(
            (p for p in comp.pins if layout[str(p.number)][1] == side),
            key=lambda p: float(p.position.y))]
        assert ordered == expected


def test_pin_labels_two_columns_sides():
    sym = get_symbol("J_RS485")
    comp = Component(ref="J1", symbol_name=sym.name,
                     position=Point2D(0.0, 0.0),
                     pins=[Pin(number=p.number, name=p.name,
                               position=Point2D(p.position.x, p.position.y))
                           for p in sym.pins])
    layout = pin_label_layout(comp)
    assert all(v[1] in ("L", "R") for v in layout.values())
    rs = [v[3] for v in layout.values() if v[1] == "R"]
    assert rs == sorted(rs)


def test_net_label_geometry_and_dedupe():
    a = NetLabel(name="GND", position=Point2D(10.0, 5.0))
    b = NetLabel(name="GND", position=Point2D(10.0, 5.0))
    c = NetLabel(name="GND", position=Point2D(40.0, 5.0))
    assert dedupe_net_labels([a, b, c]) == [a, c]
    assert net_label_anchor(a) == (10.0, 5.0)
    ex, ey = net_label_stub_end(a)
    assert ex > 10.0 and ey == 5.0
    rect = net_label_text_rect(a)
    assert rect.left() == ex and rect.width() > 0


def test_fine_rotation_shortcuts_and_spin(qapp):
    proj = Project(name="T")
    comp = _enc_comp()
    proj.schematic.components.append(comp)
    ed = SchematicEditor(proj)
    ed.focus_component(comp.ref)
    # Nueva semántica: R simple = paso fino (5° por defecto).
    _key(ed, Qt.Key_R)
    assert comp.rotation_deg == pytest.approx(FINE_ROTATION_STEP_DEG)
    # Ctrl+R retrocede el paso fino.
    _key(ed, Qt.Key_R, Qt.ControlModifier)
    assert comp.rotation_deg == pytest.approx(0.0)
    # Shift+R = giro grueso de 90°.
    _key(ed, Qt.Key_R, Qt.ShiftModifier)
    assert comp.rotation_deg == pytest.approx(90.0)
    # El spin de la toolbar cambia el paso fino sin afectar lo ya rotado.
    ed.fine_rotation_spin.setValue(7.5)
    qapp.processEvents()
    assert ed.fine_rotation_step_deg == pytest.approx(7.5)
    _key(ed, Qt.Key_R)
    assert comp.rotation_deg == pytest.approx(97.5)
    panel = PropertiesPanel()
    panel.set_project(proj)
    panel.select_component(comp.ref)
    assert panel.rotation_spin.singleStep() == pytest.approx(1.0)
    panel.rotation_spin.setValue(37.5)
    panel.apply_edits()
    assert comp.rotation_deg == pytest.approx(37.5)


def test_net_label_item_single_instance(qapp):
    proj = Project(name="T")
    proj.schematic.net_labels.extend([
        NetLabel(name="GND", position=Point2D(0.0, 0.0)),
        NetLabel(name="GND", position=Point2D(0.0, 0.0)),
        NetLabel(name="VCC", position=Point2D(20.0, 0.0)),
    ])
    ed = SchematicEditor(proj)
    kinds = [i.data(Qt.UserRole) for i in ed.scene.items()]
    assert kinds.count("net_label") == 2



def test_drag_keeps_model_until_release(qapp):
    proj = Project(name="T")
    comp = _enc_comp()
    proj.schematic.components.append(comp)
    ed = SchematicEditor(proj)
    item = _component_item_for(ed, comp.ref)
    assert item is not None
    ed._dragging = True
    ed._drag_offset = (0.0, 0.0)
    import copy
    ed._drag_snapshot = copy.deepcopy(comp)
    item.setPos(25.4, 0.0)
    assert comp.position == Point2D(0.0, 0.0)
    ed._dragging = False
    ed._note_drag_from_item(item, comp.position)
    ed.commit_pending_drag()
    assert comp.position != Point2D(0.0, 0.0)


def test_ai_response_visible_and_mainwindow(qapp):
    from klincad.ui.main_window import MainWindow
    win = MainWindow()
    win.ai_panel.set_response("Respuesta IA de prueba")
    assert win.ai_panel.response_text() == "Respuesta IA de prueba"
    assert win.ai_output.toPlainText() == "Respuesta IA de prueba"
    assert win.ai_panel.response_edit.minimumHeight() >= 150


def test_pcb_fit_view_on_content(qapp):
    from klincad.core.model import PcbBoard
    from klincad.ui.pcb_editor import PcbEditor
    proj = Project(name="T", board=PcbBoard(width_mm=100.0, height_mm=80.0))
    ed = PcbEditor(proj)
    ed.resize(800, 600)
    ed.fit_view()
    assert ed.zoom_factor() > 0.05
    rect = ed.board_content_rect()
    assert rect.width() > 0 and rect.height() > 0
    assert rect.width() <= 320.0


def _select_scene_item(editor, kind: str, idx: int = 0) -> bool:
    """Selecciona el primer ítem de escena de ``kind`` (wire/track)."""
    from klincad.ui.schematic_editor import ROLE_INDEX, ROLE_KIND
    for item in editor.scene.items():
        if item.data(ROLE_KIND) == kind and item.data(ROLE_INDEX) == idx:
            item.setSelected(True)
            return True
    return False


def test_wire_rotation_fine_and_undo(qapp):
    """R rota un cable seleccionado alrededor de su punto medio (5° def.)."""
    proj = Project(name="T")
    ed = SchematicEditor(proj)
    wire = ed.add_wire(Point2D(0.0, 0.0), Point2D(10.0, 0.0))
    assert _select_scene_item(ed, "wire") is True
    assert ed.selected_wire() is wire
    _key(ed, Qt.Key_R)  # paso fino 5°
    # Centro fijo en el midpoint (5, 0): solo gira la orientación.
    assert wire.start.x == pytest.approx(5.0 - 5.0 * 0.9961946980917455, abs=1e-6)
    assert wire.start.y == pytest.approx(-5.0 * 0.08715574274765817, abs=1e-6)
    assert (wire.start.x + wire.end.x) / 2.0 == pytest.approx(5.0, abs=1e-9)
    assert (wire.start.y + wire.end.y) / 2.0 == pytest.approx(0.0, abs=1e-9)
    # La selección se restaura tras refresh: R puede repetirse sin reseleccionar.
    assert ed.selected_wire() is wire
    # Ctrl+Z deshace la rotación; Ctrl+Y la rehace. (El undo restaura copias
    # del modelo: se re-obtiene el cable del proyecto, no la referencia vieja.)
    _key(ed, Qt.Key_Z, Qt.ControlModifier)
    qapp.processEvents()
    wire = proj.schematic.wires[0]
    assert wire.start == Point2D(0.0, 0.0) and wire.end == Point2D(10.0, 0.0)
    _key(ed, Qt.Key_Y, Qt.ControlModifier)
    qapp.processEvents()
    wire = proj.schematic.wires[0]
    assert wire.start != Point2D(0.0, 0.0)


def test_track_rotation_fine_and_undo(qapp):
    """R rota una pista seleccionada alrededor de su punto medio cuando no
    hay footprint seleccionado; Shift+R da el giro grueso de 90°."""
    import math as _math
    from klincad.core.model import PcbBoard
    from klincad.ui.pcb_editor import PcbEditor
    proj = Project(name="T", board=PcbBoard(width_mm=100.0, height_mm=80.0))
    ed = PcbEditor(proj)
    track = ed.add_track(Point2D(0.0, 0.0), Point2D(10.0, 0.0))
    assert _select_scene_item(ed, "track") is True
    assert ed.selected_track() is track
    _key(ed, Qt.Key_R)  # paso fino 5°
    assert track.start.x == pytest.approx(5.0 - 5.0 * 0.9961946980917455, abs=1e-6)
    assert track.start.y == pytest.approx(-5.0 * 0.08715574274765817, abs=1e-6)
    assert (track.start.x + track.end.x) / 2.0 == pytest.approx(5.0, abs=1e-9)
    assert (track.start.y + track.end.y) / 2.0 == pytest.approx(0.0, abs=1e-9)
    assert ed.selected_track() is track
    # Shift+R: +90° extra (total 95° desde la horizontal).
    _key(ed, Qt.Key_R, Qt.ShiftModifier)
    ang = _math.degrees(_math.atan2(track.end.y - track.start.y,
                                    track.end.x - track.start.x))
    assert ang == pytest.approx(95.0, abs=1e-6)
    # Ctrl+Z deshace el giro grueso; la pista vuelve a los 5°.
    # (El undo restaura copias del modelo: se re-obtiene la pista.)
    _key(ed, Qt.Key_Z, Qt.ControlModifier)
    qapp.processEvents()
    track = proj.board.tracks[0]
    ang2 = _math.degrees(_math.atan2(track.end.y - track.start.y,
                                     track.end.x - track.start.x))
    assert ang2 == pytest.approx(5.0, abs=1e-6)


def test_pcb_initial_fit_once(qapp):
    """El fit inicial de PCB ocurre solo la primera vez que se muestra."""
    from klincad.core.model import PcbBoard
    from klincad.ui.pcb_editor import PcbEditor
    proj = Project(name="T", board=PcbBoard(width_mm=100.0, height_mm=80.0))
    ed = PcbEditor(proj)
    ed.resize(800, 600)
    assert ed.zoom_factor() == pytest.approx(1.0)  # sin fit todavía
    ed.show()
    qapp.processEvents()
    assert ed._initial_fit_done is True
    # Fit aplicado: zoom distinto del inicial (1.0) y saneado.
    assert ed.zoom_factor() > 0.05
    assert ed.zoom_factor() != pytest.approx(1.0)
    fitted = ed.zoom_factor()
    ed.view.scale(2.0, 2.0)  # zoom de usuario
    ed.hide()
    ed.show()  # re-mostrar NO debe re-encuadrar
    qapp.processEvents()
    assert ed.zoom_factor() == pytest.approx(fitted * 2.0, rel=1e-6)
    ed.close()
    qapp.processEvents()


def test_pcb_ref_label_dark_background(qapp):
    """La referencia del footprint se dibuja con fondo oscuro legible."""
    from PySide6.QtGui import QColor, QImage, QPainter
    from klincad.core.model import PcbBoard
    from klincad.ui.pcb_editor import PcbEditor
    proj = Project(name="T", board=PcbBoard(width_mm=100.0, height_mm=80.0))
    ed = PcbEditor(proj)
    ed.place_footprint("TP_Pad", Point2D(10.0, 10.0))
    ed.resize(800, 600)
    ed.fit_view()
    qapp.processEvents()
    img = QImage(400, 400, QImage.Format_ARGB32)
    img.fill(Qt.transparent)
    painter = QPainter(img)
    ed.view.render(painter)
    painter.end()
    # Sobre el canvas debe haber píxeles no transparentes del texto/fondo.
    found_dark = False
    for y in range(0, 400, 2):
        for x in range(0, 400, 2):
            c = QColor.fromRgba(img.pixel(x, y))
            if c.alpha() > 0 and c.red() < 40 and c.green() < 60 and c.blue() < 80:
                found_dark = True
                break
        if found_dark:
            break
    assert found_dark


def test_pcb_z_key_activates_zone_mode(qapp):
    """Z simple activa la herramienta de zona; Ctrl+Z sigue siendo deshacer."""
    from klincad.core.model import PcbBoard
    from klincad.ui.pcb_editor import PcbEditor, PcbEditorMode
    proj = Project(name="T", board=PcbBoard(width_mm=100.0, height_mm=80.0))
    ed = PcbEditor(proj)
    _key(ed, Qt.Key_Z)
    assert ed.mode is PcbEditorMode.PLACE_ZONE
    assert "ona" in ed.mode_label.text()  # "Zona" (ES) / "Zone" (EN)
    # Esc sale del modo zona (S se ignora en PLACE_ZONE por diseño).
    _key(ed, Qt.Key_Escape)
    assert ed.mode is PcbEditorMode.SELECT
    _key(ed, Qt.Key_Z, Qt.ControlModifier)
    assert ed.mode is PcbEditorMode.SELECT  # Ctrl+Z no activa zona


def test_brand_mark_top_right(qapp):
    """Marca KlinCAD sutil en la esquina superior derecha de la barra de menús."""
    from klincad.ui.main_window import MainWindow
    win = MainWindow(Project(name="Brand"))
    win.show()
    qapp.processEvents()
    try:
        assert win.brand_label.text() == "KlinCAD"
        assert win.brand_label.objectName() == "BrandMark"
        bar = win.menuBar()
        assert bar.cornerWidget(Qt.TopRightCorner) is win.brand_label
    finally:
        win.close()
        qapp.processEvents()
