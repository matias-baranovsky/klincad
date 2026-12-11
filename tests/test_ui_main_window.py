"""MT-10: ventana principal PySide6 headless (offscreen) + CLI sin PySide6."""
from __future__ import annotations

import os
import subprocess
import sys
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

pytest.importorskip("PySide6")

from PySide6.QtWidgets import QApplication  # noqa: E402

from klincad.core.model import Component, Pin, Project, Schematic  # noqa: E402
from klincad.io.project_io import load_project  # noqa: E402


@pytest.fixture(scope="module")
def qapp():
    app = QApplication.instance() or QApplication(sys.argv)
    yield app


def _project(name: str = "DemoUI") -> Project:
    comp = Component(ref="U1", symbol_name="MCU",
                     pins=[Pin(number="1", name="IN")])
    return Project(name=name, schematic=Schematic(components=[comp]))


@pytest.fixture()
def window(qapp):
    from klincad.ui.main_window import MainWindow

    win = MainWindow(_project())
    win.show()
    qapp.processEvents()
    yield win
    win.close()
    qapp.processEvents()


def test_create_main_window_new_project(window):
    assert window.project.name == "DemoUI"
    assert window.properties_panel.project_name_edit.text() == "DemoUI"
    assert window.drc_panel.table.rowCount() == 0
    assert window.new_action.text().startswith("Nuevo")
    assert window.run_drc_action.text() == "Ejecutar DRC"


def test_new_project_resets(window):
    window.new_project("Fresh")
    assert window.project.name == "Fresh"
    assert window.current_path is None
    assert window.properties_panel.project_name_edit.text() == "Fresh"


def test_save_and_load_roundtrip(window, tmp_path, qapp):
    path = tmp_path / "demo.json"
    saved = window.save_project(path)
    assert saved == path
    assert path.exists()
    assert not window.is_dirty
    assert load_project(path).name == "DemoUI"

    other = _project("Other")
    window.set_project(other)
    window.open_project(path)
    assert window.project.name == "DemoUI"
    assert window.current_path == path
    qapp.processEvents()


def test_run_drc_reflected_in_panel(window, qapp):
    report = window.run_drc_now()
    assert report.findings
    assert window.drc_panel.report is report
    assert window.drc_panel.table.rowCount() == len(report.findings)
    sev = window.drc_panel.table.item(0, 0).text()
    assert sev in {"ERROR", "WARNING", "INFO"}
    qapp.processEvents()


def test_select_finding_selects_component(window, qapp):
    window.run_drc_now()
    qapp.processEvents()
    window.drc_panel.table.selectRow(0)
    qapp.processEvents()
    sel = window.properties_panel.selected_component()
    assert sel is not None and sel.ref == "U1"


def test_properties_edit_syncs_model(window, qapp):
    window.properties_panel.project_name_edit.setText("Renamed")
    window.properties_panel.project_name_edit.editingFinished.emit()
    assert window.project.name == "Renamed"
    window.properties_panel.component_value_edit.setText("10k")
    window.properties_panel.apply_edits()
    assert window.project.schematic.components[0].value == "10k"


def test_ai_not_configured_does_not_fail(window, qapp):
    # Nuevo contrato UI: sin asistente inyectado, el panel construye heuristico
    # por defecto y lo ejecuta sin bloquear (nunca falla).
    deadline = time.time() + 5
    assert window.request_ai_suggestions() is True
    while time.time() < deadline:
        qapp.processEvents()
        if window.ai_output.toPlainText():
            break
        time.sleep(0.05)
    assert window.ai_output.toPlainText()
    qapp.processEvents()


def test_ai_heuristic_runs_off_thread(window, qapp):
    from klincad.ai.assistant import AiAssistant

    window.set_ai_assistant(AiAssistant())
    assert window.request_ai_suggestions() is True
    # La ventana muestra feedback inmediato ("consultando…"); hay que esperar
    # a la respuesta final del hilo, no solo a que el texto sea no-vacío.
    deadline = time.time() + 5
    text = ""
    while time.time() < deadline:
        qapp.processEvents()
        text = window.ai_output.toPlainText()
        if "FLOATING_PIN" in text or "flotante" in text or "sugerencia" in text.lower():
            break
        time.sleep(0.05)
    assert "FLOATING_PIN" in text or "flotante" in text or "sugerencia" in text.lower()
    # El asistente nunca muta el modelo.
    assert window.project.schematic.components[0].ref == "U1"


def test_ui_reexports():
    import klincad.ui as ui

    for name in ("MainWindow", "PropertiesPanel", "DrcPanel", "launch_ui", "main"):
        assert hasattr(ui, name)


def test_cli_headless_does_not_import_pyside6():
    code = (
        "import sys; sys.argv=['klincad','info'];"
        "from klincad.cli import main;"
        "main(['info']);"
        "assert 'PySide6' not in sys.modules, sorted(m for m in sys.modules if 'PySide6' in m)"
    )
    proc = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, timeout=60)
    assert proc.returncode == 0, proc.stderr
