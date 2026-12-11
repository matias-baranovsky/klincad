"""MT-11: editor interactivo de esquemático PySide6 (offscreen)."""
from __future__ import annotations

import os
import subprocess
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtGui import QKeyEvent  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from klincad.core.model import Component, Pin, Point2D, Project, Schematic  # noqa: E402
from klincad.core.netlist import compute_pin_absolute_position, extract_netlist  # noqa: E402
from klincad.ui.schematic_editor import (  # noqa: E402
    EditorMode, SchematicEditor, snap_point_to_grid, snap_value_to_grid,
)


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication(sys.argv)


@pytest.fixture()
def project() -> Project:
    return Project(name="DemoSch")


@pytest.fixture()
def editor(qapp, project):
    ed = SchematicEditor(project)
    ed.show()
    qapp.processEvents()
    yield ed
    ed.close()
    qapp.processEvents()


def _two_pin_project() -> Project:
    p1 = Component(ref="R1", symbol_name="R", footprint_name="R_0805",
                   position=Point2D(10.0, 10.0),
                   pins=[Pin(number="1", name="A", position=Point2D(0.0, 0.0)),
                         Pin(number="2", name="B", position=Point2D(10.0, 0.0))])
    p2 = Component(ref="R2", symbol_name="R", footprint_name="R_0805",
                   position=Point2D(25.0, 10.0),
                   pins=[Pin(number="1", name="A", position=Point2D(0.0, 0.0)),
                         Pin(number="2", name="B", position=Point2D(10.0, 0.0))])
    return Project(name="NetDemo", schematic=Schematic(components=[p1, p2]))


def test_snap_helpers_deterministic():
    assert snap_value_to_grid(2.4, 1.0) == 2.0
    assert snap_value_to_grid(2.5, 1.0) == 3.0  # half-up, no banker's
    assert snap_value_to_grid(-2.5, 1.0) == -2.0
    assert snap_value_to_grid(3.3, 2.54) == pytest.approx(2.54)
    assert snap_point_to_grid(Point2D(10.4, 20.6), 1.0) == Point2D(10.0, 21.0)
    with pytest.raises(ValueError):
        snap_value_to_grid(1.0, 0.0)


def test_grid_configurable(editor):
    assert editor.grid_mm == 1.0 and editor.show_grid
    editor.set_grid_mm(2.54)
    assert editor.snap_position(Point2D(3.3, 6.4)) == Point2D(2.54, 7.62)
    editor.set_show_grid(False)
    assert not editor.show_grid and not editor.grid_check.isChecked()
    editor.set_snap_to_grid(False)
    assert editor.snap_position(Point2D(3.33, 6.66)) == Point2D(3.33, 6.66)
    with pytest.raises(ValueError):
        editor.set_grid_mm(0.0)


def test_snap_to_pin_wins_over_grid(editor):
    r1 = editor.place_component("R", Point2D(10.0, 10.0))
    # Pin 2 de R1 en (20,10); un punto a 0,4mm debe caer exacto en el pin.
    snapped = editor.snap_position(Point2D(20.4, 10.0))
    assert snapped == compute_pin_absolute_position(r1, r1.pins[1])
    editor.set_snap_to_pins(False)
    assert editor.snap_position(Point2D(20.4, 10.0)) == Point2D(20.0, 10.0)


def test_place_move_rotate_syncs_model(editor, project):
    seen = []
    editor.projectChanged.connect(seen.append)
    comp = editor.place_component("R", Point2D(10.4, 20.6))
    assert comp.ref == "R1" and comp.symbol_name == "R"
    assert comp.footprint_name == "R_0805" and len(comp.pins) == 2
    assert comp.position == Point2D(10.0, 21.0)  # snap a grilla 1mm
    assert project.schematic.components == [comp]
    assert comp is not __import__("klincad.core.library", fromlist=["get_symbol"]).get_symbol("R").pins[0]
    assert editor.pin_absolute_positions("R1")["2"] == Point2D(20.0, 21.0)

    moved = editor.move_component("R1", Point2D(15.6, 25.4))
    assert moved.position == Point2D(16.0, 25.0)
    assert project.schematic.components[0].position == Point2D(16.0, 25.0)

    rotated = editor.rotate_component("R1", 90.0)
    assert rotated.rotation_deg == 90.0
    abs2 = compute_pin_absolute_position(rotated, rotated.pins[1])
    assert abs2 == Point2D(16.0, 35.0)
    assert editor.pin_absolute_positions("R1")["2"] == abs2
    assert len(seen) == 3 and all(p is project for p in seen)

    second = editor.place_component("R", Point2D(40.0, 10.0))
    assert second.ref == "R2"  # refs correlativos deterministas
    with pytest.raises(ValueError):
        editor.place_component("R", Point2D(0.0, 0.0), ref="R1")
    with pytest.raises(KeyError):
        editor.place_component("NOPE", Point2D(0.0, 0.0))


def test_delete_and_mode_helpers(editor: SchematicEditor, project: Project):
    comp = editor.place_component("LED", Point2D(5.0, 5.0))
    assert editor.focus_component(comp.ref) is comp
    assert editor.selected_component() is comp
    ev = QKeyEvent(QKeyEvent.KeyPress, Qt.Key_R, Qt.NoModifier)
    editor.keyPressEvent(ev)
    assert comp.rotation_deg == 5.0  # R simple: paso fino por defecto (5°)
    ev = QKeyEvent(QKeyEvent.KeyPress, Qt.Key_R, Qt.ShiftModifier)
    editor.keyPressEvent(ev)
    assert comp.rotation_deg == 95.0  # Shift+R: giro grueso de 90°
    assert editor.delete_selection() is True
    assert project.schematic.components == []
    assert editor.remove_component("ZZ9") is False
    editor.set_mode(EditorMode.PLACE_WIRE)
    assert editor.mode is EditorMode.PLACE_WIRE
    editor.set_mode(EditorMode.SELECT)
    assert editor.mode is EditorMode.SELECT


def test_wire_and_net_label_reflected_in_netlist(qapp):
    proj = _two_pin_project()
    ed = SchematicEditor(proj)
    ed.show()
    qapp.processEvents()
    try:
        # R1.2 en (20,10) -> cable hasta R2.1 en (25,10), etiqueta en R2.2 (35,10)
        wire = ed.add_wire(Point2D(20.0, 10.0), Point2D(25.0, 10.0))
        label = ed.add_net_label("SIG1", Point2D(35.0, 10.0))
        assert wire.start == Point2D(20.0, 10.0)
        assert label.name == "SIG1" and label.position == Point2D(35.0, 10.0)
        assert proj.schematic.wires == [wire]
        assert proj.schematic.net_labels == [label]

        nl = extract_netlist(proj.schematic)
        sig = nl.get_net_for_pin("R2", "2")
        assert sig is not None and sig.name == "SIG1"
        assert {p.component_ref for p in sig.pins} == {"R2"}
        linked = nl.get_net_for_pin("R1", "2")
        assert linked is not None
        assert {f"{p.component_ref}.{p.pin_id}" for p in linked.pins} == {
            "R1.2", "R2.1"}

        with pytest.raises(ValueError):
            ed.add_wire(Point2D(1.0, 1.0), Point2D(1.0, 1.0))
        with pytest.raises(ValueError):
            ed.add_net_label("  ", Point2D(0.0, 0.0))
        assert len(proj.schematic.wires) == 1
        assert len(proj.schematic.net_labels) == 1
    finally:
        ed.close()
        qapp.processEvents()


def test_refresh_after_external_model_change(qapp):
    proj = Project(name="Ext")
    ed = SchematicEditor(proj)
    ed.show()
    qapp.processEvents()
    try:
        proj.schematic.components.append(
            Component(ref="U1", symbol_name="MCU", position=Point2D(0.0, 0.0),
                      pins=[Pin(number="1", name="VDD")]))
        ed.refresh()
        assert ed.focus_component("U1") is not None
        assert ed.pin_absolute_positions("U1") == {"1": Point2D(0.0, 0.0)}
        ed.set_project(Project(name="New"))
        assert ed.project.name == "New"
        assert ed.selected_component() is None
    finally:
        ed.close()
        qapp.processEvents()


def test_main_window_integration(qapp):
    from klincad.ui.main_window import MainWindow

    win = MainWindow(_two_pin_project())
    win.show()
    qapp.processEvents()
    try:
        assert win.schematic_editor.project is win.project
        assert win.central_tab.tabText(0) == "Esquemático"
        assert win.placeholder_view is win.schematic_editor

        # Cable vía editor -> dirty + título sincronizados
        win.schematic_editor.add_wire(Point2D(20.0, 10.0), Point2D(25.0, 10.0))
        qapp.processEvents()
        assert win.is_dirty and "•" in win.windowTitle()
        nl = extract_netlist(win.project.schematic)
        assert nl.get_net_for_pin("R2", "1") is not None

        # Selección en canvas -> inspector
        win.schematic_editor.focus_component("R2")
        qapp.processEvents()
        sel = win.properties_panel.selected_component()
        assert sel is not None and sel.ref == "R2"

        # Selección en inspector -> canvas
        win.properties_panel.select_component("R1")
        qapp.processEvents()
        assert win.schematic_editor.selected_component() is not None
        assert win.schematic_editor.selected_component().ref == "R1"

        # Hallazgo DRC -> foco + resaltado en canvas
        win.run_drc_now()
        qapp.processEvents()
        win.drc_panel.table.selectRow(0)
        qapp.processEvents()
        assert win.schematic_editor.selected_component() is not None

        # Cambio de proyecto reemplaza el canvas
        win.new_project("Fresh")
        assert win.project.name == "Fresh"
        assert win.schematic_editor.project is win.project
        assert win.schematic_editor.selected_component() is None
    finally:
        win.close()
        qapp.processEvents()


def test_ui_reexports_include_editor():
    import klincad.ui as ui

    for name in ("SchematicEditor", "SchematicScene", "EditorMode"):
        assert hasattr(ui, name)


def test_core_layers_do_not_import_pyside6():
    for layer in ("core", "io", "drc", "export", "ai"):
        code = (
            f"import sys, klincad.{layer};"
            "bad=[m for m in sys.modules if m=='PySide6' or m.startswith('PySide6.') "
            "or m=='klincad.ui' or m.startswith('klincad.ui.')];"
            "assert not bad, bad"
        )
        proc = subprocess.run(
            [sys.executable, "-c", code], capture_output=True, text=True,
            timeout=60)
        assert proc.returncode == 0, f"{layer}: {proc.stderr}"
