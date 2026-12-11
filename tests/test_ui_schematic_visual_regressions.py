"""Regresiones visuales xcb: carteles duplicados/restos, rotación, solape
de etiquetas, flujo Cable(W)/Esc y marcador visual DRC en esquemático."""
from __future__ import annotations

import os
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtGui import QKeyEvent  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from klincad.core.model import NetLabel, Point2D, Project  # noqa: E402


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication(sys.argv)


@pytest.fixture()
def editor(qapp):
    from klincad.ui.schematic_editor import SchematicEditor
    proj = Project(name="VisualReg")
    ed = SchematicEditor(proj)
    ed.show()
    qapp.processEvents()
    yield ed, proj
    ed.close()
    qapp.processEvents()


def _key(widget, key):
    ev = QKeyEvent(QKeyEvent.KeyPress, key, Qt.NoModifier)
    widget.keyPressEvent(ev)
    return ev


def _kinds(ed):
    return [i.data(Qt.UserRole) for i in ed.scene.items()]


# --- 1. Sin duplicación de carteles ni restos al borrar/actualizar ---------

def test_no_duplicate_posters_after_many_refresh(editor, qapp):
    ed, proj = editor
    from klincad.ui.schematic_editor import ROLE_KIND
    ed.place_component("MCU", Point2D(10.0, 10.0))
    ed.add_net_label("GND", Point2D(50.0, 10.0))
    ed.add_net_label("GND", Point2D(50.0, 10.0))  # duplicado exacto
    qapp.processEvents()
    for _ in range(5):
        ed.refresh()
        qapp.processEvents()
    kinds = [i.data(ROLE_KIND) for i in ed.scene.items()]
    assert kinds.count("component") == 1
    assert kinds.count("net_label") == 1  # dedupe visual: un solo cartel
    assert len(ed.scene.items()) == 2


def test_delete_leaves_no_graphics_remnants(editor, qapp):
    ed, proj = editor
    from klincad.ui.schematic_editor import ROLE_KIND
    comp = ed.place_component("MOSFET", Point2D(10.0, 10.0))
    comp.value = "IRLZ44N"
    ed.refresh()
    qapp.processEvents()
    n_items = len(ed.scene.items())
    assert n_items >= 1
    ed.remove_component(comp.ref)
    qapp.processEvents()
    assert proj.schematic.components == []
    assert len(ed.scene.items()) == 0  # sin ET, sin ")", sin trazos sueltos
    assert all(i.data(ROLE_KIND) != "component" for i in ed.scene.items())
    # Re-ubicar y borrar por selección tampoco deja ítems.
    c2 = ed.place_component("R", Point2D(10.0, 10.0))
    ed.focus_component(c2.ref)
    assert ed.delete_selection() is True
    qapp.processEvents()
    assert len(ed.scene.items()) == 0


def test_refresh_after_external_removal_clears_scene(editor, qapp):
    ed, proj = editor
    ed.place_component("R", Point2D(10.0, 10.0))
    proj.schematic.components.clear()
    proj.schematic.net_labels.append(NetLabel(name="VCC", position=Point2D(0.0, 0.0)))
    ed.refresh()
    qapp.processEvents()
    kinds = [i.data(Qt.UserRole) for i in ed.scene.items()]
    assert "component" not in kinds and kinds.count("net_label") == 1


# --- 2. Rotación sin restos ni deformaciones --------------------------------

def test_rotation_rebuilds_single_item_with_correct_bounds(editor, qapp):
    ed, proj = editor
    from klincad.ui.schematic_editor import ROLE_KIND, ROLE_REF
    comp = ed.place_component("MOSFET", Point2D(20.0, 20.0))
    comp.value = "IRLZ44N"
    ed.focus_component(comp.ref)
    qapp.processEvents()
    for expected in (5.0, 95.0, 185.0, 275.0, 5.0):
        _key(ed, Qt.Key_R) if expected == 5.0 and comp.rotation_deg == 0 else None
        if comp.rotation_deg != expected:
            ed.rotate_component(comp.ref, expected)
        qapp.processEvents()
        items = [i for i in ed.scene.items()
                 if i.data(ROLE_KIND) == "component"
                 and i.data(ROLE_REF) == comp.ref]
        assert len(items) == 1, f"rot {expected}: {len(items)} ítems"
        assert items[0].rotation() == expected
        assert items[0].pos().x() == comp.position.x
        assert items[0].pos().y() == comp.position.y
        # El rectángulo jamás colapsa (deformación) al rotar.
        r = items[0].rect()
        assert r.width() > 6.0 and r.height() > 6.0


def test_fine_and_coarse_rotation_steps(editor, qapp):
    ed, proj = editor
    comp = ed.place_component("R", Point2D(10.0, 10.0))
    ed.focus_component(comp.ref)
    _key(ed, Qt.Key_R)
    assert comp.rotation_deg == 5.0  # Paso R fino
    ev = QKeyEvent(QKeyEvent.KeyPress, Qt.Key_R, Qt.ShiftModifier)
    ed.keyPressEvent(ev)
    assert comp.rotation_deg == 95.0  # +90 grueso
    assert ed.rotate_selected_coarse() is not None
    assert comp.rotation_deg == 185.0


# --- 3. Etiquetas sin superposición (ref / valor / pines, incluso rotado) ---

def test_all_text_inside_item_rect(editor, qapp):
    ed, proj = editor
    from klincad.ui.schematic_editor import (
        PIN_FONT_PT, pin_label_layout, symbol_header_geometry, text_width_mm,
    )
    for symbol in ("MOSFET", "MCU", "R", "J_CAN", "OPAMP"):
        comp = ed.place_component(symbol, Point2D(10.0, 10.0))
        comp.value = "valor-muy-largo-para-probar"
        ed.refresh()
        qapp.processEvents()
        bounds = ed._component_bounds(comp)
        _ref, _val, br, bv, hw = symbol_header_geometry(comp)
        assert bounds.left() + 0.6 + hw <= bounds.right() + 1e-9, symbol
        assert bounds.top() + bv <= bounds.top() + 12.5 + 1e-9
        for _num, (label, side, tx, ty) in pin_label_layout(comp).items():
            w = text_width_mm(label, PIN_FONT_PT)
            if side == "L":
                assert tx - 0.3 >= bounds.left() - 1e-9, (symbol, label)
            else:
                assert tx + w + 0.3 <= bounds.right() + 1e-9, (symbol, label)
            assert bounds.top() - 1e-9 <= ty <= bounds.bottom() + 1e-9
        ed.remove_component(comp.ref)
        qapp.processEvents()


def test_pin_labels_separated_and_outside_body(editor, qapp):
    ed, proj = editor
    from klincad.ui.schematic_editor import pin_label_layout
    comp = ed.place_component("MOSFET", Point2D(10.0, 10.0))
    comp.value = "IRLZ44N"
    layout = pin_label_layout(comp)
    assert {v[0] for v in layout.values()} == {"1:G", "2:S", "3:D"}
    for side in ("L", "R"):
        ys = sorted(v[3] for v in layout.values() if v[1] == side)
        for a, b in zip(ys, ys[1:]):
            assert b - a >= 3.2 - 1e-9
    bounds = ed._component_bounds(comp)
    for _label, _side, _tx, ty in layout.values():
        assert ty > bounds.top() + 12.5 - 1e-9
    assert bounds.top() <= min(p.position.y for p in comp.pins) - 12.5


def test_labels_no_overlap_when_rotated_90(editor, qapp):
    ed, proj = editor
    comp = ed.place_component("MOSFET", Point2D(20.0, 20.0))
    ed.rotate_component(comp.ref, 90.0)
    qapp.processEvents()
    pin_pos = ed.pin_absolute_positions(comp.ref)
    assert pin_pos["3"] == Point2D(21.27, 30.0)
    assert pin_pos["1"] == Point2D(22.54, 20.0)
    items = [i for i in ed.scene.items() if i.data(Qt.UserRole) == "component"]
    assert len(items) == 1 and items[0].rotation() == 90.0


# --- 4. Cable (W) y Esc por etapas -------------------------------------------

def test_escape_stages_pop_cancel_then_mode(editor, qapp):
    from klincad.ui.schematic_editor import EditorMode
    ed, proj = editor
    ed.set_mode(EditorMode.PLACE_WIRE)
    ed._pending_wire_start = Point2D(0.0, 0.0)
    ed._wire_path = [Point2D(0.0, 0.0), Point2D(10.0, 0.0), Point2D(10.0, 10.0)]
    # Esc fija lo ya puesto y sale limpio con un solo toque.
    assert ed.escape_wire_or_mode() == "fixed"
    assert ed._pending_wire_start is None and ed._wire_preview is None
    assert ed.mode is EditorMode.SELECT
    segs = [(w.start, w.end) for w in proj.schematic.wires]
    assert segs == [(Point2D(0.0, 0.0), Point2D(10.0, 0.0)),
                    (Point2D(10.0, 0.0), Point2D(10.0, 10.0))]
    # Sin cable en curso, Esc sale del modo sin tocar el modelo.
    ed.set_mode(EditorMode.PLACE_WIRE)
    assert ed.escape_wire_or_mode() == "mode"
    assert ed.mode is EditorMode.SELECT
    assert len(proj.schematic.wires) == 2


def test_escape_never_deletes_confirmed_wires(editor, qapp):
    from klincad.ui.schematic_editor import EditorMode
    ed, proj = editor
    ed.set_mode(EditorMode.PLACE_WIRE)
    ed._pending_wire_start = Point2D(0.0, 0.0)
    ed._wire_path = [Point2D(0.0, 0.0), Point2D(10.0, 0.0)]
    ed._flush_wire_path(Point2D(10.0, 0.0))
    assert len(proj.schematic.wires) == 1
    ed._pending_wire_start = Point2D(0.0, 5.0)
    ed._wire_path = [Point2D(0.0, 5.0), Point2D(8.0, 5.0)]
    _key(ed, Qt.Key_Escape)  # fija el tramo puesto y sale (no borra el confirmado)
    qapp.processEvents()
    assert len(proj.schematic.wires) == 2
    assert (Point2D(0.0, 5.0), Point2D(8.0, 5.0)) in [
        (w.start, w.end) for w in proj.schematic.wires]
    assert ed.mode is EditorMode.SELECT


def test_wire_flush_single_undo_and_orthogonal(editor, qapp):
    from klincad.ui.schematic_editor import EditorMode
    ed, proj = editor
    ed.set_mode(EditorMode.PLACE_WIRE)
    ed._pending_wire_start = Point2D(0.0, 0.0)
    ed._wire_path = [Point2D(0.0, 0.0)]
    ed._bump_wire_path(Point2D(10.0, 3.0))
    ed._flush_wire_path(Point2D(14.0, 9.0))
    qapp.processEvents()
    segs = [(w.start, w.end) for w in proj.schematic.wires]
    assert all(a.x == b.x or a.y == b.y for a, b in segs)
    assert ed.undo() is True
    assert proj.schematic.wires == []


def test_wire_double_click_same_point_no_zero_segment(editor, qapp):
    from klincad.ui.schematic_editor import EditorMode
    ed, proj = editor
    ed.set_mode(EditorMode.PLACE_WIRE)
    ed._pending_wire_start = Point2D(0.0, 0.0)
    ed._wire_path = [Point2D(0.0, 0.0), Point2D(10.0, 0.0)]
    ed._flush_wire_path(Point2D(10.0, 0.0))
    ed._flush_wire_path(Point2D(10.0, 0.0))
    qapp.processEvents()
    segs = [(w.start, w.end) for w in proj.schematic.wires]
    assert segs == [(Point2D(0.0, 0.0), Point2D(10.0, 0.0))]


# --- 5. Marcador visual DRC en esquemático -----------------------------------

class _Finding:
    def __init__(self, ref=None, target="", location=None, code="X", message="m"):
        self.object_ref = ref
        self.target = target
        self.location = location
        self.code = code
        self.message = message
        self.net_name = None


def test_drc_marker_single_arrow_cross_circle(editor, qapp):
    ed, proj = editor
    ed.place_component("MOSFET", Point2D(20.0, 20.0))
    pt = ed.highlight_finding(_Finding(ref="Q1", target="Q1.3",
                                       location=Point2D(99.0, 99.0)))
    qapp.processEvents()
    assert pt == Point2D(99.0, 99.0)
    markers = ed.highlight_marker_items()
    kinds = sorted(str(i.data(Qt.UserRole + 2)) for i in markers)
    assert kinds == ["arrow", "circle", "cross"]
    from PySide6.QtWidgets import QGraphicsItem
    assert all(not (i.flags() & QGraphicsItem.ItemIsSelectable) for i in markers)
    ed.highlight_finding(_Finding(location=Point2D(5.0, 5.0)))
    qapp.processEvents()
    assert len(ed.highlight_marker_items()) == 3
    assert ed._highlight_point == Point2D(5.0, 5.0)
    ed.refresh()
    qapp.processEvents()
    assert len(ed.highlight_marker_items()) == 3
    ed.clear_highlight()
    qapp.processEvents()
    assert ed.highlight_marker_items() == []
    assert ed._highlight_point is None


def test_drc_marker_points_to_pin_without_location(editor, qapp):
    ed, proj = editor
    comp = ed.place_component("MOSFET", Point2D(20.0, 20.0))
    pt = ed.highlight_finding(_Finding(ref="Q1", target="Q1.3", location=None))
    assert pt == ed.pin_absolute_positions("Q1")["3"]
    assert pt == Point2D(30.0, 18.73)
    assert len(ed.highlight_marker_items()) == 3


def test_drc_marker_centers_view_on_point(editor, qapp):
    ed, proj = editor
    ed.view.resize(400, 300)
    qapp.processEvents()
    ed.highlight_finding(_Finding(location=Point2D(100.0, 100.0)))
    qapp.processEvents()
    center = ed.view.mapToScene(ed.view.viewport().rect().center())
    assert abs(center.x() - 100.0) < 5.0 and abs(center.y() - 100.0) < 5.0


def test_main_window_drc_row_shows_marker_and_clear(qapp):
    from klincad.ui.main_window import MainWindow
    win = MainWindow(Project(name="DrcMarker"))
    win.show()
    qapp.processEvents()
    try:
        ed = win.schematic_editor
        fuse = ed.place_component("FUSE", Point2D(60.0, 60.0))
        win.run_drc_now()
        qapp.processEvents()
        row = next((i for i, f in enumerate(win.drc_panel.findings)
                    if (f.object_ref or "") == fuse.ref), 0)
        win.drc_panel.table.selectRow(row)
        qapp.processEvents()
        assert len(ed.highlight_marker_items()) == 3
        assert ed._highlight_point is not None
        win._on_finding_selected(None)
        qapp.processEvents()
        assert ed.highlight_marker_items() == []
        assert ed._highlight_point is None
    finally:
        win.close()


# --- 6. Borrado múltiple atómico (Supr) + viewport sin cartel --------------

def _select_all_kinds(ed):
    from klincad.ui.schematic_editor import ROLE_KIND
    n = 0
    for item in ed.scene.items():
        kind = item.data(ROLE_KIND)
        if kind in ("component", "wire", "net_label"):
            item.setSelected(True)
            n += 1
    return n


def test_delete_selection_removes_all_selected_atomically(editor, qapp):
    ed, proj = editor
    ed.place_component("R", Point2D(10.0, 10.0))
    ed.place_component("C", Point2D(30.0, 10.0))
    keep = ed.place_component("LED", Point2D(60.0, 10.0))
    ed.add_wire(Point2D(0.0, 0.0), Point2D(10.0, 0.0))
    ed.add_wire(Point2D(0.0, 5.0), Point2D(10.0, 5.0))
    ed.add_net_label("GND", Point2D(50.0, 10.0))
    ed.add_net_label("VCC", Point2D(70.0, 10.0))
    qapp.processEvents()
    # Deselecciona el componente LED: debe sobrevivir al borrado múltiple.
    from klincad.ui.schematic_editor import ROLE_KIND, ROLE_REF
    for item in ed.scene.items():
        if item.data(ROLE_KIND) == "component" and item.data(ROLE_REF) == keep.ref:
            item.setSelected(False)
    ed.scene.clearSelection()
    # Re-selecciona todo menos el LED (clearSelection no respeta el gesto).
    for item in ed.scene.items():
        if item.data(ROLE_KIND) == "component" and item.data(ROLE_REF) == keep.ref:
            continue
        if item.data(ROLE_KIND) in ("component", "wire", "net_label"):
            item.setSelected(True)
    qapp.processEvents()
    assert len(ed.selected_components()) == 2
    assert ed.delete_selection() is True
    qapp.processEvents()
    assert [c.ref for c in proj.schematic.components] == [keep.ref]
    assert proj.schematic.wires == []
    assert proj.schematic.net_labels == []
    # Un solo Ctrl+Z restaura todo (paso atómico).
    assert ed.undo() is True
    qapp.processEvents()
    assert len(proj.schematic.components) == 3
    assert len(proj.schematic.wires) == 2
    assert len(proj.schematic.net_labels) == 2


def test_delete_key_removes_multiple_selection(editor, qapp):
    ed, proj = editor
    ed.place_component("R", Point2D(10.0, 10.0))
    ed.place_component("R", Point2D(30.0, 10.0))
    qapp.processEvents()
    _select_all_kinds(ed)
    qapp.processEvents()
    _key(ed, Qt.Key_Delete)
    qapp.processEvents()
    assert proj.schematic.components == []


def test_viewport_has_no_long_shortcuts_tooltip(editor, qapp):
    ed, proj = editor
    # Sin cartel largo en el viewport: con mouse quieto/lento no debe colgar.
    assert ed.view.toolTip() == ""
    ed.place_component("R", Point2D(10.0, 10.0))
    ed.refresh()
    qapp.processEvents()


# --- 7. Espaciado pines / cable fiel / marcador por fila (microtarea) ---------

def test_pin_labels_wider_spacing_and_margin(editor, qapp):
    ed, _proj = editor
    from klincad.ui.schematic_editor import (
        PIN_FONT_PT, pin_label_layout, text_width_mm,
    )
    comp = ed.place_component("MOSFET", Point2D(10.0, 10.0))
    comp.value = "IRLZ44N"; ed.refresh(); qapp.processEvents()
    layout = pin_label_layout(comp)
    for pin in comp.pins:
        label, side, tx, _ty = layout[str(pin.number)]
        w = text_width_mm(label, PIN_FONT_PT)
        margin = (float(pin.position.x) - (tx + w)) if side == "L" else (tx - float(pin.position.x))
        assert margin >= 4.6 - 1e-9, (pin.number, margin)
    for side in ("L", "R"):
        ys = sorted(v[3] for v in layout.values() if v[1] == side)
        for a, b in zip(ys, ys[1:]):
            assert b - a >= 4.2 - 1e-9


def test_wire_outward_from_right_pin_no_downward_first_bend(editor, qapp):
    from klincad.ui.schematic_editor import EditorMode
    ed, proj = editor
    ed.place_component("R", Point2D(10.0, 10.0))
    pin2 = ed.pin_absolute_positions("R1")["2"]  # (20,10), lado R
    end = Point2D(pin2.x + 3.0, pin2.y + 6.0)
    ed.set_mode(EditorMode.PLACE_WIRE); ed.set_orthogonal(True)
    ed._pending_wire_start = pin2; ed._wire_path = [pin2]
    ed._update_wire_preview(end); qapp.processEvents()
    p = ed._wire_preview.path()
    pts = [(round(p.elementAt(i).x, 6), round(p.elementAt(i).y, 6)) for i in range(p.elementCount())]
    assert pts[0] == (pin2.x, pin2.y) and pts[-1] == (end.x, end.y)
    assert pts[1] == (end.x, pin2.y)  # primero hacia afuera (horizontal)
    ed._bump_wire_path(end); ed._flush_wire_path(end); qapp.processEvents()
    segs = [(w.start, w.end) for w in proj.schematic.wires]
    assert segs == [(pin2, Point2D(end.x, pin2.y)), (Point2D(end.x, pin2.y), end)]
    # Ortogonal off: tramo directo clic→clic, sin codo inyectado.
    proj.schematic.wires.clear(); ed.set_orthogonal(False)
    ed._pending_wire_start = pin2; ed._wire_path = [pin2]
    ed._flush_wire_path(end); qapp.processEvents()
    assert [(w.start, w.end) for w in proj.schematic.wires] == [(pin2, end)]


def test_drc_marker_moves_for_each_distinct_row(qapp):
    from klincad.ui.main_window import MainWindow
    win = MainWindow(Project(name="DrcRows")); win.show(); qapp.processEvents()
    try:
        ed = win.schematic_editor
        ed.place_component("FUSE", Point2D(60.0, 60.0))
        ed.place_component("R", Point2D(20.0, 20.0))
        win.run_drc_now(); qapp.processEvents()
        seen_points = []
        for row in range(len(win.drc_panel.findings)):
            win.drc_panel.table.selectRow(row); qapp.processEvents()
            win.drc_panel.table.cellClicked.emit(row, 0); qapp.processEvents()
            assert len(ed.highlight_marker_items()) == 3, row
            assert ed._highlight_point is not None, row
            seen_points.append(ed._highlight_point)
        assert len({(p.x, p.y) for p in seen_points}) >= 3
        win._on_finding_selected(None); qapp.processEvents()
        assert ed.highlight_marker_items() == [] and ed._highlight_point is None
    finally:
        win.close(); qapp.processEvents()

    assert ed.view.toolTip() == ""


def test_palette_readable_label_keeps_canonical_code(editor, qapp):
    ed, _proj = editor
    from klincad.ui.schematic_editor import symbol_display_label
    assert symbol_display_label("R") == "R — Resistencia (R)"
    assert symbol_display_label("Y") == "Y — Cristal (Y)"
    assert symbol_display_label("MOSFET").startswith("MOSFET — ")
    assert symbol_display_label("MOSFET").endswith("(Q)")
    assert symbol_display_label("LED").endswith("(LED)")
    assert symbol_display_label("Q").endswith("(Q)")
    combo = ed.symbol_combo
    idx = combo.findText("R")
    assert idx >= 0 and combo.itemText(idx) == "R"
    assert combo.itemData(idx, Qt.UserRole) == "R"
    assert combo.itemData(idx, Qt.ToolTipRole) == "R — Resistencia (R)"
    ed.symbol_filter_edit.setText("cristal")
    qapp.processEvents()
    items = [combo.itemText(i) for i in range(combo.count())]
    assert "Y" in items
    y_idx = combo.findText("Y")
    assert combo.itemData(y_idx, Qt.ToolTipRole) == "Y — Cristal (Y)"
    ed.symbol_filter_edit.setText("")
    qapp.processEvents()
    assert combo.findText("R") >= 0


# --- 8. Regresiones: droop desde vértice vacío, margen 5.4/centrado, clipboard múltiple ---

def test_wire_empty_vertex_horizontal_first_no_droop(editor, qapp):
    from klincad.ui.schematic_editor import EditorMode
    ed, proj = editor
    ed.set_orthogonal(True)
    ed.set_mode(EditorMode.PLACE_WIRE)
    start, end = Point2D(30.0, 10.0), Point2D(33.0, 30.0)  # sin pin: vértice vacío
    ed._pending_wire_start = start
    ed._wire_path = [start]
    assert ed._orthogonal_elbow(start, end) == Point2D(33.0, 10.0)
    ed._update_wire_preview(end); qapp.processEvents()
    p = ed._wire_preview.path()
    pts = [(round(p.elementAt(i).x, 6), round(p.elementAt(i).y, 6))
           for i in range(p.elementCount())]
    assert pts == [(30.0, 10.0), (33.0, 10.0), (33.0, 30.0)]  # jamás (30,30) primero
    ed._bump_wire_path(end); ed._flush_wire_path(end); qapp.processEvents()
    assert [(w.start, w.end) for w in proj.schematic.wires] == [
        (start, Point2D(33.0, 10.0)), (Point2D(33.0, 10.0), end)]


def test_pin_labels_margin_54_and_centered_no_cascade(editor, qapp):
    ed, _proj = editor
    from klincad.ui.schematic_editor import (
        PIN_FONT_PT, pin_label_layout, text_width_mm,
    )
    comp = ed.place_component("MCU", Point2D(10.0, 10.0))
    layout = pin_label_layout(comp)
    for pin in comp.pins:
        label, side, tx, _ty = layout[str(pin.number)]
        w = text_width_mm(label, PIN_FONT_PT)
        margin = (float(pin.position.x) - (tx + w)) if side == "L" else (tx - float(pin.position.x))
        assert margin >= 5.4 - 1e-9, (pin.number, margin)
    for side in ("L", "R"):  # bloque centrado: media de etiquetas == media de pines (+1 baseline)
        pins = [p for p in comp.pins if layout[str(p.number)][1] == side]
        if len(pins) < 2:
            continue
        tys = sorted(layout[str(p.number)][3] for p in pins)
        pys = [float(p.position.y) for p in pins]
        assert (tys[0] + tys[-1]) / 2 == pytest.approx((min(pys) + max(pys)) / 2 + 1.0, abs=1e-6)
        for a, b in zip(tys, tys[1:]):
            assert b - a >= 4.2 - 1e-9


def test_wire_click_to_click_vertices_exact_orthogonal(editor, qapp):
    """Clics sucesivos (W, ortogonal): cada vértice fijado es el punto
    exacto clicado; el codo ortogonal solo se materializa al confirmar
    (como quiebre limpio), nunca como escalón/bajada automática fijada."""
    from klincad.ui.schematic_editor import EditorMode
    ed, proj = editor
    ed.set_orthogonal(True)
    ed.set_snap_to_grid(True)
    ed.set_snap_to_pins(False)
    ed.set_mode(EditorMode.PLACE_WIRE)
    clicks = [Point2D(0.0, 0.0), Point2D(30.0, 10.0), Point2D(33.0, 30.0)]
    # Primer clic fija el inicio; cada clic posterior agrega SOLO ese
    # vértice (sin codo inyectado en _wire_path).
    for i, pt in enumerate(clicks):
        if i == 0:
            ed._pending_wire_start = pt
            ed._wire_path = [pt]
        else:
            ed._bump_wire_path(pt)
        assert ed._wire_path == clicks[: i + 1], ed._wire_path
        assert ed._wire_path[-1] == pt
        # El preview nunca muta la lista de vértices fijados.
        ed._update_wire_preview(Point2D(pt.x + 2.0, pt.y + 2.0))
        qapp.processEvents()
        assert ed._wire_path == clicks[: i + 1]
    _key(ed, Qt.Key_Escape)
    qapp.processEvents()
    assert ed._pending_wire_start is None and ed._wire_path == []
    assert ed.mode is EditorMode.SELECT
    # Segments: ortogonal con un solo quiebre limpio por tramo clic→clic,
    # sin bajadas previas ni escalones repetidos: (0,0)->(30,0)->(30,10)
    # ->(33,10)->(33,30).
    assert [(w.start, w.end) for w in proj.schematic.wires] == [
        (Point2D(0.0, 0.0), Point2D(30.0, 0.0)),
        (Point2D(30.0, 0.0), Point2D(30.0, 10.0)),
        (Point2D(30.0, 10.0), Point2D(33.0, 10.0)),
        (Point2D(33.0, 10.0), Point2D(33.0, 30.0)),
    ]
    # Cada vértice clicado quedó como extremo de algún segmento.
    verts = {w.start for w in proj.schematic.wires} | {w.end for w in proj.schematic.wires}
    assert set(clicks) <= verts


def test_wire_click_to_click_escape_keeps_traced(editor, qapp):
    """Esc fija los segmentos ya colocados y sale sin borrar lo dibujado."""
    from klincad.ui.schematic_editor import EditorMode
    ed, proj = editor
    ed.set_orthogonal(False)
    ed.set_snap_to_grid(True)
    ed.set_snap_to_pins(False)
    ed.set_mode(EditorMode.PLACE_WIRE)
    clicks = [Point2D(5.0, 5.0), Point2D(15.0, 5.0), Point2D(15.0, 17.0),
              Point2D(28.0, 17.0)]
    ed._pending_wire_start = clicks[0]
    ed._wire_path = [clicks[0]]
    for pt in clicks[1:]:
        ed._bump_wire_path(pt)
        assert ed._wire_path[-1] == pt
    assert ed._wire_path == clicks
    _key(ed, Qt.Key_Escape)
    qapp.processEvents()
    assert ed.mode is EditorMode.SELECT
    assert ed._pending_wire_start is None
    # Sin ortogonal: tramo directo clic→clic, todo lo trazado conservado.
    assert [(w.start, w.end) for w in proj.schematic.wires] == list(
        zip(clicks, clicks[1:]))


def test_wire_orthogonal_preview_does_not_fix_vertices(editor, qapp):
    """Mover el cursor (preview) no altera vértices ya confirmados."""
    from klincad.ui.schematic_editor import EditorMode
    ed, proj = editor
    ed.set_orthogonal(True)
    ed.set_snap_to_pins(False)
    ed.set_mode(EditorMode.PLACE_WIRE)
    ed._pending_wire_start = Point2D(10.0, 10.0)
    ed._wire_path = [Point2D(10.0, 10.0)]
    ed._bump_wire_path(Point2D(20.0, 10.0))
    before = list(ed._wire_path)
    for cur in (Point2D(21.0, 35.0), Point2D(60.0, 11.0), Point2D(20.0, 10.0)):
        ed._update_wire_preview(cur)
        qapp.processEvents()
        assert ed._wire_path == before
        assert ed._wire_preview is not None
        p = ed._wire_preview.path()
        pts = [(round(p.elementAt(i).x, 6), round(p.elementAt(i).y, 6))
               for i in range(p.elementCount())]
        assert pts[0] == (10.0, 10.0)
        assert proj.schematic.wires == []  # preview no confirma nada
    ed.escape_wire_or_mode()
    qapp.processEvents()
    assert [(w.start, w.end) for w in proj.schematic.wires] == [
        (Point2D(10.0, 10.0), Point2D(20.0, 10.0))]


def test_clipboard_copy_cut_paste_multiple_schematic(editor, qapp):
    from klincad.ui.schematic_editor import ROLE_KIND, ROLE_REF
    ed, proj = editor
    r1 = ed.place_component("R", Point2D(10.0, 10.0))
    c1 = ed.place_component("C", Point2D(30.0, 10.0))
    keep = ed.place_component("LED", Point2D(60.0, 10.0))
    ed.add_wire(Point2D(0.0, 0.0), Point2D(10.0, 0.0))
    ed.add_wire(Point2D(0.0, 5.0), Point2D(10.0, 5.0))
    ed.add_net_label("GND", Point2D(50.0, 10.0))
    qapp.processEvents()
    ed.scene.clearSelection()
    for item in ed.scene.items():
        if item.data(ROLE_KIND) == "component" and item.data(ROLE_REF) == keep.ref:
            continue
        if item.data(ROLE_KIND) in ("component", "wire", "net_label"):
            item.setSelected(True)
    qapp.processEvents()
    orig = {c.ref: (float(c.position.x), float(c.position.y))
            for c in proj.schematic.components if c.ref != keep.ref}
    assert ed.copy_selection() is True
    assert ed.paste_selection() is True; qapp.processEvents()
    assert len(proj.schematic.components) == 5  # 3 originales + 2 pegados (refs únicas)
    assert len({c.ref for c in proj.schematic.components}) == 5
    assert len(proj.schematic.wires) == 4 and len(proj.schematic.net_labels) == 2
    pasted = [c for c in proj.schematic.components if c.ref not in orig and c.ref != keep.ref]
    assert len(pasted) == 2
    dx = sorted(c.position.x for c in pasted)  # offset uniforme: relativa preservada
    assert dx[1] - dx[0] == pytest.approx(orig[c1.ref][0] - orig[r1.ref][0])
    # Corte de los originales: un solo undo restaura todo lo cortado.
    ed.scene.clearSelection()
    for item in ed.scene.items():
        if item.data(ROLE_KIND) == "component" and item.data(ROLE_REF) in orig:
            item.setSelected(True)
    qapp.processEvents()
    assert ed.cut_selection() is True; qapp.processEvents()
    assert not ({c.ref for c in proj.schematic.components} & set(orig))
    assert ed.undo() is True; qapp.processEvents()
    assert set(orig) <= {c.ref for c in proj.schematic.components}




def test_wire_real_viewport_clicks_exact_vertices_and_escape(editor, qapp):
    """Eventos reales del viewport (QTest): primer clic fija el punto
    exacto, cada clic posterior se fija en el punto snapeado clicado y
    mover el cursor no fija nada; Esc conserva lo trazado."""
    from PySide6.QtCore import QPointF
    from PySide6.QtTest import QTest
    from klincad.ui.schematic_editor import EditorMode

    ed, proj = editor
    ed.set_snap_to_pins(False)
    ed.set_snap_to_grid(True)
    ed.set_grid_mm(1.0)
    ed.set_orthogonal(False)
    ed.set_mode(EditorMode.PLACE_WIRE)
    ed.view.viewport().setFocus()
    qapp.processEvents()

    def to_view(x, y):
        p = ed.view.mapFromScene(QPointF(float(x), float(y)))
        return type(p)(int(round(p.x())), int(round(p.y())))

    def click(x, y):
        pos = to_view(x, y)
        QTest.mousePress(ed.view.viewport(), Qt.LeftButton, Qt.NoModifier, pos)
        qapp.processEvents()
        QTest.mouseRelease(ed.view.viewport(), Qt.LeftButton, Qt.NoModifier, pos)
        qapp.processEvents()

    def move(x, y):
        QTest.mouseMove(ed.view.viewport(), to_view(x, y))
        qapp.processEvents()

    expected = ed.snap_position(Point2D(10.0, 10.0))
    click(10.0, 10.0)
    assert ed._pending_wire_start == expected
    assert ed._wire_path == [expected]
    move(24.0, 31.0)  # mover el cursor NO fija vértices ni baja en vertical
    assert ed._wire_path == [expected]
    assert ed._wire_preview is not None
    p2 = ed.snap_position(Point2D(20.0, 10.0))
    click(20.0, 10.0)  # próximo tramo nace exactamente en el vértice fijado
    assert ed._wire_path == [expected, p2]
    p3 = ed.snap_position(Point2D(24.0, 30.0))
    click(24.0, 30.0)
    assert ed._wire_path == [expected, p2, p3]
    _key(ed, Qt.Key_Escape)
    qapp.processEvents()
    assert ed.mode is EditorMode.SELECT
    assert ed._pending_wire_start is None and ed._wire_path == []
    assert [(w.start, w.end) for w in proj.schematic.wires] == [
        (expected, p2), (p2, p3)]
