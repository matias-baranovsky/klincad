"""Panel Propiedades -> canvas inmediato (sin mover ni re-seleccionar) + undo."""
from __future__ import annotations

import os
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

pytest.importorskip("PySide6")

from PySide6.QtWidgets import QApplication  # noqa: E402

from klincad.core.model import (  # noqa: E402
    Component, Pin, Point2D, Project, Schematic,
)
from klincad.ui.schematic_editor import ROLE_REF  # noqa: E402


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication(sys.argv)


@pytest.fixture()
def window(qapp):
    from klincad.ui.main_window import MainWindow

    comp = Component(ref="R1", symbol_name="R", value="10k",
                     footprint_name="R_0805", position=Point2D(10.0, 10.0),
                     pins=[Pin(number="1", name="A"), Pin(number="2", name="B")])
    win = MainWindow(Project(name="Live",
                             schematic=Schematic(components=[comp])))
    win.show()
    qapp.processEvents()
    win.schematic_editor.focus_component("R1")
    qapp.processEvents()
    yield win
    win.close()
    qapp.processEvents()


def _item(win, ref):
    return next((i for i in win.schematic_editor.scene.items()
                 if i.data(ROLE_REF) == ref), None)


def _selected_ref(win):
    sel = win.schematic_editor.selected_component()
    return sel.ref if sel is not None else None


def test_value_edit_updates_canvas_immediately(window, qapp):
    win = window
    ed = win.schematic_editor
    depth = len(ed._undo_stack)
    win.properties_panel.component_value_edit.setText("4k7")
    win.properties_panel.component_value_edit.editingFinished.emit()
    qapp.processEvents()
    assert win.project.schematic.components[0].value == "4k7"
    assert _item(win, "R1") is not None
    assert _item(win, "R1").component.value == "4k7"
    assert _selected_ref(win) == "R1"  # sin mover ni re-seleccionar
    assert len(ed._undo_stack) == depth + 1  # exactamente un paso undo
    assert ed.undo() is True
    qapp.processEvents()
    assert win.project.schematic.components[0].value == "10k"


def test_ref_rename_updates_canvas_pcb_and_undo(window, qapp):
    win = window
    placed = win.pcb_editor.place_footprint("R_0805", Point2D(20.0, 20.0),
                                            ref="R1")
    qapp.processEvents()
    win.schematic_editor.focus_component("R1")
    qapp.processEvents()
    panel = win.properties_panel
    panel.component_ref_edit.setText("R9")
    panel.component_ref_edit.editingFinished.emit()
    qapp.processEvents()
    comp = win.project.schematic.components[0]
    assert comp.ref == "R9"
    assert placed.ref == "R9"  # footprint PCB vinculado renombrado
    assert _item(win, "R9") is not None and _item(win, "R1") is None
    assert _selected_ref(win) == "R9"
    assert panel.component_ref_edit.text() == "R9"
    assert "R9" in [panel.component_combo.itemText(i)
                    for i in range(panel.component_combo.count())]
    assert comp.position == Point2D(10.0, 10.0)  # no se movió
    # Ctrl+Z (esquemático) restaura modelo + canvas + PCB + panel.
    assert win.schematic_editor.undo() is True
    qapp.processEvents()
    assert win.project.schematic.components[0].ref == "R1"
    assert win.project.board.footprints[0].ref == "R1"
    assert _item(win, "R1") is not None
    assert _selected_ref(win) == "R1"
    assert panel.component_ref_edit.text() == "R1"
    assert win.schematic_editor.redo() is True
    qapp.processEvents()
    assert win.project.schematic.components[0].ref == "R9"
    assert win.project.board.footprints[0].ref == "R9"


def test_rotation_and_position_spins_update_canvas_live(window, qapp):
    win = window
    panel = win.properties_panel
    panel.rotation_spin.setValue(90.0)  # valueChanged -> apply_edits
    qapp.processEvents()
    comp = win.project.schematic.components[0]
    assert comp.rotation_deg == pytest.approx(90.0)
    assert _item(win, "R1").rotation() == pytest.approx(90.0)
    assert _selected_ref(win) == "R1"
    panel.position_x_spin.setValue(25.0)
    panel.position_y_spin.setValue(35.0)
    qapp.processEvents()
    assert comp.position == Point2D(25.0, 35.0)
    item = _item(win, "R1")
    assert (item.pos().x(), item.pos().y()) == pytest.approx((25.0, 35.0))
    assert _selected_ref(win) == "R1"
    # Sin cambios reales: re-aplicar no crea pasos undo espurios.
    depth = len(win.schematic_editor._undo_stack)
    panel.apply_edits()
    assert len(win.schematic_editor._undo_stack) == depth
