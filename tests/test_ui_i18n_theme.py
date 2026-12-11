"""I18N ES/EN + tema fusionado KlinCAD+MB (offscreen, sin PySide6 obligatorio)."""
from __future__ import annotations

import os
import subprocess
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

pytest.importorskip("PySide6")

from PySide6.QtWidgets import QApplication  # noqa: E402

from klincad.core.model import Component, PcbBoard, Pin, Project, Schematic  # noqa: E402
from klincad.ui import i18n  # noqa: E402
from klincad.ui.i18n import Language, current_language, tr  # noqa: E402
from klincad.ui.pcb_editor import PcbEditorMode  # noqa: E402
from klincad.ui.schematic_editor import EditorMode  # noqa: E402
from klincad.ui.theme import CANVAS_COLORS, COLORS, application_stylesheet  # noqa: E402


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication(sys.argv)


@pytest.fixture(autouse=True)
def _restore_language():
    """Cada test parte en ES y restaura ES (tr depende del global)."""
    i18n.set_language(Language.ES)
    yield
    i18n.set_language(Language.ES)


def _project() -> Project:
    comp = Component(ref="U1", symbol_name="MCU",
                     pins=[Pin(number="1", name="IN")])
    return Project(name="DemoI18n", schematic=Schematic(components=[comp]))


def test_i18n_parity_es_en():
    assert set(i18n._ES) == set(i18n._EN), sorted(set(i18n._ES) ^ set(i18n._EN))
    assert current_language() is Language.ES
    assert tr("tab.schematic") == "Esquemático"
    assert tr("tab.schematic", Language.EN) == "Schematic"
    assert tr("action.run_drc") == "Ejecutar DRC"
    assert tr("action.run_drc", Language.EN) == "Run DRC"
    assert tr("sch.wire_mode") == "Cable (W)"
    assert tr("sch.wire_mode", Language.EN) == "Wire (W)"
    assert tr("sch.category.all") == "Todas"
    assert tr("sch.category.all", Language.EN) == "All"
    assert i18n.CATEGORY_ALL_VALUES == ("Todas", "All")


def test_theme_stylesheet_non_empty_and_canvas():
    qss = application_stylesheet()
    assert qss and "QMainWindow" in qss and "QPushButton#AiPrimary" in qss
    for key in ("background", "grid_minor", "grid_major", "schematic_wire",
                "pcb_f_cu", "pcb_b_cu", "pcb_via", "pcb_highlight"):
        assert CANVAS_COLORS[key].startswith("#")
    assert COLORS["emerald"] and COLORS["night_bg"]


def test_main_window_language_switch_preserves_state(qapp):
    from klincad.ui.main_window import MainWindow

    win = MainWindow(_project())
    win.show()
    qapp.processEvents()
    try:
        assert win.new_action.text().startswith("Nuevo")
        assert win.run_drc_action.text() == "Ejecutar DRC"
        assert win.central_tab.tabText(0) == "Esquemático"
        assert win.file_menu.title() == "&Archivo"
        assert win.styleSheet()
        assert win.schematic_editor.symbol_category_combo.itemText(0) == "Todas"
        cats = [win.schematic_editor.symbol_category_combo.itemText(i)
                for i in range(win.schematic_editor.symbol_category_combo.count())]
        assert "Potencia" in cats

        win.set_language(Language.EN)
        qapp.processEvents()
        assert current_language() is Language.EN
        assert win._language_actions["en"].isChecked()
        assert win.new_action.text().startswith("New")
        assert win.run_drc_action.text() == "Run DRC"
        assert win.central_tab.tabText(0) == "Schematic"
        assert win.file_menu.title() == "&File"
        assert win._language_menu.title() == "Language"
        assert win.export_bom_csv_action.text() == "BOM CSV…"
        # Centinela visible cambia; la categoría real no se traduce.
        assert win.schematic_editor.symbol_category_combo.itemText(0) == "All"
        cats_en = [win.schematic_editor.symbol_category_combo.itemText(i)
                   for i in range(
                       win.schematic_editor.symbol_category_combo.count())]
        assert "Potencia" in cats_en
        assert win.ai_panel.run_button.text().startswith("Query AI")
        assert win.drc_panel.summary_label.text()
        assert win.properties_panel.project_group.title() == "Project"

        win.set_language(Language.ES)
        qapp.processEvents()
        assert win.new_action.text().startswith("Nuevo")
        assert win.central_tab.tabText(0) == "Esquemático"
        assert win.schematic_editor.symbol_category_combo.itemText(0) == "Todas"
    finally:
        win.close()
        qapp.processEvents()


def test_editors_retranslate_preserves_mode(qapp):
    from klincad.ui.pcb_editor import PcbEditor
    from klincad.ui.schematic_editor import SchematicEditor

    sch = SchematicEditor(Project(name="SchI18n"))
    sch.show()
    qapp.processEvents()
    try:
        assert sch.wire_mode_btn.text() == "Cable (W)"
        sch.set_mode(EditorMode.PLACE_WIRE)
        i18n.set_language(Language.EN)
        sch.retranslate_ui()
        qapp.processEvents()
        assert sch.wire_mode_btn.text() == "Wire (W)"
        assert sch.mode is EditorMode.PLACE_WIRE
        assert "Wire" in sch.mode_label.text() or "Mode:" in sch.mode_label.text()
    finally:
        sch.close()
        qapp.processEvents()

    # La sección schematic dejó el global en EN: volver a ES para construir.
    i18n.set_language(Language.ES)
    pcb_proj = Project(name="PcbI18n", board=PcbBoard(width_mm=100.0,
                                                       height_mm=80.0))
    pcb = PcbEditor(pcb_proj)
    pcb.show()
    qapp.processEvents()
    try:
        assert pcb.track_mode_btn.text() == "Pista (W)"
        pcb.set_mode(PcbEditorMode.PLACE_TRACK)
        i18n.set_language(Language.EN)
        pcb.retranslate_ui()
        qapp.processEvents()
        assert pcb.track_mode_btn.text() == "Track (W)"
        assert pcb.mode is PcbEditorMode.PLACE_TRACK
        assert "F_CU" in pcb.mode_label.text()
    finally:
        pcb.close()
        qapp.processEvents()


def test_ui_reexports_i18n_theme():
    import klincad.ui as ui

    for name in ("Language", "tr", "set_language", "current_language",
                 "COLORS", "CANVAS_COLORS", "application_stylesheet",
                 "apply_theme"):
        assert hasattr(ui, name), name


def test_core_layers_do_not_import_pyside6_or_ui():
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

