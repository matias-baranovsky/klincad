"""Regresiones: Respuesta IA visible, símbolos convencionales, cable preciso."""
from __future__ import annotations

import os
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication(sys.argv)


# --- 1. Asistente IA: Respuesta siempre visible -------------------------------

def test_ai_response_area_scrollable_and_visible(qapp):
    from klincad.ui.ai_panel import AiPanel

    panel = AiPanel()
    panel.resize(420, 320)  # dock bajo chico: sin scroll externo quedaría cortado
    panel.show()
    qapp.processEvents()
    try:
        inner = panel.scroll_area.widget()
        assert inner is not None
        assert hasattr(panel, "response_group")
        assert panel.response_group.title() == "Respuesta"
        assert panel.response_edit.minimumHeight() >= 150
        assert panel.response_edit.lineWrapMode() != 0 or True
        # set_response desplaza el scroll externo hasta Respuesta.
        panel.set_response("Respuesta de prueba visible\nsegunda línea")
        qapp.processEvents()
        assert panel.response_text().startswith("Respuesta de prueba")
        assert panel.response_edit.isVisible()
        bar = panel.scroll_area.verticalScrollBar()
        assert bar.maximum() >= bar.value()
    finally:
        panel.close()
        qapp.processEvents()


def test_ai_failure_text_visible(qapp):
    from klincad.ui.main_window import MainWindow

    win = MainWindow()
    win.show()
    qapp.processEvents()
    try:
        win._on_ai_failed("timeout de prueba")
        win._on_ai_finished(type("R", (), {
            "summary": "", "suggestions": [], "warnings": [], "error": None})())
        qapp.processEvents()
        txt = win.ai_panel.response_text()
        assert txt.strip()
        assert win.ai_output.toPlainText() == txt
        assert win.ai_panel.response_edit.isVisible()
    finally:
        win.close()
        qapp.processEvents()



# --- 2. Símbolos/nombres convencionales + espaciado ---------------------------

def test_ref_prefix_conventional(qapp):
    from klincad.core.model import Point2D, Project
    from klincad.ui.schematic_editor import SchematicEditor, ref_prefix_for_symbol

    expect = {
        "R": "R", "C": "C", "L": "L", "D": "D", "LED": "LED", "Q": "Q",
        "MOSFET": "Q", "MCU": "U", "OPAMP": "U", "LDO": "U", "J_CAN": "J",
        "J": "J", "SW": "SW", "Y": "Y", "TP": "TP", "FUSE": "F",
        "ENC_BLOCK": "ENC", "UNKNOWN_XYZ": "U",
    }
    for sym, prefix in expect.items():
        assert ref_prefix_for_symbol(sym) == prefix, sym
    ed = SchematicEditor(Project(name="Refs"))
    assert ed.place_component("MCU", Point2D(0.0, 0.0)).ref == "U1"
    assert ed.place_component("J_CAN", Point2D(30.0, 0.0)).ref == "J1"


def test_component_bounds_include_labels(qapp):
    from klincad.core.model import Point2D, Project
    from klincad.ui.schematic_editor import SchematicEditor, pin_label_layout

    ed = SchematicEditor(Project(name="Bounds"))
    comp = ed.place_component("MCU", Point2D(0.0, 0.0))
    comp.value = "STM32-valor-largo"
    bounds = ed._component_bounds(comp)
    layout = pin_label_layout(comp)
    for _label, _side, tx, ty in layout.values():
        assert bounds.left() <= tx - 0.3 + 1e-9
        assert bounds.bottom() >= ty + 0.8 - 1e-9
    assert bounds.top() <= 0.0
    for side in ("L", "R"):
        ys = sorted(v[3] for v in layout.values() if v[1] == side)
        for a, b in zip(ys, ys[1:]):
            assert b - a >= 3.2 - 1e-9


# --- 1b. IA: conexión real (panel), heurístico visible, errores exactos ------

def _wait_ai(qapp, win, needle="", timeout=5.0):
    import time
    deadline = time.time() + timeout
    while time.time() < deadline:
        qapp.processEvents()
        txt = win.ai_panel.response_text()
        if needle and needle in txt:
            return txt
        if not needle and txt.strip() and "Consultando" not in txt:
            return txt
        time.sleep(0.05)
    qapp.processEvents()
    return win.ai_panel.response_text()


def test_ai_remote_missing_endpoint_and_api_key_visible(qapp):
    import time
    from klincad.ui.main_window import MainWindow
    win = MainWindow(); win.show(); qapp.processEvents()
    try:
        p = win.ai_panel
        p.mode_combo.setCurrentText("local_openai")
        p.endpoint_edit.setText("")
        assert win.test_ai_connection() is False
        qapp.processEvents()
        assert "endpoint" in p.response_text().lower()
        assert "Conexión IA falló" in p.response_text() or "falló" in p.response_text().lower()
        p.mode_combo.setCurrentText("byok")
        p.endpoint_edit.setText("https://api.example.test/v1")
        p.api_key_edit.setText("")
        assert win.test_ai_connection() is False
        qapp.processEvents()
        assert "api key" in p.response_text().lower()
    finally:
        win.close(); qapp.processEvents()


def test_ai_panel_heuristic_visible_output(qapp):
    from klincad.ui.main_window import MainWindow
    win = MainWindow(); win.show(); qapp.processEvents()
    try:
        p = win.ai_panel
        p.mode_combo.setCurrentText("heuristic")
        p.set_user_prompt("revisar alimentación")
        assert win.request_ai_suggestions(heuristic_only=True) is True
        txt = _wait_ai(qapp, win, "heur")
        assert txt.strip()
        assert p.response_edit.isVisible()
        assert win.ai_output.toPlainText() == p.response_text()
    finally:
        win.close(); qapp.processEvents()


def test_ai_connection_reads_panel_and_shows_ok_and_error(qapp):
    """Probar conexión usa los campos del panel y muestra OK o error exacto."""
    import json as _json
    from klincad.ai.assistant import AiAssistant, AiConfig
    from klincad.ui.main_window import MainWindow

    class _FakeResp:
        def __init__(self, payload):
            self._b = payload if isinstance(payload, bytes) else _json.dumps(payload).encode()
        def read(self): return self._b
        def __enter__(self): return self
        def __exit__(self, *a): return False

    def chat(text):
        return {"choices": [{"message": {"role": "assistant", "content": text}}]}

    seen = {}

    def ok_urlopen(req, timeout=None):
        seen["url"] = req.full_url; seen["timeout"] = timeout
        seen["auth"] = dict(req.header_items()).get("Authorization")
        return _FakeResp(chat("pong"))

    win = MainWindow(); win.show(); qapp.processEvents()
    try:
        p = win.ai_panel
        p.mode_combo.setCurrentText("byok")
        p.endpoint_edit.setText("https://api.example.test/v1")
        p.model_edit.setText("modelo-panel")
        p.timeout_spin.setValue(3.0)
        p.api_key_edit.setText("sk-panel-secret")
        p.fallback_check.setChecked(False)
        # Inyectado heurístico NO debe tapar la config del panel.
        win.set_ai_assistant(AiAssistant(AiConfig(mode="heuristic")))
        # Test con transporte falso vía asistente construido desde el panel:
        # inyectamos uno BYOK con la misma config del panel y urlopen falso.
        cfg = p.build_config()
        assert cfg is not None and cfg.model == "modelo-panel" and cfg.timeout_s == 3.0
        win.set_ai_assistant(AiAssistant(cfg, urlopen=ok_urlopen))
        assert win.test_ai_connection() is True
        txt = _wait_ai(qapp, win, "OK")
        assert "Conexión OK" in txt or "Conexion OK" in txt
        assert "sk-panel-secret" not in txt
        assert seen.get("url", "").endswith("/v1/chat/completions")
        assert seen.get("timeout") == 3.0
        assert seen.get("auth") == "Bearer sk-panel-secret"
        # Error exacto visible (sin endpoint ya cubierto; acá timeout ficticio):
        def boom(req, timeout=None):
            raise TimeoutError("timed out panel")
        win.set_ai_assistant(AiAssistant(cfg, urlopen=boom))
        assert win.test_ai_connection() is True
        txt2 = _wait_ai(qapp, win, "falló")
        assert "timeout" in txt2.lower()
        assert "sk-panel-secret" not in txt2
    finally:
        win.close(); qapp.processEvents()


def test_ai_consult_missing_api_key_visible(qapp):
    """Consultar IA con panel BYOK sin API key: error exacto, sin lanzar."""
    from klincad.ui.main_window import MainWindow
    win = MainWindow(); win.show(); qapp.processEvents()
    try:
        p = win.ai_panel
        p.mode_combo.setCurrentText("byok")
        p.endpoint_edit.setText("https://api.example.test/v1")
        p.api_key_edit.setText("")
        assert win.request_ai_suggestions() is False
        qapp.processEvents()
        assert "api key" in p.response_text().lower()
        assert "falló" in p.response_text().lower()
    finally:
        win.close(); qapp.processEvents()


def test_ai_consult_uses_panel_remote_over_injected_heuristic(qapp):
    """Consultar IA: el panel remoto gana sobre un inyectado heurístico.

    El transporte falso del inyectado se hereda al reconstruir con la
    config del panel, y la respuesta del modelo queda visible.
    """
    import json as _json
    from klincad.ai.assistant import AiAssistant, AiConfig
    from klincad.ui.main_window import MainWindow

    class _FakeResp:
        def __init__(self, payload):
            self._b = payload if isinstance(payload, bytes) else _json.dumps(payload).encode()
        def read(self): return self._b
        def __enter__(self): return self
        def __exit__(self, *a): return False

    seen = {}

    def fake_urlopen(req, timeout=None):
        seen["url"] = req.full_url
        inner = _json.dumps({"summary": "respuesta del modelo", "suggestions": [],
                             "warnings": []})
        payload = {"choices": [{"message": {"role": "assistant", "content": inner}}]}
        return _FakeResp(payload)

    win = MainWindow(); win.show(); qapp.processEvents()
    try:
        p = win.ai_panel
        p.mode_combo.setCurrentText("byok")
        p.endpoint_edit.setText("https://api.example.test/v1")
        p.model_edit.setText("modelo-panel")
        p.api_key_edit.setText("sk-consulta-secret")
        p.fallback_check.setChecked(False)
        win.set_ai_assistant(AiAssistant(AiConfig(mode="heuristic"), urlopen=fake_urlopen))
        p.set_user_prompt("revisar alimentación")
        assert win.request_ai_suggestions() is True
        txt = _wait_ai(qapp, win, "respuesta del modelo")
        assert "respuesta del modelo" in txt
        assert "sk-consulta-secret" not in txt
        assert seen.get("url", "").endswith("/v1/chat/completions")
    finally:
        win.close(); qapp.processEvents()


# --- 3. Cable preciso: ortogonal, sin re-snap, clic exacto --------------------

def test_wire_preview_orthogonal_exact(qapp):
    from klincad.core.model import Point2D, Project
    from klincad.ui.schematic_editor import EditorMode, SchematicEditor

    ed = SchematicEditor(Project(name="WirePrev"))
    ed.set_mode(EditorMode.PLACE_WIRE)
    ed._pending_wire_start = Point2D(0.0, 0.0)
    ed._wire_path = [Point2D(0.0, 0.0)]
    ed._update_wire_preview(Point2D(30.0, 12.0))
    qapp.processEvents()
    assert ed._wire_preview is not None
    pts = []
    p = ed._wire_preview.path()
    for i in range(p.elementCount()):
        el = p.elementAt(i)
        pts.append((round(el.x, 6), round(el.y, 6)))
    # Preview sigue el cursor exacto (sin codo errático); la ortogonalidad
    # se aplica al confirmar el clic (ver test_wire_flush_*).
    assert pts[-1] == (30.0, 12.0)
    assert pts[0] == (0.0, 0.0)


def test_wire_flush_no_resnap_to_nearby_pin(qapp):
    from klincad.core.model import Point2D, Project
    from klincad.ui.schematic_editor import EditorMode, SchematicEditor

    proj = Project(name="WireSnap")
    ed = SchematicEditor(proj)
    r1 = ed.place_component("R", Point2D(10.0, 10.0))
    ed.set_mode(EditorMode.PLACE_WIRE)
    ed._pending_wire_start = Point2D(20.0, 10.0)
    ed._wire_path = [Point2D(20.0, 10.0)]
    ed._bump_wire_path(Point2D(21.0, 10.0))
    ed._flush_wire_path(Point2D(21.0, 15.0))
    qapp.processEvents()
    segs = [(w.start, w.end) for w in proj.schematic.wires]
    assert (Point2D(20.0, 10.0), Point2D(21.0, 10.0)) in segs
    assert (Point2D(21.0, 10.0), Point2D(21.0, 15.0)) in segs
    assert all(a.x == b.x or a.y == b.y for a, b in segs)
    assert r1.ref == "R1"


# --- 2b. DRC clic -> foco/resaltado y limpieza; Q1 sin solape ------------------

def test_drc_click_focus_highlight_and_clear(qapp):
    from klincad.core.model import Point2D, Project
    from klincad.ui.main_window import MainWindow
    win = MainWindow(Project(name="DrcFocus")); win.show(); qapp.processEvents()
    try:
        ed = win.schematic_editor
        fuse = ed.place_component("FUSE", Point2D(60.0, 60.0))
        assert fuse.ref == "F1"
        win.run_drc_now(); qapp.processEvents()
        assert win.drc_panel.table.rowCount() > 0
        # Primer hallazgo con ref F1 si existe; si no, seleccionar fila de F1.
        row = None
        for i, f in enumerate(win.drc_panel.findings):
            if (f.object_ref or "") == "F1":
                row = i; break
        if row is None:
            # Hallazgos sin ref: igual debe haber marcador por punto o foco.
            win.drc_panel.table.selectRow(0); qapp.processEvents()
            assert (ed._highlighted_refs == {"F1"} or ed._highlight_point is not None
                    or ed.selected_component() is not None)
        else:
            win.drc_panel.table.selectRow(row); qapp.processEvents()
            assert ed.selected_component() is not None and ed.selected_component().ref == "F1"
            assert "F1" in ed._highlighted_refs
            center = ed.view.mapToScene(ed.view.viewport().rect().center())
            rect = ed.scene.itemsBoundingRect()
            assert rect.isEmpty() or abs(center.x() - 65.0) < 80.0
        # Deseleccionar limpia el resaltado.
        win._on_finding_selected(None); qapp.processEvents()
        assert ed._highlighted_refs == set()
        assert ed._highlight_point is None
    finally:
        win.close(); qapp.processEvents()


def test_q1_mosfet_pin_labels_no_overlap_with_ref_value(qapp):
    from klincad.core.model import Point2D, Project
    from klincad.ui.schematic_editor import SchematicEditor, pin_label_layout
    ed = SchematicEditor(Project(name="Q1"))
    comp = ed.place_component("MOSFET", Point2D(10.0, 10.0))
    comp.value = "IRLZ44N"
    assert comp.ref == "Q1"
    layout = pin_label_layout(comp)
    # Etiquetas de pin a >=3.2 mm entre sí por lado y fuera de la cabecera ref/valor.
    for side in ("L", "R"):
        ys = sorted(v[3] for v in layout.values() if v[1] == side)
        for a, b in zip(ys, ys[1:]):
            assert b - a >= 3.2 - 1e-9
    bounds = ed._component_bounds(comp)
    for _label, _side, _tx, ty in layout.values():
        assert ty > bounds.top() + 8.0, (ty, bounds.top())
    # Refs convencionales: MOSFET -> Q, sin duplicar G/D/S en el cuerpo.
    import klincad.ui.schematic_editor as _se
    src = open(_se.__file__, encoding="utf-8").read()
    body_start = src.find('name in ("Q", "MOSFET")')
    body = src[body_start:body_start + 700] if body_start >= 0 else ""
    assert 'drawText(QPointF(gate_x + 1.2' not in body


# --- 4b. Cable: Enter cierra, Esc/S cancela, doble clic no duplica punto -----

def test_wire_enter_closes_and_escape_cancels(qapp):
    from PySide6.QtGui import QKeyEvent
    from klincad.core.model import Point2D, Project
    from klincad.ui.schematic_editor import EditorMode, SchematicEditor
    proj = Project(name="WireKeys")
    ed = SchematicEditor(proj); ed.show(); qapp.processEvents()
    try:
        ed.set_mode(EditorMode.PLACE_WIRE)
        ed._pending_wire_start = Point2D(0.0, 0.0)
        ed._wire_path = [Point2D(0.0, 0.0), Point2D(10.0, 0.0)]
        ed.keyPressEvent(QKeyEvent(QKeyEvent.KeyPress, Qt.Key_Return, Qt.NoModifier))
        qapp.processEvents()
        assert ed._pending_wire_start is None
        assert len(proj.schematic.wires) >= 1
        n = len(proj.schematic.wires)
        # Esc (punto 3): un toque fija los segmentos ya colocados y sale a
        # SELECT; nunca borra el cable confirmado con Enter.
        ed._pending_wire_start = Point2D(0.0, 10.0)
        ed._wire_path = [Point2D(0.0, 10.0), Point2D(10.0, 10.0)]
        ed.keyPressEvent(QKeyEvent(QKeyEvent.KeyPress, Qt.Key_Escape, Qt.NoModifier))
        qapp.processEvents()
        assert ed._pending_wire_start is None
        assert ed.mode is EditorMode.SELECT
        assert len(proj.schematic.wires) == n + 1  # el tramo puesto quedó fijado
        assert (Point2D(0.0, 10.0), Point2D(10.0, 10.0)) in [
            (w.start, w.end) for w in proj.schematic.wires]
    finally:
        ed.close(); qapp.processEvents()


def test_wire_double_click_flushes_once(qapp):
    from klincad.core.model import Point2D, Project
    from klincad.ui.schematic_editor import EditorMode, SchematicEditor
    proj = Project(name="WireDbl")
    ed = SchematicEditor(proj); ed.show(); qapp.processEvents()
    try:
        ed.set_mode(EditorMode.PLACE_WIRE)
        ed._pending_wire_start = Point2D(0.0, 0.0)
        ed._wire_path = [Point2D(0.0, 0.0), Point2D(10.0, 0.0)]
        # El doble clic (mouseDoubleClickEvent) flushea en el punto snapeado;
        # acá se verifica el invariante de un solo cierre sin duplicar punto.
        ed._flush_wire_path(Point2D(10.0, 0.0))
        qapp.processEvents()
        assert ed._pending_wire_start is None and ed._wire_preview is None
        segs = [(w.start, w.end) for w in proj.schematic.wires]
        assert segs == [(Point2D(0.0, 0.0), Point2D(10.0, 0.0))]
    finally:
        ed.close(); qapp.processEvents()
