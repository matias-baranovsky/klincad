"""Ergonomia UI: sync Propiedades, atajos, IA desde UI y exportaciones offscreen."""
from __future__ import annotations

import os
import sys
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtGui import QKeyEvent  # noqa: E402
from PySide6.QtWidgets import QApplication, QLineEdit  # noqa: E402

from klincad.core.model import Component, Pin, Point2D, Project, Schematic  # noqa: E402


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication(sys.argv)


@pytest.fixture()
def window(qapp):
    from klincad.ui.main_window import MainWindow

    comp = Component(ref="U1", symbol_name="MCU", value="STM32",
                     footprint_name="LQFP-32", position=Point2D(10.0, 10.0),
                     pins=[Pin(number="1", name="VDD")])
    win = MainWindow(Project(name="Ergo", schematic=Schematic(components=[comp])))
    win.show()
    qapp.processEvents()
    yield win
    win.close()
    qapp.processEvents()


def _key(widget, key):
    ev = QKeyEvent(QKeyEvent.KeyPress, key, Qt.NoModifier)
    widget.keyPressEvent(ev)
    return ev


def test_properties_sync_canvas_and_back(window, qapp):
    win = window
    win.schematic_editor.focus_component("U1")
    qapp.processEvents()
    panel = win.properties_panel
    assert panel.selected_component() is not None
    assert panel.component_ref_edit.text() == "U1"
    assert panel.component_value_edit.text() == "STM32"
    assert panel.footprint_name_edit.text() == "LQFP-32"
    panel.position_x_spin.setValue(20.0)
    panel.position_y_spin.setValue(30.0)
    panel.rotation_spin.setValue(90.0)
    panel.apply_edits()
    qapp.processEvents()
    comp = win.project.schematic.components[0]
    assert comp.position == Point2D(20.0, 30.0)
    assert comp.rotation_deg == 90.0
    assert win.schematic_editor.selected_component() is not None
    assert win.schematic_editor.selected_component().ref == "U1"
    win.schematic_editor.place_component("LDO", Point2D(60.0, 10.0))
    qapp.processEvents()
    refs = [panel.component_combo.itemText(i) for i in range(panel.component_combo.count())]
    assert any(r.startswith("U") for r in refs)
    win.schematic_editor.focus_component("U1")
    qapp.processEvents()
    assert win.schematic_editor.delete_selection() is True
    qapp.processEvents()
    assert win.schematic_editor.selected_component() is None


def _key_ctrl(widget, key, shift=False):
    mods = Qt.ControlModifier | (Qt.ShiftModifier if shift else Qt.NoModifier)
    ev = QKeyEvent(QKeyEvent.KeyPress, key, mods)
    widget.keyPressEvent(ev)
    return ev


def _key_shift(widget, key):
    ev = QKeyEvent(QKeyEvent.KeyPress, key, Qt.ShiftModifier)
    widget.keyPressEvent(ev)
    return ev


def test_rotation_precise_and_undo_redo(window, qapp):
    from klincad.ui.schematic_editor import (
        ROTATION_STEP_DEG, normalize_rotation_deg,
    )
    ed = window.schematic_editor
    comp = ed.place_component("R", Point2D(10.0, 10.0))
    ed.focus_component(comp.ref)
    qapp.processEvents()
    # R simple: paso fino configurable (default 5°); Ctrl+R retrocede.
    assert ed.fine_rotation_step_deg == 5.0
    _key(ed, Qt.Key_R)
    assert comp.rotation_deg == 5.0
    _key_ctrl(ed, Qt.Key_R)
    assert comp.rotation_deg == 0.0
    # El spin de la toolbar cambia el paso fino (persistido en el editor).
    ed.fine_rotation_spin.setValue(15.0)
    qapp.processEvents()
    assert ed.fine_rotation_step_deg == 15.0
    _key(ed, Qt.Key_R)
    assert comp.rotation_deg == 15.0
    ed.fine_rotation_spin.setValue(5.0)
    qapp.processEvents()
    comp.rotation_deg = 0.0
    # Shift+R rota exacto 90° por paso y vuelve a 0 tras 4 pulsaciones.
    for expected in (90.0, 180.0, 270.0, 0.0):
        _key_shift(ed, Qt.Key_R)
        assert comp.rotation_deg == expected
    # Normalización: 450° -> 90°, -90° -> 270°, sin deriva de float.
    assert normalize_rotation_deg(450.0) == 90.0
    assert normalize_rotation_deg(-90.0) == 270.0
    # Sin deriva: pasos exactos de 90° nunca acumulan residuo de float.
    acc = 0.0
    for _ in range(4):
        acc = normalize_rotation_deg(acc + ROTATION_STEP_DEG)
    assert acc == 0.0
    with pytest.raises(ValueError):
        normalize_rotation_deg(float("inf"))
    # Ctrl+Z deshace la última rotación Shift+R (vuelve a 270°); Ctrl+Y rehace a 0°.
    _key_ctrl(ed, Qt.Key_Z)
    qapp.processEvents()
    assert ed.get_component(comp.ref).rotation_deg == 270.0
    _key_ctrl(ed, Qt.Key_Y)
    qapp.processEvents()
    assert ed.get_component(comp.ref).rotation_deg == 0.0


def test_clipboard_and_placement_flow(window, qapp):
    from klincad.ui.schematic_editor import EditorMode
    ed = window.schematic_editor
    comp = ed.place_component("R", Point2D(10.0, 10.0))
    ed.focus_component(comp.ref)
    qapp.processEvents()
    # Ctrl+C copiar + Ctrl+V pegar (nueva ref, desplazado 2.54 mm).
    _key_ctrl(ed, Qt.Key_C)
    assert ed.has_clipboard() is True
    _key_ctrl(ed, Qt.Key_V)
    qapp.processEvents()
    refs = [c.ref for c in window.project.schematic.components]
    assert len(refs) == 3 and comp.ref in refs  # U1 (fixture) + original + pegado
    pasted = ed.get_component(ed.selected_component().ref)
    assert pasted is not None and pasted.ref != comp.ref
    # Pegado desplazado (+2.54 mm) y snapeado a la grilla/pin.
    assert pasted.position != comp.position
    # Ctrl+X cortar: pega el original se elimina y queda el portapapeles.
    ed.focus_component(comp.ref)
    qapp.processEvents()
    _key_ctrl(ed, Qt.Key_X)
    qapp.processEvents()
    assert ed.get_component(comp.ref) is None
    # Ctrl+Z restaura lo cortado.
    _key_ctrl(ed, Qt.Key_Z)
    qapp.processEvents()
    assert ed.get_component(comp.ref) is not None
    # Flujo de colocación: elegir en el buscador + armar + modo PLACE_COMPONENT.
    ed.symbol_combo.setCurrentText("C")
    qapp.processEvents()
    assert ed.arm_current_symbol() == "C"
    assert ed.mode is EditorMode.PLACE_COMPONENT
    placed = ed.place_component("C", Point2D(30.0, 10.0))
    assert placed.symbol_name == "C"


def test_shortcuts_and_orthogonal(window, qapp):
    ed = window.schematic_editor
    comp = ed.place_component("R", Point2D(10.0, 10.0))
    ed.focus_component(comp.ref)
    qapp.processEvents()
    _key(ed, Qt.Key_W)
    from klincad.ui.schematic_editor import EditorMode
    assert ed.mode is EditorMode.PLACE_WIRE
    assert "Cable" in ed.mode_label.text()
    _key(ed, Qt.Key_S)
    assert ed.mode is EditorMode.SELECT
    _key(ed, Qt.Key_Escape)
    assert ed.mode is EditorMode.SELECT
    _key(ed, Qt.Key_R)
    assert comp.rotation_deg == 5.0  # R simple: paso fino (5°)
    _key_shift(ed, Qt.Key_R)
    assert comp.rotation_deg == 95.0  # Shift+R: +90°
    ed.set_orthogonal(True)
    assert ed._orthogonalize(Point2D(0.0, 0.0), Point2D(8.0, 3.0)) == Point2D(8.0, 0.0)
    assert ed._orthogonalize(Point2D(0.0, 0.0), Point2D(3.0, 8.0)) == Point2D(0.0, 8.0)
    _key(ed, Qt.Key_Plus)
    _key(ed, Qt.Key_Minus)
    assert ed.delete_selection() is True


def test_symbol_filter(window, qapp):
    ed = window.schematic_editor
    ed.symbol_filter_edit.setText("can")
    qapp.processEvents()
    items = [ed.symbol_combo.itemText(i) for i in range(ed.symbol_combo.count())]
    assert "J_CAN" in items
    ed.symbol_filter_edit.setText("")
    qapp.processEvents()
    ed.symbol_category_combo.setCurrentText("Potencia")
    qapp.processEvents()
    items = [ed.symbol_combo.itemText(i) for i in range(ed.symbol_combo.count())]
    assert "LDO" in items or "REG" in items


def test_ai_panel_heuristic_and_modes(window, qapp):
    win = window
    assert hasattr(win, "ai_panel")
    assert hasattr(win, "ai_output")
    win.ai_panel.mode_combo.setCurrentText("heuristic")
    cfg = win.ai_panel.build_config()
    assert cfg is not None and cfg.mode.value == "heuristic"
    assert win.request_ai_suggestions(heuristic_only=True) is True
    deadline = time.time() + 5
    while time.time() < deadline:
        qapp.processEvents()
        if win.ai_output.toPlainText():
            break
        time.sleep(0.05)
    assert win.ai_output.toPlainText()
    win.ai_panel.mode_combo.setCurrentText("byok")
    win.ai_panel.endpoint_edit.setText("https://api.example.test/v1")
    secret = "sk-test-secret-ergonomia"
    win.ai_panel.api_key_edit.setText(secret)
    cfg2 = win.ai_panel.build_config()
    assert cfg2 is not None and cfg2.api_key == secret
    assert secret not in repr(cfg2)
    assert win.ai_panel.api_key_edit.echoMode() == QLineEdit.EchoMode.Password


def test_exports_from_ui(window, qapp, tmp_path):
    win = window
    hb = win.export_board_hw(tmp_path / "out_hw")
    assert hb is not None
    assert (tmp_path / "out_hw" / "board_hw.h").exists()
    assert (tmp_path / "out_hw" / "klinbench_manifest.json").exists()
    bom = win.export_bom(tmp_path / "out_bom", fmt="csv")
    assert bom and os.path.exists(bom)
    bomj = win.export_bom(tmp_path / "out_bom", fmt="json")
    assert bomj and os.path.exists(bomj)
    fab = win.export_fabrication(tmp_path / "out_fab")
    assert fab is not None
    assert (tmp_path / "out_fab" / "fabrication_summary.json").exists()
    assert (tmp_path / "out_fab" / "drill_report.json").exists()
    assert win.export_board_hw_action is not None
    assert win.export_bom_csv_action is not None
    assert win.export_fabrication_action is not None
    assert win.run_drc_action.shortcut().toString() == "Ctrl+Shift+D"
    qapp.processEvents()


def test_pcb_shortcuts_and_mode_label(window, qapp):
    from klincad.ui.pcb_editor import PcbEditorMode

    ed = window.pcb_editor
    placed = ed.place_footprint("TP_Pad", Point2D(5.0, 5.0))
    ed.focus_footprint(placed.ref)
    qapp.processEvents()
    _key(ed, Qt.Key_W)
    assert ed.mode is PcbEditorMode.PLACE_TRACK
    assert "Pista" in ed.mode_label.text()
    _key(ed, Qt.Key_S)
    assert ed.mode is PcbEditorMode.SELECT
    _key(ed, Qt.Key_R)
    assert placed.rotation_deg == 5.0  # R simple: paso fino (5°)
    _key_shift(ed, Qt.Key_R)
    assert placed.rotation_deg == 95.0  # Shift+R: +90°
    assert ed._orthogonalize(Point2D(0.0, 0.0), Point2D(9.0, 2.0)) == Point2D(9.0, 0.0)




def test_picking_symbol_arms_placement_without_P(qapp):
    """Elegir símbolo en el combo arma colocación: un clic en el canvas coloca."""
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    from klincad.ui.schematic_editor import EditorMode

    from klincad.ui.main_window import MainWindow

    project = Project(name="Pick")
    win = MainWindow(project)
    win.show()
    qapp.processEvents()
    try:
        ed = win.schematic_editor
        ed.symbol_combo.setCurrentText("R")
        qapp.processEvents()
        assert ed.mode is EditorMode.PLACE_COMPONENT
        pos = ed.view.viewport().rect().center()
        QTest.mouseClick(ed.view.viewport(), Qt.LeftButton,
                         Qt.NoModifier, pos)
        qapp.processEvents()
        assert any(c.symbol_name == "R"
                   for c in project.schematic.components)
    finally:
        win.close()
        qapp.processEvents()


def test_ctrl_z_real_key_on_viewport_undoes(qapp):
    """Ctrl+Z con foco real en el viewport deshace la rotación con R."""
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    from klincad.ui.main_window import MainWindow

    project = Project(name="UndoReal")
    win = MainWindow(project)
    win.show()
    qapp.processEvents()
    try:
        ed = win.schematic_editor
        comp = ed.place_component("R", Point2D(10, 10))
        ed.focus_component(comp.ref)
        ed.view.setFocus()
        qapp.processEvents()
        QTest.keyClick(ed.view.viewport(), Qt.Key_R)
        qapp.processEvents()
        assert ed.get_component(comp.ref).rotation_deg == 5.0  # R: paso fino
        QTest.keyClick(ed.view.viewport(), Qt.Key_R, Qt.ShiftModifier)
        qapp.processEvents()
        assert ed.get_component(comp.ref).rotation_deg == 95.0  # Shift+R: +90°
        QTest.keyClick(ed.view.viewport(), Qt.Key_Z, Qt.ControlModifier)
        qapp.processEvents()
        assert ed.get_component(comp.ref).rotation_deg == 5.0
    finally:
        win.close()
        qapp.processEvents()
