"""Estabilidad UI: sync selección, zoom acotado, atajos con foco, cable/pista/vía.

Offscreen; sin red. Cubre la limpieza de previews/foco y la sincronización
canvas<->Properties sin ecos ni RuntimeError al cambiar de pestaña.
"""
from __future__ import annotations

import os
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QPointF, Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtGui import QKeyEvent  # noqa: E402
from PySide6.QtWidgets import QApplication, QLineEdit  # noqa: E402

from klincad.core.library import search_symbols  # noqa: E402
from klincad.core.model import (  # noqa: E402
    Component, ControlRole, ElectricalType, Pin, Point2D, Project, Schematic,
)
from klincad.ui.schematic_editor import (  # noqa: E402
    MAX_ZOOM, MIN_ZOOM, EditorMode, SchematicEditor, _focus_is_text_editor,
)


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication(sys.argv)


@pytest.fixture()
def window(qapp):
    from klincad.ui.main_window import MainWindow

    comp = Component(ref="U1", symbol_name="MCU", value="STM32",
                     footprint_name="LQFP-32", position=Point2D(10.0, 10.0),
                     pins=[Pin(number="1", name="VDD")])
    win = MainWindow(Project(name="Stable", schematic=Schematic(components=[comp])))
    win.show()
    qapp.processEvents()
    yield win
    win.close()
    qapp.processEvents()


def _key(widget, key, mods=Qt.NoModifier):
    ev = QKeyEvent(QKeyEvent.KeyPress, key, mods)
    widget.keyPressEvent(ev)
    return ev


# --- Selección canvas <-> panel (sin eco) ------------------------------------

def test_deselect_canvas_clears_panel(window, qapp):
    win = window
    win.schematic_editor.focus_component("U1")
    qapp.processEvents()
    assert win.properties_panel.selected_component() is not None
    win.schematic_editor.clear_selection()
    qapp.processEvents()
    assert win.properties_panel.selected_component() is None
    assert win.properties_panel.component_combo.currentIndex() == -1
    assert win.properties_panel.component_ref_edit.text() == ""


def test_select_nonexistent_ref_clears_panel(window, qapp):
    win = window
    win.schematic_editor.focus_component("U1")
    qapp.processEvents()
    panel = win.properties_panel
    assert panel.select_component("ZZ9") is None
    qapp.processEvents()
    assert panel.selected_component() is None
    assert panel.component_ref_edit.text() == ""


def test_delete_selected_clears_panel_and_canvas(window, qapp):
    win = window
    panel = win.properties_panel
    win.schematic_editor.focus_component("U1")
    qapp.processEvents()
    assert win.schematic_editor.delete_selection() is True
    qapp.processEvents()
    assert win.schematic_editor.selected_component() is None
    assert panel.selected_component() is None
    assert panel.component_combo.currentIndex() == -1
    assert "U1" not in [panel.component_combo.itemText(i)
                        for i in range(panel.component_combo.count())]


def test_tab_switch_stability_and_focus(window, qapp):
    win = window
    win.schematic_editor.focus_component("U1")
    qapp.processEvents()
    for idx in (1, 0, 1, 0):
        win.central_tab.setCurrentIndex(idx)
        qapp.processEvents()
    win.pcb_editor.clear_selection()
    qapp.processEvents()
    # Sin RuntimeError por ítems borrados; selección esquemática intacta.
    assert win.schematic_editor.selected_component() is not None
    assert win.schematic_editor.selected_component().ref == "U1"


# --- Zoom acotado ------------------------------------------------------------

def test_zoom_bounded_both_editors(window, qapp):
    for ed in (window.schematic_editor, window.pcb_editor):
        ed.reset_zoom()
        qapp.processEvents()
        for _ in range(60):
            ed.zoom_in(2.0)
        assert ed.zoom_factor() <= MAX_ZOOM + 1e-9
        for _ in range(120):
            ed.zoom_out(2.0)
        assert MIN_ZOOM - 1e-9 <= ed.zoom_factor() <= MAX_ZOOM + 1e-9
        ed.reset_zoom()
        qapp.processEvents()
        assert ed.zoom_factor() > 0


# --- Atajos con foco en editor de texto -------------------------------------

def test_shortcut_guard_with_text_focus(window, qapp):
    win = window
    ed = win.schematic_editor
    comp = ed.place_component("R", Point2D(30.0, 10.0))
    ed.focus_component(comp.ref)
    qapp.processEvents()
    mode_before = ed.mode
    z_before = ed.zoom_factor()
    edit = win.properties_panel.component_value_edit
    edit.setFocus()
    qapp.processEvents()
    assert _focus_is_text_editor(ed) is True
    _key(ed, Qt.Key_W)
    _key(ed, Qt.Key_R)
    _key(ed, Qt.Key_Delete)
    _key(ed, Qt.Key_Plus)
    qapp.processEvents()
    assert ed.mode is mode_before
    assert comp.rotation_deg == 0.0
    assert ed.get_component(comp.ref) is not None
    assert abs(ed.zoom_factor() - z_before) < 1e-9
    # Sin foco en texto, W vuelve a cambiar de modo.
    ed.view.setFocus()
    qapp.processEvents()
    _key(ed, Qt.Key_W)
    assert ed.mode is EditorMode.PLACE_WIRE


def test_global_zoom_shortcuts_respect_text_focus(window, qapp):
    win = window
    win.central_tab.setCurrentIndex(0)
    qapp.processEvents()
    ed = win.schematic_editor
    ed.reset_zoom()
    qapp.processEvents()
    z0 = ed.zoom_factor()
    win.properties_panel.component_value_edit.setFocus()
    qapp.processEvents()
    # QShortcut global Ctrl++ no debe actuar con foco en un QLineEdit.
    win._zoom_in_sc.activated.emit()
    qapp.processEvents()
    assert abs(ed.zoom_factor() - z0) < 1e-9
    ed.view.setFocus()
    qapp.processEvents()
    win._zoom_in_sc.activated.emit()
    qapp.processEvents()
    assert ed.zoom_factor() > z0 * 1.05


# --- Cable multipunto / pista multipunto / vía -------------------------------

def test_multipoint_wire_preview_and_flush(window, qapp):
    ed = window.schematic_editor
    proj = window.project
    n0 = len(proj.schematic.wires)
    ed.set_mode(EditorMode.PLACE_WIRE)
    ed._pending_wire_start = Point2D(0.0, 0.0)
    ed._wire_path = [Point2D(0.0, 0.0), Point2D(10.0, 0.0)]
    ed._update_wire_preview(Point2D(10.0, 10.0))
    qapp.processEvents()
    assert ed._wire_preview is not None
    path = ed._wire_preview.path()
    assert path.elementCount() >= 3
    ed._flush_wire_path(Point2D(20.0, 10.0))
    qapp.processEvents()
    assert ed._wire_preview is None
    assert ed._pending_wire_start is None
    assert len(proj.schematic.wires) > n0
    segs = [(w.start, w.end) for w in proj.schematic.wires[n0:]]
    assert (Point2D(0.0, 0.0), Point2D(10.0, 0.0)) in segs


def test_multipoint_track_preview_and_flush(window, qapp):
    from klincad.core.model import BoardLayer
    from klincad.ui.pcb_editor import PcbEditorMode

    ed = window.pcb_editor
    ed.ensure_board()
    ed.set_active_layer(BoardLayer.F_CU)
    n0 = len(ed.board.tracks)
    ed.set_mode(PcbEditorMode.PLACE_TRACK)
    ed._pending_track_start = Point2D(0.0, 0.0)
    ed._track_path = [Point2D(0.0, 0.0), Point2D(10.0, 0.0)]
    ed._update_track_preview(Point2D(10.0, 10.0))
    qapp.processEvents()
    assert ed._track_preview is not None
    path = ed._track_preview.path()
    assert path.elementCount() >= 3
    ed._flush_track_path(Point2D(20.0, 10.0))
    qapp.processEvents()
    assert ed._track_preview is None
    assert len(ed.board.tracks) > n0
    segs = [(t.start, t.end) for t in ed.board.tracks[n0:]]
    assert (Point2D(0.0, 0.0), Point2D(10.0, 0.0)) in segs


def test_via_placement_from_ui(window, qapp):
    from klincad.ui.pcb_editor import PcbEditorMode

    ed = window.pcb_editor
    ed.ensure_board()
    n0 = len(ed.board.vias)
    ed.set_mode(PcbEditorMode.PLACE_VIA)
    via = ed.add_via_from_ui(Point2D(5.0, 5.0))
    qapp.processEvents()
    assert via in ed.board.vias
    assert len(ed.board.vias) == n0 + 1
    assert via.diameter_mm == ed.via_diameter_spin.value()


# --- Biblioteca: búsqueda por categoría/rol/pin ------------------------------

def test_library_search_filters():
    assert "J_CAN" in search_symbols("can")
    assert "LDO" in search_symbols("", category="Potencia")
    assert "J_ENC" in search_symbols("", role=ControlRole.ENC)
    assert "J_ENC" in search_symbols("", role="ENC")
    # Texto por nombre de pin y por descripción.
    assert search_symbols("VDD")
    assert not search_symbols("zzz-inexistente-zzz")


# --- IA heurística: desacoplo / bus / señal crítica --------------------------

def test_heuristic_missing_decoupling_and_critical():
    from klincad.ai.assistant import AiAssistant

    mcu = Component(ref="U1", symbol_name="MCU", position=Point2D(0.0, 0.0), pins=[
        Pin(number="1", name="VDD", role=ControlRole.PWR,
            electrical_type=ElectricalType.POWER, position=Point2D(0.0, 0.0))])
    sens = Component(ref="U2", symbol_name="SENS_ADC", position=Point2D(20.0, 0.0), pins=[
        Pin(number="1", name="OUT", role=ControlRole.ADC, position=Point2D(0.0, 0.0))])
    proj = Project(name="AiStab",
                   schematic=Schematic(components=[mcu, sens]))
    resp = AiAssistant().analyze(proj)
    codes = {s.code for s in resp.suggestions}
    assert "MISSING_DECOUPLING" in codes
    assert "CRITICAL_SIGNAL_SINGLE" in codes
    assert "FLOATING_PIN" in codes
    assert resp.ok


def test_heuristic_bus_incomplete():
    from klincad.ai.assistant import AiAssistant

    mcu = Component(ref="U1", symbol_name="MCU", pins=[
        Pin(number="2", name="SCL", role=ControlRole.BUS)])
    proj = Project(name="AiBus", schematic=Schematic(components=[mcu]))
    resp = AiAssistant().analyze(proj)
    codes = {s.code for s in resp.suggestions}
    assert "BUS_INCOMPLETE" in codes


def test_ai_test_connection_heuristic_no_network():
    from klincad.ai.assistant import AiAssistant, AiConfig

    resp = AiAssistant(AiConfig(mode="heuristic")).test_connection()
    assert resp.ok
    assert "heuristico" in resp.summary.lower()


def test_ai_test_connection_remote_error_redacts_key():
    from klincad.ai.assistant import AiAssistant, AiConfig

    def leaky(*a, **k):
        raise TimeoutError("fallo sk-leak-secret")

    cfg = AiConfig(mode="byok", endpoint="https://api.example.test/v1",
                   api_key="sk-leak-secret")
    resp = AiAssistant(cfg, urlopen=leaky).test_connection()
    assert not resp.ok
    assert resp.error is not None
    assert "sk-leak-secret" not in resp.error
    assert "sk-leak-secret" not in resp.summary


def test_main_window_ai_test_button_exists(window):
    assert hasattr(window.ai_panel, "test_button")
    assert hasattr(window, "test_ai_connection")
    assert callable(window.test_ai_connection)


# --- Regresión segfault 139: toolbar PCB sin removeWidget antes de setWidget --

def test_pcb_editor_toolbar_no_remove_widget_before_setwidget(qapp):
    """removeWidget+hide antes de QScrollArea.setWidget segfaulta (exit 139).

    Repro aislado (fuera de la app): un QPushButton añadido a un QHBoxLayout,
    quitado con removeWidget+hide() y luego instalado vía setLayout en un
    QWidget pasado a QScrollArea.setWidget -> Segmentation fault en setWidget
    bajo offscreen. En PcbEditor los botones duplicados nunca se añaden a la
    barra, así que ese removeWidget era un no-op latente: si se reactivara,
    el crash sería el del repro. Se fija el invariante en la fuente (sin
    ".removeWidget(" en ninguno de los dos editores) y se ejercita la
    construcción/show y el borrado reales de PcbEditor.
    """
    from pathlib import Path

    import klincad.ui.pcb_editor as pcb_mod
    import klincad.ui.schematic_editor as schem_mod

    for mod in (pcb_mod, schem_mod):
        src = Path(mod.__file__).read_text(encoding="utf-8")
        assert ".removeWidget(" not in src, mod.__file__

    from klincad.ui.pcb_editor import PcbEditor

    for _ in range(3):
        ed = PcbEditor(Project(name="CtorNoRemove"))
        ed.show()
        qapp.processEvents()
        assert ed.toolbar_scroll.widget() is not None
        for dup in (ed.select_mode_btn, ed.rotate_btn, ed.delete_btn):
            assert dup.isHidden()
            assert not dup.isVisible()
            assert dup.parent() is None
        # Flujo de borrado real sobre el botón duplicado: sin selección, no-op.
        ed.delete_btn.click()
        qapp.processEvents()
        assert ed.selected_placed_footprint() is None
        ed.close()
        qapp.processEvents()
        del ed


# --- Regresión drag con mouse real: primer clic sin selección previa ----------
#
# Los eventos reales llegan al viewport de la QGraphicsView; el eventFilter
# del editor corre *antes* de que la vista seleccione el ítem, así que el
# press debe resolver el ítem bajo el cursor en la escena (no solo el ya
# seleccionado). Sin eso, el primer arrastre no movía nada (repro verificado).


def _to_view(view, x, y):
    p = view.mapFromScene(QPointF(float(x), float(y)))
    return type(p)(int(round(p.x())), int(round(p.y())))


def _drag_viewport(qapp, ed, x0, y0, x1, y1):
    view = ed.view
    QTest.mousePress(view.viewport(), Qt.LeftButton, Qt.NoModifier,
                     _to_view(view, x0, y0))
    qapp.processEvents()
    QTest.mouseMove(view.viewport(), _to_view(view, x1, y1))
    qapp.processEvents()
    QTest.mouseRelease(view.viewport(), Qt.LeftButton, Qt.NoModifier,
                       _to_view(view, x1, y1))
    qapp.processEvents()


def test_schematic_drag_first_click_without_prior_selection(window, qapp):
    ed = window.schematic_editor
    comp = ed.place_component("R", Point2D(30.0, 30.0))
    ed.clear_selection()
    qapp.processEvents()
    assert ed.selected_component() is None
    _drag_viewport(qapp, ed, 31.0, 31.0, 40.0, 35.0)
    assert comp.position == Point2D(39.0, 34.0)
    assert ed.selected_component() is not None
    assert ed.selected_component().ref == comp.ref


def test_pcb_drag_first_click_without_prior_selection(window, qapp):
    ed = window.pcb_editor
    ed.ensure_board()
    placed = ed.place_footprint("TP_Pad", Point2D(10.0, 10.0))
    ed.clear_selection()
    qapp.processEvents()
    assert ed.selected_placed_footprint() is None
    _drag_viewport(qapp, ed, 11.0, 11.0, 15.0, 18.0)
    assert placed.position == Point2D(14.0, 17.0)
    assert ed.selected_placed_footprint() is not None
    assert ed.selected_placed_footprint().ref == placed.ref


# --- IA: AiPanel (un botón principal, prompt libre, Ctrl+Enter) ----------------

def test_ai_panel_mode_switch_single_primary_button(window, qapp):
    panel = window.ai_panel
    panel.mode_combo.setCurrentText("heuristic")
    qapp.processEvents()
    assert panel.heuristic_button.isVisible()
    assert not panel.run_button.isVisible()
    assert not panel.test_button.isVisible()
    assert not panel.endpoint_edit.isEnabled()
    panel.mode_combo.setCurrentText("local_openai")
    qapp.processEvents()
    assert panel.run_button.isVisible()
    assert panel.test_button.isVisible()
    assert not panel.heuristic_button.isVisible()
    assert panel.endpoint_edit.isEnabled()
    assert panel.model_edit.isEnabled()
    assert not panel.api_key_edit.isEnabled()
    panel.mode_combo.setCurrentText("byok")
    qapp.processEvents()
    assert panel.run_button.isVisible()
    assert panel.test_button.isVisible()
    assert not panel.heuristic_button.isVisible()
    assert panel.api_key_edit.isEnabled()


def test_ai_panel_user_prompt_and_ctrl_enter(qapp):
    from klincad.ui.ai_panel import AiPanel

    panel = AiPanel()
    panel.show()
    qapp.processEvents()
    try:
        assert panel.user_prompt() is None
        panel.set_user_prompt("  revisar alimentacion 5V  ")
        assert panel.user_prompt() == "revisar alimentacion 5V"
        clicks = {"heuristic": 0, "run": 0}
        panel.heuristic_button.clicked.connect(
            lambda _c=False: clicks.__setitem__("heuristic", clicks["heuristic"] + 1))
        panel.run_button.clicked.connect(
            lambda _c=False: clicks.__setitem__("run", clicks["run"] + 1))
        # Ctrl+Enter en modo heurístico dispara el botón heurístico.
        ev = QKeyEvent(QKeyEvent.KeyPress, Qt.Key_Return, Qt.ControlModifier)
        panel.prompt_edit.keyPressEvent(ev)
        qapp.processEvents()
        assert ev.isAccepted()
        assert clicks == {"heuristic": 1, "run": 0}
        # Enter sin Ctrl inserta salto de línea, no envía.
        ev2 = QKeyEvent(QKeyEvent.KeyPress, Qt.Key_Return, Qt.NoModifier)
        panel.prompt_edit.keyPressEvent(ev2)
        qapp.processEvents()
        assert clicks == {"heuristic": 1, "run": 0}
        assert "\n" in panel.prompt_edit.toPlainText()
        # En modo remoto, Ctrl+Enter dispara el botón de consulta.
        panel.mode_combo.setCurrentText("local_openai")
        qapp.processEvents()
        ev3 = QKeyEvent(QKeyEvent.KeyPress, Qt.Key_Enter, Qt.ControlModifier)
        panel.prompt_edit.keyPressEvent(ev3)
        qapp.processEvents()
        assert clicks == {"heuristic": 1, "run": 1}
        panel.set_user_prompt("   ")
        assert panel.user_prompt() is None
    finally:
        panel.close()
        qapp.processEvents()


def test_main_window_propagates_user_prompt(window, qapp):
    import time

    seen = {}

    class _FakeSuggestion:
        code = "X"
        severity = "INFO"
        message = "m"
        object_ref = None

    class _FakeResponse:
        summary = "ok"
        suggestions = [_FakeSuggestion()]
        warnings = []
        error = None

    class _FakeAssistant:
        def analyze(self, project, drc_report=None, user_prompt=None):
            seen["user_prompt"] = user_prompt
            return _FakeResponse()

    window.set_ai_assistant(_FakeAssistant())
    window.ai_panel.set_user_prompt("revisar GND y 5V")
    refs_before = [c.ref for c in window.project.schematic.components]
    assert window.request_ai_suggestions() is True
    deadline = time.time() + 5
    while time.time() < deadline and "user_prompt" not in seen:
        qapp.processEvents()
        time.sleep(0.05)
    qapp.processEvents()
    assert seen.get("user_prompt") == "revisar GND y 5V"
    assert [c.ref for c in window.project.schematic.components] == refs_before
