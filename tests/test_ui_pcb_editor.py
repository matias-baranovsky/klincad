"""MT-12: editor interactivo de PCB 2 capas PySide6 (offscreen)."""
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

from klincad.core.model import (  # noqa: E402
    BoardLayer, PcbBoard, PlacedFootprint, Point2D, Project,
)
from klincad.ui.pcb_editor import PcbEditor, PcbEditorMode  # noqa: E402


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication(sys.argv)


@pytest.fixture()
def project() -> Project:
    return Project(name="DemoPcb", board=PcbBoard(width_mm=100.0, height_mm=80.0))


@pytest.fixture()
def editor(qapp, project):
    ed = PcbEditor(project)
    ed.show()
    qapp.processEvents()
    yield ed
    ed.close()
    qapp.processEvents()


def test_snap_helpers_and_config(editor: PcbEditor):
    assert editor.grid_mm == 1.0 and editor.show_grid and editor.snap_to_grid
    assert editor.active_layer is BoardLayer.F_CU
    editor.set_grid_mm(2.54)
    assert editor.snap_position(Point2D(3.3, 6.4)) == Point2D(2.54, 7.62)
    editor.set_show_grid(False)
    assert not editor.show_grid and not editor.grid_check.isChecked()
    editor.set_snap_to_grid(False)
    assert editor.snap_position(Point2D(3.33, 6.66)) == Point2D(3.33, 6.66)
    with pytest.raises(ValueError):
        editor.set_grid_mm(0.0)
    with pytest.raises(ValueError):
        editor.set_active_layer(BoardLayer.EDGE_CUTS)


def test_place_move_rotate_flip_footprint_syncs_board(editor, project):
    seen = []
    editor.projectChanged.connect(seen.append)
    placed = editor.place_footprint("R_0805", Point2D(10.4, 20.6))
    assert placed.ref.startswith("R") and placed.footprint.name == "R_0805"
    assert placed.position == Point2D(10.0, 21.0)
    assert placed.layer is BoardLayer.F_CU
    assert isinstance(placed, PlacedFootprint)
    assert project.board.footprints == [placed]
    assert editor.pad_absolute_positions(placed.ref)["1"] == Point2D(9.0, 21.0)

    # Snap a pad (<=1mm) gana sobre la grilla: 11.6 -> pad 11 (grilla daria 12).
    assert editor.snap_position(Point2D(11.6, 21.0)) == Point2D(11.0, 21.0)
    editor.set_snap_to_pads(False)
    assert editor.snap_position(Point2D(11.6, 21.0)) == Point2D(12.0, 21.0)
    editor.set_snap_to_pads(True)

    moved = editor.move_footprint(placed.ref, Point2D(15.6, 25.4))
    assert moved.position == Point2D(16.0, 25.0)
    assert project.board.footprints[0].position == Point2D(16.0, 25.0)

    rotated = editor.rotate_footprint(placed.ref, 90.0)
    assert rotated.rotation_deg == 90.0
    assert editor.pad_absolute_positions(placed.ref)["2"] == Point2D(16.0, 26.0)

    flipped = editor.flip_footprint(placed.ref)
    assert flipped.layer is BoardLayer.B_CU
    assert len(seen) >= 4 and all(p is project for p in seen)

    second = editor.place_footprint("R_0805", Point2D(40.0, 10.0))
    assert second.ref != placed.ref
    with pytest.raises(ValueError):
        editor.place_footprint("R_0805", Point2D(0.0, 0.0), ref=placed.ref)
    with pytest.raises(KeyError):
        editor.place_footprint("NOPE", Point2D(0.0, 0.0))


def test_track_via_zone_syncs_board(editor, project):
    editor.set_active_layer(BoardLayer.F_CU)
    editor.track_width_spin.setValue(0.5)
    top = editor.add_track(Point2D(0.0, 0.0), Point2D(10.0, 0.0))
    assert top.layer is BoardLayer.F_CU and top.width_mm == 0.5
    assert top.start == Point2D(0.0, 0.0) and top.end == Point2D(10.0, 0.0)

    bottom = editor.add_track(Point2D(0.0, 5.0), Point2D(10.0, 5.0),
                              width_mm=0.3, layer=BoardLayer.B_CU,
                              net_name=" SIG ")
    assert bottom.layer is BoardLayer.B_CU and bottom.width_mm == 0.3
    assert bottom.net_name == "SIG"
    assert project.board.tracks == [top, bottom]

    with pytest.raises(ValueError):
        editor.add_track(Point2D(1.0, 1.0), Point2D(1.0, 1.0))
    with pytest.raises(ValueError):
        editor.add_track(Point2D(0.0, 9.0), Point2D(5.0, 9.0),
                         layer=BoardLayer.EDGE_CUTS)
    assert len(project.board.tracks) == 2

    via = editor.add_via(Point2D(10.0, 0.0), diameter_mm=0.8, drill_mm=0.4)
    assert project.board.vias == [via]
    edited = editor.edit_via(via, diameter_mm=1.0, drill_mm=0.5, net_name="GND")
    assert edited.diameter_mm == 1.0 and edited.drill_mm == 0.5
    assert edited.net_name == "GND" and project.board.vias == [via]
    with pytest.raises(ValueError):
        editor.edit_via(via, drill_mm=1.0)
    assert via.drill_mm == 0.5  # sin mutacion parcial
    with pytest.raises(ValueError):
        editor.add_via(Point2D(1.0, 1.0), diameter_mm=0.5, drill_mm=0.5)
    assert len(project.board.vias) == 1

    zone = editor.add_copper_zone(
        [Point2D(0.0, 20.0), Point2D(20.0, 20.0), Point2D(20.0, 40.0),
         Point2D(0.0, 40.0)],
        net_name="GND", layer=BoardLayer.B_CU)
    assert zone.net_name == "GND" and zone.layer is BoardLayer.B_CU
    assert project.board.copper_zones == [zone]
    plane = editor.add_ground_plane(
        [Point2D(30.0, 20.0), Point2D(50.0, 20.0), Point2D(50.0, 40.0),
         Point2D(30.0, 40.0)],
        net_name="GND", layer=BoardLayer.B_CU)
    assert project.board.copper_zones == [zone, plane]
    with pytest.raises(ValueError):
        editor.add_copper_zone([Point2D(0.0, 0.0), Point2D(1.0, 1.0)],
                               net_name="GND")
    assert len(project.board.copper_zones) == 2

    editor.set_layer_visible(BoardLayer.B_CU, False)
    assert not editor.is_layer_visible(BoardLayer.B_CU)
    assert not editor.b_cu_check.isChecked()
    editor.set_layer_visible(BoardLayer.B_CU, True)
    assert editor.is_layer_visible(BoardLayer.B_CU)


def test_delete_and_mode_helpers(editor: PcbEditor, project: Project):
    placed = editor.place_footprint("TP_Pad", Point2D(5.0, 5.0))
    assert editor.focus_footprint(placed.ref) is placed
    assert editor.selected_placed_footprint() is placed
    ev = QKeyEvent(QKeyEvent.KeyPress, Qt.Key_R, Qt.NoModifier)
    editor.keyPressEvent(ev)
    assert placed.rotation_deg == 5.0  # R simple: paso fino por defecto (5°)
    ev = QKeyEvent(QKeyEvent.KeyPress, Qt.Key_R, Qt.ShiftModifier)
    editor.keyPressEvent(ev)
    assert placed.rotation_deg == 95.0  # Shift+R: giro grueso de 90°
    assert editor.delete_selection() is True
    assert project.board.footprints == []
    assert editor.remove_footprint("ZZ9") is False
    editor.set_mode(PcbEditorMode.PLACE_TRACK)
    assert editor.mode is PcbEditorMode.PLACE_TRACK
    editor.set_mode(PcbEditorMode.SELECT)
    assert editor.mode is PcbEditorMode.SELECT


def test_ensure_board_creates_default(qapp):
    proj = Project(name="NoBoard")
    assert proj.board is None
    ed = PcbEditor(proj)
    ed.show()
    qapp.processEvents()
    try:
        board = ed.ensure_board()
        assert proj.board is board
        assert board.width_mm == 100.0 and board.height_mm == 80.0
        assert ed.ensure_board() is board
        placed = ed.place_footprint("TP_Pad", Point2D(2.0, 2.0))
        assert board.footprints == [placed]
    finally:
        ed.close()
        qapp.processEvents()


def test_refresh_after_external_model_change(qapp):
    proj = Project(name="ExtPcb", board=PcbBoard(width_mm=50.0, height_mm=50.0))
    ed = PcbEditor(proj)
    ed.show()
    qapp.processEvents()
    try:
        placed = ed.place_footprint("TP_Pad", Point2D(5.0, 5.0))
        proj.board.tracks.append(ed.add_track(
            Point2D(0.0, 30.0), Point2D(10.0, 30.0), width_mm=0.25))
        ed.refresh()
        assert ed.focus_footprint(placed.ref) is not None
        assert ed.selected_track() is None
        ed.set_project(Project(name="NewPcb"))
        assert ed.project.name == "NewPcb"
        assert ed.board is None
        assert ed.selected_placed_footprint() is None
    finally:
        ed.close()
        qapp.processEvents()


def test_main_window_pcb_integration_and_drc(qapp):
    from klincad.ui.main_window import MainWindow

    proj = Project(name="WinPcb", board=PcbBoard(width_mm=100.0, height_mm=80.0))
    win = MainWindow(proj)
    win.show()
    qapp.processEvents()
    try:
        assert win.pcb_editor.project is win.project
        assert win.central_tab.tabText(0) == "Esquemático"
        assert win.central_tab.tabText(1) == "PCB"

        ref = "U1"
        placed = win.pcb_editor.place_footprint("R_0805", Point2D(10.0, 10.0), ref=ref)
        qapp.processEvents()
        assert win.is_dirty
        assert proj.board.footprints == [placed]

        # Pista fina (0.1mm < min 0.2) -> TRACK_WIDTH_TOO_SMALL en DrcPanel.
        win.pcb_editor.add_track(Point2D(20.0, 20.0), Point2D(30.0, 20.0),
                                 width_mm=0.1, layer=BoardLayer.F_CU)
        report = win.refresh_pcb_drc()
        qapp.processEvents()
        codes = {f.code for f in report.findings}
        assert "TRACK_WIDTH_TOO_SMALL" in codes
        assert win.drc_panel.report is report
        assert win.drc_panel.table.rowCount() == len(report.findings)

        # Refresco directo del editor tambien actualiza el panel.
        report2 = win.pcb_editor.refresh_drc()
        qapp.processEvents()
        assert win.drc_panel.report is report2
        assert any(f.code == "TRACK_WIDTH_TOO_SMALL" for f in report2.findings)

        # Hallazgo sin ref (track) -> resaltado de ubicacion en canvas PCB.
        win.drc_panel.table.selectRow(0)
        qapp.processEvents()
        assert win.pcb_editor._highlight_point is not None

        # Seleccion en canvas PCB -> inspector.
        win.pcb_editor.focus_footprint(ref)
        qapp.processEvents()
        sel = win.properties_panel.selected_component()
        assert sel is None or sel.ref == ref  # sin componente esquematico: no rompe

        # Cambio de proyecto reemplaza el canvas PCB.
        win.new_project("FreshPcb")
        assert win.pcb_editor.project is win.project
        assert win.pcb_editor.board is None
    finally:
        win.close()
        qapp.processEvents()


def test_ui_reexports_include_pcb_editor():
    import klincad.ui as ui

    for name in ("PcbEditor", "PcbScene", "PcbEditorMode"):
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


# --- Borrado múltiple atómico (Supr) + viewport sin cartel + Esc fija -----

def _select_all_pcb(ed: PcbEditor) -> None:
    from klincad.ui.pcb_editor import _PlacedFootprintItem
    for item in ed.scene.items():
        if isinstance(item, _PlacedFootprintItem):
            item.setSelected(True)
        elif item.data(Qt.UserRole) in ("track", "via", "zone"):
            item.setSelected(True)


def test_pcb_delete_selection_removes_all_atomically(editor: PcbEditor, project: Project):
    from klincad.core.model import Track
    editor.place_footprint("TP_Pad", Point2D(5.0, 5.0))
    editor.place_footprint("TP_Pad", Point2D(25.0, 5.0))
    keep = editor.place_footprint("TP_Pad", Point2D(60.0, 5.0))
    project.board.tracks.append(Track(start=Point2D(0.0, 0.0), end=Point2D(10.0, 0.0),
                                      width_mm=0.25, layer=BoardLayer.F_CU))
    project.board.tracks.append(Track(start=Point2D(0.0, 5.0), end=Point2D(10.0, 5.0),
                                      width_mm=0.25, layer=BoardLayer.F_CU))
    editor.refresh()
    _select_all_pcb(editor)
    # Deselecciona el footprint a conservar y re-selecciona el resto.
    from klincad.ui.pcb_editor import _PlacedFootprintItem
    for item in editor.scene.items():
        if isinstance(item, _PlacedFootprintItem) and item.placed.ref == keep.ref:
            item.setSelected(False)
    editor.scene.clearSelection()
    _select_all_pcb(editor)
    for item in editor.scene.items():
        if isinstance(item, _PlacedFootprintItem) and item.placed.ref == keep.ref:
            item.setSelected(False)
    assert len(editor.selected_placed_footprints()) == 2
    assert len(editor.selected_tracks()) == 2
    assert editor.delete_selection() is True
    assert [f.ref for f in project.board.footprints] == [keep.ref]
    assert project.board.tracks == []
    assert editor.undo() is True
    assert len(project.board.footprints) == 3
    assert len(project.board.tracks) == 2


def test_pcb_viewport_has_no_long_shortcuts_tooltip(editor: PcbEditor):
    assert editor.view.toolTip() == ""


def test_pcb_escape_track_fixes_and_selects(editor: PcbEditor, project: Project):
    editor.set_mode(PcbEditorMode.PLACE_TRACK)
    editor._pending_track_start = Point2D(0.0, 0.0)
    editor._track_path = [Point2D(0.0, 0.0), Point2D(10.0, 0.0)]
    ev = QKeyEvent(QKeyEvent.KeyPress, Qt.Key_Escape, Qt.NoModifier)
    editor.keyPressEvent(ev)
    assert editor.mode is PcbEditorMode.SELECT
    assert len(project.board.tracks) >= 1
    assert (Point2D(0.0, 0.0), Point2D(10.0, 0.0)) in [
        (t.start, t.end) for t in project.board.tracks]


def test_pcb_clipboard_copy_paste_multiple(editor: PcbEditor, project: Project):
    from klincad.core.model import Track, Via
    from klincad.ui.pcb_editor import _PlacedFootprintItem
    a = editor.place_footprint("TP_Pad", Point2D(5.0, 5.0))
    b = editor.place_footprint("TP_Pad", Point2D(25.0, 5.0))
    keep = editor.place_footprint("TP_Pad", Point2D(60.0, 5.0))
    project.board.tracks.append(Track(start=Point2D(0.0, 20.0), end=Point2D(10.0, 20.0),
                                      width_mm=0.25, layer=BoardLayer.F_CU))
    project.board.vias.append(Via(position=Point2D(15.0, 20.0), diameter_mm=0.8, drill_mm=0.4))
    editor.refresh()
    editor.scene.clearSelection()
    for item in editor.scene.items():
        if isinstance(item, _PlacedFootprintItem) and item.placed.ref == keep.ref:
            continue
        if isinstance(item, _PlacedFootprintItem) or item.data(Qt.UserRole) in ("track", "via"):
            item.setSelected(True)
    assert len(editor.selected_placed_footprints()) == 2
    assert editor.copy_selection() is True
    assert editor.paste_selection() is True
    assert len(project.board.footprints) == 5
    assert len({f.ref for f in project.board.footprints}) == 5
    assert len(project.board.tracks) == 2 and len(project.board.vias) == 2
    assert editor.undo() is True  # un solo undo revierte todo el pegado
    assert len(project.board.footprints) == 3
    assert len(project.board.tracks) == 1 and len(project.board.vias) == 1
    assert {a.ref, b.ref, keep.ref} == {f.ref for f in project.board.footprints}



