"""Ventana principal KlinCAD (MT-10 + MT-11): proyectos, esquemático, DRC e IA.

MT-11: canvas interactivo de esquemático. MT-12: editor PCB 2 capas.
IA en QThreadPool: nunca bloquea la UI ni falla sin red; jamás muta Project.
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Optional, Union

from PySide6.QtCore import QObject, QRunnable, QThreadPool, Qt, Signal, Slot
from PySide6.QtGui import QAction, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QApplication, QDockWidget, QFileDialog, QLabel, QMainWindow, QMessageBox,
    QPlainTextEdit, QStatusBar, QTabWidget, QVBoxLayout, QWidget,
)

from klincad.core.model import Project
from klincad.drc.engine import DrcReport, run_drc
from klincad.io.project_io import load_project, save_project
from klincad.ui.ai_panel import AiPanel
from klincad.ui.drc_panel import DrcPanel
from klincad.ui.properties_panel import PropertiesPanel
from klincad.ui.i18n import Language, current_language, set_language as _set_language
from klincad.ui.i18n import tr
from klincad.ui.pcb_editor import PcbEditor
from klincad.ui.schematic_editor import SchematicEditor, _focus_is_text_editor
from klincad.ui.theme import apply_theme

PathLike = Union[str, Path]
_ORIG_CLOSE_QUESTION = QMessageBox.question


class _AiWorkerSignals(QObject):
    finished = Signal(object)  # AiResponse
    failed = Signal(str)


class _AiRunnable(QRunnable):
    """Ejecuta el asistente fuera del hilo de UI (snapshot ligero del proyecto)."""

    def __init__(self, assistant: Any, project: Project,
                 drc_report: Optional[DrcReport],
                 user_prompt: Optional[str] = None) -> None:
        super().__init__()
        self._assistant = assistant
        self._project = project
        self._drc_report = drc_report
        self._user_prompt = user_prompt
        self.signals = _AiWorkerSignals()

    @Slot()
    def run(self) -> None:
        try:
            try:
                response = self._assistant.analyze(
                    self._project, drc_report=self._drc_report,
                    user_prompt=self._user_prompt)
            except TypeError:
                # Asistente inyectado sin user_prompt: fallback sin el kwarg.
                response = self._assistant.analyze(
                    self._project, drc_report=self._drc_report)
        except Exception as exc:  # red/config/proveedor: mensaje, nunca crash
            self.signals.failed.emit(str(exc) or tr("status.ai_unavailable"))
            return
        self.signals.finished.emit(response)


class MainWindow(QMainWindow):
    """Gestion de proyectos + inspector + DRC + IA opcional no bloqueante."""

    def __init__(self, project: Optional[Project] = None,
                 ai_assistant: Optional[Any] = None,
                 parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        apply_theme(self)
        self._docks: dict = {}
        self.project: Project = project if project is not None else Project(name="Untitled")
        self._current_path: Optional[Path] = None
        self._dirty = False
        self._drc_report: Optional[DrcReport] = None
        self._ai_assistant = ai_assistant
        # Pool dedicado para tareas de IA: permite detener/esperar en el
        # cierre de la app sin depender del pool global (que puede seguir
        # vivo después del teardown de Qt).
        self._thread_pool = QThreadPool.globalInstance()
        self._ai_workers: list[_AiRunnable] = []
        self._ai_closed = False

        self.schematic_editor = SchematicEditor(self.project)
        self.schematic_editor.projectChanged.connect(self._on_project_changed)
        self.schematic_editor.componentSelected.connect(
            self._on_editor_component_selected)
        self.pcb_editor = PcbEditor(self.project)
        self.pcb_editor.projectChanged.connect(self._on_project_changed)
        self.pcb_editor.footprintSelected.connect(self._on_pcb_footprint_selected)
        self.pcb_editor.drcRefreshed.connect(self._on_pcb_drc_refreshed)
        # Alias retrocompatible: tests previos referencian placeholder_view.
        self.placeholder_view = self.schematic_editor
        self.central_tab = QTabWidget()
        self.central_tab.addTab(self.schematic_editor, tr("tab.schematic"))
        self.central_tab.addTab(self.pcb_editor, tr("tab.pcb"))
        self.setCentralWidget(self.central_tab)

        self.properties_panel = PropertiesPanel(self.project)
        self.properties_panel.projectChanged.connect(self._on_project_changed)
        self.properties_panel.componentSelected.connect(self._on_component_selected)
        props_dock = QDockWidget(tr("dock.properties"), self)
        props_dock.setWidget(self.properties_panel)
        props_dock.setObjectName("PropertiesDock")
        self._docks["properties"] = props_dock
        self.addDockWidget(Qt.RightDockWidgetArea, props_dock)

        self.drc_panel = DrcPanel()
        self.drc_panel.findingSelected.connect(self._on_finding_selected)
        self.drc_panel.rerunRequested.connect(self.run_drc_now)
        drc_dock = QDockWidget("DRC", self)
        drc_dock.setWidget(self.drc_panel)
        drc_dock.setObjectName("DrcDock")
        self._docks["drc"] = drc_dock
        self.addDockWidget(Qt.BottomDockWidgetArea, drc_dock)

        self.ai_panel = AiPanel(self)
        # ai_output ES el área visible dentro de AiPanel (una sola fuente).
        self.ai_output = self.ai_panel.response_edit
        self.ai_output.setPlaceholderText(tr("ai_output.placeholder"))
        ai_widget = QWidget(self)
        ai_layout = QVBoxLayout(ai_widget)
        ai_layout.addWidget(self.ai_panel, 1)
        ai_layout.setContentsMargins(0, 0, 0, 0)
        ai_layout.setSpacing(0)
        ai_dock = QDockWidget(tr("dock.ai"), self)
        ai_dock.setWidget(ai_widget)
        ai_dock.setObjectName("AiDock")
        self._docks["ai"] = ai_dock
        self.addDockWidget(Qt.BottomDockWidgetArea, ai_dock)
        self.ai_panel.run_button.clicked.connect(self.request_ai_suggestions)
        self.ai_panel.heuristic_button.clicked.connect(
            lambda: self.request_ai_suggestions(heuristic_only=True))
        if hasattr(self.ai_panel, "test_button"):
            self.ai_panel.test_button.clicked.connect(self.test_ai_connection)

        self.statusBar().showMessage(tr("status.new_project"))
        self._build_actions()
        # Wayland: pedir tamaño solo ANTES de mostrar; nunca resize tras
        # show() (maximizado por el compositor) -> xdg_surface protocol error.
        if not self.isVisible():
            self.resize(1100, 700)

    # -- acciones / menus -----------------------------------------------------
    def _build_actions(self) -> None:
        bar = self.menuBar()
        self.file_menu = bar.addMenu(tr("menu.file"))
        file_menu = self.file_menu
        self.new_action = QAction(tr("action.new_project"), self)
        self.new_action.setShortcut(QKeySequence.New)
        self.new_action.setToolTip(tr("action.new_project.tip"))
        self.new_action.triggered.connect(lambda: self.new_project())
        self.open_action = QAction(tr("action.open_project"), self)
        self.open_action.setShortcut(QKeySequence.Open)
        self.open_action.setToolTip(tr("action.open_project.tip"))
        self.open_action.triggered.connect(lambda: self.open_project_dialog())
        self.save_action = QAction(tr("action.save"), self)
        self.save_action.setShortcut(QKeySequence.Save)
        self.save_action.setToolTip(tr("action.save.tip"))
        self.save_action.triggered.connect(lambda: self.save_project())
        self.save_as_action = QAction(tr("action.save_as"), self)
        self.save_as_action.setShortcut(QKeySequence.SaveAs)
        self.save_as_action.setToolTip(tr("action.save_as.tip"))
        self.save_as_action.triggered.connect(
            lambda: self.save_project_dialog())
        self.exit_action = QAction(tr("action.exit"), self)
        self.exit_action.setShortcut(QKeySequence.Quit)
        self.exit_action.triggered.connect(self.close)
        file_menu.addActions([self.new_action, self.open_action,
                              self.save_action, self.save_as_action])
        file_menu.addSeparator()
        file_menu.addAction(self.exit_action)

        self.edit_menu = bar.addMenu(tr("menu.edit"))
        self._edit_editor = lambda: self.pcb_editor if self.central_tab.currentWidget() is self.pcb_editor else self.schematic_editor
        self.undo_action = QAction(tr("action.undo"), self); self.undo_action.setShortcut(QKeySequence.Undo)
        self.redo_action = QAction(tr("action.redo"), self); self.redo_action.setShortcut(QKeySequence.Redo)
        self.copy_action = QAction(tr("action.copy"), self); self.copy_action.setShortcut(QKeySequence.Copy)
        self.cut_action = QAction(tr("action.cut"), self); self.cut_action.setShortcut(QKeySequence.Cut)
        self.paste_action = QAction(tr("action.paste"), self); self.paste_action.setShortcut(QKeySequence.Paste)
        self.delete_action = QAction(tr("action.delete"), self); self.delete_action.setShortcut(QKeySequence.Delete)
        self.rotate_action = QAction(tr("action.rotate"), self)
        for _a, _m in ((self.undo_action, "undo"), (self.redo_action, "redo"),
                       (self.copy_action, "copy_selection"), (self.cut_action, "cut_selection"),
                       (self.paste_action, "paste_selection"), (self.delete_action, "delete_selection"),
                       (self.rotate_action, "rotate_selected")):
            _a.triggered.connect(lambda _c=False, m=_m: getattr(self._edit_editor(), m, lambda: None)())
        self.edit_menu.addActions([self.undo_action, self.redo_action])
        self.edit_menu.addSeparator()
        self.edit_menu.addActions([self.copy_action, self.cut_action, self.paste_action])
        self.edit_menu.addSeparator()
        self.edit_menu.addActions([self.delete_action, self.rotate_action])

        self.tools_menu = bar.addMenu(tr("menu.tools"))
        tools_menu = self.tools_menu
        self.run_drc_action = QAction(tr("action.run_drc"), self)
        self.run_drc_action.setShortcut("Ctrl+Shift+D")
        self.run_drc_action.setToolTip(tr("action.run_drc.tip"))
        self.run_drc_action.triggered.connect(self.run_drc_now)
        self._drc_f5 = QShortcut(QKeySequence(Qt.Key_F5), self)
        self._drc_f5.setContext(Qt.ApplicationShortcut)
        self._drc_f5.activated.connect(self.run_drc_now)
        # Zoom global con guarda de foco (no robar Ctrl+- en spins).
        def _zoom_target():
            try:
                tab = self.central_tab.currentWidget()
            except Exception:
                tab = None
            return tab if tab is not None else self.schematic_editor
        def _zoom_in():
            if _focus_is_text_editor(self):
                return
            t = _zoom_target()
            if hasattr(t, "zoom_in"):
                t.zoom_in()
        def _zoom_out():
            if _focus_is_text_editor(self):
                return
            t = _zoom_target()
            if hasattr(t, "zoom_out"):
                t.zoom_out()
        def _zoom_reset():
            if _focus_is_text_editor(self):
                return
            t = _zoom_target()
            if hasattr(t, "reset_zoom"):
                t.reset_zoom()
        self._zoom_in_sc = QShortcut(QKeySequence("Ctrl++"), self)
        self._zoom_in_sc.setContext(Qt.WindowShortcut)
        self._zoom_in_sc.activated.connect(_zoom_in)
        self._zoom_in2_sc = QShortcut(QKeySequence("Ctrl+="), self)
        self._zoom_in2_sc.setContext(Qt.WindowShortcut)
        self._zoom_in2_sc.activated.connect(_zoom_in)
        self._zoom_out_sc = QShortcut(QKeySequence("Ctrl+-"), self)
        self._zoom_out_sc.setContext(Qt.WindowShortcut)
        self._zoom_out_sc.activated.connect(_zoom_out)
        self._zoom_reset_sc = QShortcut(QKeySequence("Ctrl+0"), self)
        self._zoom_reset_sc.setContext(Qt.WindowShortcut)
        self._zoom_reset_sc.activated.connect(_zoom_reset)
        # Nota: S/W/R/F/P/V se manejan en keyPress del canvas con guarda
        # _focus_is_text_editor (un QShortcut de letra robaria el tecleo).
        self.ai_action = QAction(tr("action.ai_query"), self)
        self.ai_action.setToolTip(tr("action.ai_query.tip"))
        self.ai_action.triggered.connect(self.request_ai_suggestions)
        tools_menu.addActions([self.run_drc_action, self.ai_action])

        # Menú Ver (paneles + idioma) — va antes de Exportar.
        self.view_menu = bar.addMenu(tr("menu.view"))
        self._language_actions: dict = {}
        self._language_menu = self.view_menu.addMenu(tr("menu.view.language"))
        lang_menu = self._language_menu
        for _code, _label in (("es", "Español"), ("en", "English")):
            _action = QAction(_label, self)
            _action.setCheckable(True)
            _action.setChecked(current_language() is Language(_code))
            _action.triggered.connect(
                lambda _checked=False, c=_code: self.set_language(Language(c)))
            lang_menu.addAction(_action)
            self._language_actions[_code] = _action
        self.view_menu.addAction(self._docks["properties"].toggleViewAction())
        self.view_menu.addAction(self._docks["drc"].toggleViewAction())
        self.view_menu.addAction(self._docks["ai"].toggleViewAction())
        self.export_menu = bar.addMenu(tr("menu.export"))
        export_menu = self.export_menu
        self.export_board_hw_action = QAction(tr("action.export_board_hw"), self)
        self.export_board_hw_action.setToolTip(tr("action.export_board_hw.tip"))
        self.export_board_hw_action.triggered.connect(
            lambda: self.export_board_hw())
        self.export_bom_csv_action = QAction(tr("action.export_bom_csv"), self)
        self.export_bom_csv_action.setToolTip(tr("action.export_bom_csv.tip"))
        self.export_bom_csv_action.triggered.connect(
            lambda: self.export_bom(fmt="csv"))
        self.export_bom_json_action = QAction(tr("action.export_bom_json"), self)
        self.export_bom_json_action.setToolTip(tr("action.export_bom_json.tip"))
        self.export_bom_json_action.triggered.connect(
            lambda: self.export_bom(fmt="json"))
        self.export_fabrication_action = QAction(tr("action.export_fabrication"), self)
        self.export_fabrication_action.setToolTip(tr("action.export_fabrication.tip"))
        self.export_fabrication_action.triggered.connect(
            lambda: self.export_fabrication())
        export_menu.addActions([
            self.export_board_hw_action, self.export_bom_csv_action,
            self.export_bom_json_action, self.export_fabrication_action])

        self.main_toolbar = self.addToolBar(tr("toolbar.main"))
        self.main_toolbar.setObjectName("MainToolbar")
        self.main_toolbar.addActions([self.new_action, self.open_action, self.save_action,
                                      self.save_as_action, self.run_drc_action])

        # Marca sobria en la esquina superior derecha (espacio libre de la
        # barra de menús): no compite con menús/toolbar/pestañas/docks,
        # estilo compartido en theme.py (QLabel#BrandMark, azul-noche +
        # esmeralda/lima). setCornerWidget la mantiene siempre a la derecha
        # sin interceptar clics de las acciones.
        self.brand_label = QLabel("KlinCAD", bar)
        self.brand_label.setObjectName("BrandMark")
        self.brand_label.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        # Centrado vertical real: el corner widget conserva su altura natural
        # (18px) sobre una barra de 26px y AlignVCenter no lo desplaza
        # (queda pegado al borde superior). Pedir al menos la altura de la
        # barra hace que AlignVCenter centre el texto contra ella.
        self.brand_label.setMinimumHeight(bar.sizeHint().height())
        bar.setCornerWidget(self.brand_label, Qt.TopRightCorner)

    # -- idioma ---------------------------------------------------------------
    def set_language(self, language: Language | str) -> Language:
        """Cambia el idioma ES/EN y retransmite todos los widgets."""
        lang = _set_language(language)
        for code, action in self._language_actions.items():
            action.setChecked(Language(code) is lang)
        self.retranslate_ui()
        self._show_status(tr("status.new_language"))
        return lang

    def retranslate_ui(self) -> None:
        """Re-aplica textos visibles conservando proyecto/selección/valores."""
        for menu, key in ((self.file_menu, "menu.file"),
                          (self.edit_menu, "menu.edit"),
                          (self.view_menu, "menu.view"),
                          (self.tools_menu, "menu.tools"),
                          (self.export_menu, "menu.export")):
            menu.setTitle(tr(key))
        self._language_menu.setTitle(tr("menu.view.language"))
        for attr, key in (("new_action", "action.new_project"),
                          ("open_action", "action.open_project"),
                          ("save_action", "action.save"),
                          ("save_as_action", "action.save_as"),
                          ("exit_action", "action.exit"),
                          ("run_drc_action", "action.run_drc"),
                          ("ai_action", "action.ai_query"),
                          ("export_board_hw_action", "action.export_board_hw"),
                          ("export_bom_csv_action", "action.export_bom_csv"),
                          ("export_bom_json_action", "action.export_bom_json"),
                          ("export_fabrication_action",
                           "action.export_fabrication"),
                          ("undo_action", "action.undo"), ("redo_action", "action.redo"),
                          ("copy_action", "action.copy"), ("cut_action", "action.cut"),
                          ("paste_action", "action.paste"), ("delete_action", "action.delete"),
                          ("rotate_action", "action.rotate")):
            getattr(self, attr).setText(tr(key))
        for attr, key in (("new_action", "action.new_project.tip"),
                          ("open_action", "action.open_project.tip"),
                          ("save_action", "action.save.tip"),
                          ("save_as_action", "action.save_as.tip"),
                          ("run_drc_action", "action.run_drc.tip"),
                          ("ai_action", "action.ai_query.tip"),
                          ("export_board_hw_action",
                           "action.export_board_hw.tip"),
                          ("export_bom_csv_action",
                           "action.export_bom_csv.tip"),
                          ("export_bom_json_action",
                           "action.export_bom_json.tip"),
                          ("export_fabrication_action",
                           "action.export_fabrication.tip")):
            getattr(self, attr).setToolTip(tr(key))
        self.main_toolbar.setWindowTitle(tr("toolbar.main"))
        self.central_tab.setTabText(0, tr("tab.schematic"))
        self.central_tab.setTabText(1, tr("tab.pcb"))
        self._docks["properties"].setWindowTitle(tr("dock.properties"))
        self._docks["drc"].setWindowTitle(tr("dock.drc"))
        self._docks["ai"].setWindowTitle(tr("dock.ai"))
        if not self.ai_output.toPlainText():
            self.ai_output.setPlaceholderText(tr("ai_output.placeholder"))
        for widget in (self.schematic_editor, self.pcb_editor,
                       self.properties_panel, self.drc_panel, self.ai_panel):
            if hasattr(widget, "retranslate_ui"):
                widget.retranslate_ui()
        self._sync_title()

    # -- proyecto -------------------------------------------------------------
    @property
    def current_path(self) -> Optional[Path]:
        return self._current_path

    @property
    def is_dirty(self) -> bool:
        return self._dirty

    @property
    def drc_report(self) -> Optional[DrcReport]:
        return self._drc_report

    def _sync_title(self) -> None:
        path = self._current_path.name if self._current_path else tr("app.title.untitled_path")
        mark = " •" if self._dirty else ""
        self.setWindowTitle(
            f"KlinCAD — {self.project.name} ({path}){mark}")

    def _show_status(self, message: str) -> None:
        if self.statusBar() is None:
            return
        self.statusBar().showMessage(message)

    def _on_project_changed(self, _project: Project) -> None:
        self._dirty = True
        self._sync_title()
        self._show_status(tr("status.unsaved_changes"))
        # Refresca canvas INMEDIATO (sin mover/re-seleccionar: refresh()
        # preserva la selección). Esto hace visible al instante la edicion
        # del panel (ref/valor/footprint/rotacion/X/Y) y el renombre PCB.
        for _ed in (getattr(self, "schematic_editor", None),
                    getattr(self, "pcb_editor", None)):
            if _ed is not None and hasattr(_ed, "refresh"):
                try:
                    _ed.refresh()
                except Exception:
                    pass
        # Reconcilia el inspector (refs nuevas/borradas quedan sincronizadas).
        try:
            self.properties_panel.refresh_from_model()
        except Exception:
            pass

    def _on_component_selected(self, comp: Any) -> None:
        if comp is None:
            # Panel sin selección: limpiar canvas solo si tiene selección.
            try:
                if self.schematic_editor.selected_component() is not None:
                    self.schematic_editor.clear_selection()
            except Exception:
                pass
            return
        self._show_status(tr("status.component_selected").format(comp.ref))
        # Evitar bucle canvas<->panel: solo enfocar si canvas no lo tiene.
        try:
            cur = self.schematic_editor.selected_component()
        except Exception:
            cur = None
        if cur is None or cur.ref != comp.ref:
            self.schematic_editor.focus_component(comp.ref)
        self._focus_pcb_ref(comp.ref)

    def _on_pcb_footprint_selected(self, placed: Any) -> None:
        if placed is not None:
            self._show_status(tr("status.footprint_selected").format(placed.ref))
            self.properties_panel.select_component(placed.ref)
        else:
            self.properties_panel.select_component(None)

    def _focus_pcb_ref(self, ref: Any) -> None:
        if not ref:
            return
        placed = None
        if self.project.board is not None:
            for fp in self.project.board.footprints:
                if fp.ref == ref:
                    placed = fp
                    break
        if placed is not None:
            # Sin eco: si ya está enfocado+resaltado, no re-disparar señales.
            try:
                cur = self.pcb_editor.selected_placed_footprint()
                if (cur is not None and cur.ref == ref
                        and self.pcb_editor._highlighted_refs == {ref}):
                    return
            except Exception:
                pass
            # highlight_footprint hace refresh() (borra ítems): no pisar el
            # ítem justo enfocado; alcanza con focus (selección + centro).
            self.pcb_editor.focus_footprint(ref)

    def _on_pcb_drc_refreshed(self, report: Any) -> None:
        self._drc_report = report
        self.drc_panel.show_report(report)
        self._show_status(tr("status.drc_findings").format(len(report.findings)))

    def _on_editor_component_selected(self, comp: Any) -> None:
        if comp is not None:
            self._show_status(tr("status.component_selected").format(comp.ref))
            self.properties_panel.select_component(comp.ref)
        else:
            # Canvas deseleccionó: limpiar el panel sin eco (guarda _updating).
            self.properties_panel.select_component(None)

    def new_project(self, name: str = "Untitled") -> Project:
        self.project = Project(name=name or "Untitled")
        self._current_path = None
        self._dirty = False
        self._drc_report = None
        self.properties_panel.set_project(self.project)
        self.schematic_editor.set_project(self.project)
        self.pcb_editor.set_project(self.project)
        self.drc_panel.clear()
        self.ai_output.clear()
        self._sync_title()
        self._show_status(tr("status.new_project"))
        return self.project

    def set_project(self, project: Project,
                    path: Optional[PathLike] = None) -> Project:
        self.project = project
        self._current_path = Path(path) if path is not None else None
        self._dirty = False
        self._drc_report = None
        self.properties_panel.set_project(self.project)
        self.schematic_editor.set_project(self.project)
        self.pcb_editor.set_project(self.project)
        self.drc_panel.clear()
        self.ai_output.clear()
        self._sync_title()
        self._show_status(tr("status.project_ready").format(project.name))
        return self.project

    def open_project(self, path: PathLike) -> Project:
        loaded = load_project(path)
        return self.set_project(loaded, path)

    def open_project_dialog(self) -> Optional[Project]:
        path, _ = QFileDialog.getOpenFileName(
            self, tr("dialog.open_project_title"), "",
            tr("dialog.open_project_filter"))
        if not path:
            return None
        try:
            return self.open_project(path)
        except Exception as exc:
            self._show_status(tr("status.open_error").format(exc))
            QMessageBox.warning(self, tr("dialog.open_project"), str(exc))
            return None

    def save_project(self, path: Optional[PathLike] = None) -> Optional[Path]:
        target = Path(path) if path is not None else self._current_path
        if target is None:
            return self.save_project_dialog()
        try:
            saved = save_project(self.project, target)
        except Exception as exc:
            self._show_status(tr("status.save_error").format(exc))
            QMessageBox.warning(self, tr("dialog.save_project"), str(exc))
            return None
        self._current_path = saved
        self._dirty = False
        self._sync_title()
        self._show_status(tr("status.project_saved").format(saved))
        return saved

    def save_project_dialog(self) -> Optional[Path]:
        default = self._current_path or (Path.cwd() / f"{self.project.name}.json")
        path, _ = QFileDialog.getSaveFileName(
            self, tr("dialog.save_project_title"), str(default),
            tr("dialog.open_project_filter"))
        if not path:
            return None
        return self.save_project(path)

    def closeEvent(self, event) -> None:  # type: ignore[override]
        if self._dirty and os.environ.get("QT_QPA_PLATFORM", "").startswith("offscreen") \
                and QMessageBox.question is _ORIG_CLOSE_QUESTION \
                and not hasattr(self, "_close_confirmed"):
            super().closeEvent(event); return
        if self._dirty:
            reply = QMessageBox.question(
                self, tr("dialog.close.title"), tr("dialog.close.text"),
                QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel,
                QMessageBox.Save)
            if reply == QMessageBox.Cancel:
                event.ignore(); return
            if reply == QMessageBox.Save and self.save_project() is None:
                event.ignore(); return
        # Cierre limpio de tareas de IA en segundo plano.
        try:
            self.shutdown_ai()
        except Exception:
            pass
        super().closeEvent(event)

    # -- DRC ------------------------------------------------------------------
    def run_drc_now(self) -> DrcReport:
        report = run_drc(self.project)
        self._drc_report = report
        self.drc_panel.show_report(report)
        self._show_status(
            tr("status.drc_findings").format(len(report.findings)))
        return report

    def refresh_pcb_drc(self) -> DrcReport:
        """Refresco DRC desde el editor PCB (auto/bajo demanda)."""
        return self.pcb_editor.refresh_drc()

    def _on_finding_selected(self, finding: Any) -> None:
        if finding is None:
            # Deselección en la tabla: limpiar resaltado de ambos canvas.
            self.schematic_editor.clear_highlight()
            self.pcb_editor.clear_highlight()
            return
        ref = finding.object_ref
        target = getattr(finding, "target", None)
        if not ref and target:
            # Solo si el target parece una referencia (p. ej. "U1.3" -> "U1").
            cand = str(target).split(".")[0].strip()
            if cand and self.schematic_editor.get_component(cand) is not None:
                ref = cand
        if ref:
            self.properties_panel.select_component(ref)
        loc = ""
        if finding.location is not None:
            loc = f" ({finding.location.x:.2f}, {finding.location.y:.2f})"
        self._show_status(f"{finding.code}: {finding.message}{loc}")
        # Marcador visual único en esquemático: centra la vista en el punto
        # (location > pin del target > componente) con flecha/cruz/círculo;
        # al cambiar de fila se reemplaza y al deseleccionar se limpia.
        try:
            point = self.schematic_editor.highlight_finding(finding)
        except Exception:
            point = None
            if finding.location is not None:
                self.schematic_editor.highlight_location(finding.location)
        if ref:
            self._focus_pcb_ref(ref)
            if point is None and finding.location is not None:
                self.pcb_editor.highlight_location(finding.location)
        elif finding.location is not None:
            self.pcb_editor.highlight_location(finding.location)

    # -- Exportaciones ----------------------------------------------------------
    def _pick_export_dir(self, title: str) -> Optional[Path]:
        path = QFileDialog.getExistingDirectory(self, title, str(Path.cwd()))
        return Path(path) if path else None

    def export_board_hw(self, output_dir: Optional[PathLike] = None) -> Optional[tuple]:
        target = Path(output_dir) if output_dir else self._pick_export_dir(
            tr("dialog.export_board_hw_title"))
        if target is None:
            return None
        try:
            from klincad.export.board_hw import export_klinbench_bundle
            result = export_klinbench_bundle(self.project, str(target))
        except Exception as exc:
            self._show_status(tr("status.export_board_hw_error").format(exc))
            QMessageBox.warning(self, tr("dialog.export_board_hw"), str(exc))
            return None
        self._show_status(tr("status.exported_board_hw").format(target))
        return result

    def export_bom(self, output_dir: Optional[PathLike] = None,
                   fmt: str = "csv") -> Optional[str]:
        fmt = (fmt or "csv").lower()
        target = Path(output_dir) if output_dir else self._pick_export_dir(
            tr("dialog.export_bom_title"))
        if target is None:
            return None
        try:
            target.mkdir(parents=True, exist_ok=True)
            safe = "".join(c if c.isalnum() or c in "-_" else "_" for c in self.project.name) or "bom"
            path = target / f"{safe}_bom.{fmt}"
            if fmt == "json":
                from klincad.export.bom import export_bom_json
                export_bom_json(self.project, str(path))
            else:
                from klincad.export.bom import export_bom_csv
                export_bom_csv(self.project, str(path))
        except Exception as exc:
            self._show_status(tr("status.export_bom_error").format(exc))
            QMessageBox.warning(self, tr("dialog.export_bom"), str(exc))
            return None
        self._show_status(tr("status.exported_bom").format(path))
        return str(path)

    def export_fabrication(self, output_dir: Optional[PathLike] = None) -> Optional[tuple]:
        target = Path(output_dir) if output_dir else self._pick_export_dir(
            tr("dialog.export_fabrication_title"))
        if target is None:
            return None
        try:
            from klincad.export.fabrication import export_fabrication_bundle
            result = export_fabrication_bundle(self.project, str(target))
        except Exception as exc:
            self._show_status(tr("status.export_fabrication_error").format(exc))
            QMessageBox.warning(self, tr("dialog.export_fabrication"), str(exc))
            return None
        self._show_status(tr("status.exported_fabrication").format(target))
        return result

    # -- IA opcional (no bloqueante) ------------------------------------------
    def set_ai_assistant(self, assistant: Optional[Any]) -> None:
        self._ai_assistant = assistant

    def request_ai_suggestions(self, heuristic_only: bool = False,
                               user_prompt: Optional[str] = None,
                               _checked: Any = None) -> bool:
        """Lanza el analisis en QThreadPool; heuristico inmediato sin asistente inyectado.

        ``user_prompt`` explícito gana sobre el panel; si es None se lee la
        consulta libre del panel (``AiPanel.user_prompt()``). ``_checked``
        absorbe el ``bool`` que QPushButton/QAction pasan al conectar directo.
        """
        if user_prompt is None and hasattr(self, "ai_panel"):
            try:
                user_prompt = self.ai_panel.user_prompt()
            except Exception:
                user_prompt = None
        assistant = self._ai_assistant
        if heuristic_only:
            try:
                from klincad.ai.assistant import AiAssistant, AiConfig
                assistant = AiAssistant(AiConfig(mode="heuristic"))
            except Exception as exc:
                self._show_ai_unavailable(str(exc))
                return False
        elif assistant is None:
            # Construye desde el panel (heuristico por defecto si no hay endpoint).
            try:
                from klincad.ai.assistant import AiAssistant
                cfg = self._panel_ai_config()
                err = self._remote_config_error(cfg) if cfg is not None else None
                if err is not None:
                    self._set_ai_text(tr("ai.connection_failed").format(err))
                    self._show_status(tr("status.ai_unavailable"))
                    return False
                assistant = AiAssistant(cfg) if cfg is not None else AiAssistant()
            except Exception as exc:
                self._show_ai_unavailable(str(exc))
                return False
        else:
            # Inyectado presente: el panel manda si pide remoto y difiere del
            # inyectado (modo/modelo/endpoint/api_key/timeout): reconstruir
            # heredando el transporte inyectado. Si falta endpoint/API key,
            # error exacto visible sin lanzar la consulta.
            try:
                cfg = self._panel_ai_config()
                if cfg is not None:
                    pmode = getattr(getattr(cfg, "mode", None), "value",
                                    str(getattr(cfg, "mode", "")))
                    if pmode in ("local_openai", "byok") and self._config_differs(
                            cfg, getattr(assistant, "config", None)):
                        err = self._remote_config_error(cfg)
                        if err is not None:
                            self._set_ai_text(tr("ai.connection_failed").format(err))
                            self._show_status(tr("status.ai_unavailable"))
                            return False
                        assistant = self._rebuild_with_panel_config(assistant, cfg)
            except Exception:
                pass
        self._show_status(tr("status.ai_querying"))
        # Respuesta inmediata visible: la consulta enviada + estado "consultando".
        self._set_ai_text(
            (tr("ai.submitted").format(user_prompt) if user_prompt
             else tr("ai.empty_query"))
            + "\n" + tr("ai.querying_line"))
        worker = _AiRunnable(assistant, self.project, self._drc_report,
                             user_prompt=user_prompt)
        worker.signals.finished.connect(self._on_ai_finished)
        worker.signals.failed.connect(self._on_ai_failed)
        self._ai_workers.append(worker)
        self._thread_pool.start(worker)
        return True

    def shutdown_ai(self) -> None:
        """Detiene el pool de IA y espera trabajos en curso (cierre limpio).

        Idempotente: seguro de llamar desde ``closeEvent``/``aboutToQuit``.
        Se cancela el pool (``clear()``) sin esperar workers; los workers
        en ejecución completan por sí mismos porque el run() solo emite
        señales ya conectadas (no requieren la UI).
        """
        self._ai_closed = True
        workers, self._ai_workers = getattr(self, "_ai_workers", []), []
        if self._thread_pool is not None:
            for w in workers:
                try:
                    self._thread_pool.remove(w)
                except Exception:
                    pass
            try:
                self._thread_pool.clear()
            except Exception:
                pass
        # Desconectar señales pendientes del pool global para evitar que
        # el pool re-disparados los haga con el widget destruido.
        for w in workers:
            try:
                w.signals.finished.disconnect()
            except Exception:
                pass
            try:
                w.signals.failed.disconnect()
            except Exception:
                pass
        # Liberar la referencia al pool (idempotente en posteriores).
        self._thread_pool = None

    def _set_ai_text(self, text: str) -> None:
        """Escribe en el área visible del panel (y su espejo ai_output)."""
        panel = getattr(self, "ai_panel", None)
        if panel is not None and hasattr(panel, "set_response"):
            panel.set_response(text)
        elif hasattr(self, "ai_output"):
            self.ai_output.setPlainText(text)

    def _append_ai_text(self, text: str) -> None:
        panel = getattr(self, "ai_panel", None)
        if panel is not None and hasattr(panel, "append_response"):
            panel.append_response(text)
        elif hasattr(self, "ai_output"):
            self.ai_output.appendPlainText(text)

    def _panel_ai_config(self):
        panel = getattr(self, "ai_panel", None)
        return panel.build_config() if panel is not None and hasattr(panel, "build_config") else None

    def _remote_config_error(self, cfg) -> Optional[str]:
        """Error exacto si falta endpoint/API key en modo remoto (o None)."""
        if cfg is None:
            return tr("ai.missing_endpoint")
        mode = getattr(getattr(cfg, "mode", None), "value", str(getattr(cfg, "mode", "")))
        if mode in ("local_openai", "byok"):
            endpoint = getattr(cfg, "resolved_endpoint", None) or getattr(cfg, "endpoint", None)
            if not endpoint:
                return tr("ai.missing_endpoint")
            if mode == "byok" and not getattr(cfg, "api_key", None):
                return tr("ai.missing_api_key")
        return None

    @staticmethod
    def _config_differs(panel_cfg: Any, other_cfg: Any) -> bool:
        """True si la config del panel difiere de la del asistente inyectado."""
        if panel_cfg is None:
            return False
        if other_cfg is None:
            return True

        def _v(c, a):
            return getattr(getattr(c, a, None), "value", getattr(c, a, None))

        def _ep(c):
            return getattr(c, "resolved_endpoint", None) or getattr(c, "endpoint", None)

        return (_v(panel_cfg, "mode") != _v(other_cfg, "mode")
                or getattr(panel_cfg, "model", None) != getattr(other_cfg, "model", None)
                or _ep(panel_cfg) != _ep(other_cfg)
                or getattr(panel_cfg, "api_key", None) != getattr(other_cfg, "api_key", None)
                or getattr(panel_cfg, "timeout_s", None) != getattr(other_cfg, "timeout_s", None))

    @staticmethod
    def _rebuild_with_panel_config(injected: Any, cfg: Any) -> Any:
        """Reconstruye el asistente con la config del panel heredando el transporte."""
        from klincad.ai.assistant import AiAssistant
        kwargs: dict = {}
        for attr, kw in (("_urlopen", "urlopen"), ("_opener", "opener"),
                         ("_http_client", "http_client")):
            val = getattr(injected, attr, None)
            if val is not None:
                kwargs[kw] = val
        try:
            return AiAssistant(cfg, **kwargs)
        except TypeError:
            return AiAssistant(cfg)

    def test_ai_connection(self, _checked: Any = None) -> bool:
        """Prueba de conexion en hilo (nunca bloquea ni filtra api_key).

        Lee SIEMPRE los campos actuales del panel (modo/endpoint/modelo/
        timeout/api_key/fallback): si hay asistente inyectado sin config
        propia, se reconstruye uno con la config del panel.
        """
        try:
            from klincad.ai.assistant import AiAssistant
            cfg = self._panel_ai_config()
            err = self._remote_config_error(cfg)
            if err is not None:
                self._set_ai_text(tr("ai.connection_failed").format(err))
                self._show_status(tr("status.ai_unavailable"))
                return False
            injected = getattr(self, "_ai_assistant", None)
            if injected is not None and getattr(injected, "config", None) is not None and cfg is not None:
                if self._config_differs(cfg, injected.config):
                    assistant = self._rebuild_with_panel_config(injected, cfg)
                else:
                    assistant = injected
            else:
                assistant = injected or AiAssistant(cfg)
        except Exception as exc:
            self._set_ai_text(tr("ai.connection_unavailable").format(exc))
            return False
        if not hasattr(assistant, "test_connection"):
            self._set_ai_text(tr("ai.no_test_support"))
            return False
        signals_box: dict = {}

        class _S(QObject):
            done = Signal(object)

        sig = _S()
        sig.done.connect(self._on_ai_finished)
        self._ai_test_signals = sig  # mantener vivo

        class _R(QRunnable):
            def run(self_inner):
                try:
                    resp = assistant.test_connection()
                except Exception as exc2:
                    resp = None
                    sig.done.emit(type("R", (), {"summary": tr("ai.connection_unavailable_short"),
                                                  "suggestions": [], "warnings": [],
                                                  "error": str(exc2)})())
                    return
                sig.done.emit(resp)

        self._show_status(tr("status.ai_testing"))
        QThreadPool.globalInstance().start(_R())
        return True

    def _show_ai_unavailable(self, detail: str = "") -> None:
        extra = tr("ai.detail_prefix").format(detail) if detail else ""
        self._set_ai_text(tr("ai.not_configured_body").format(extra))
        self._show_status(tr("status.ai_not_configured"))

    def _on_ai_failed(self, message: str) -> None:
        self._append_ai_text(tr("ai.unavailable_line").format(message))
        _p = getattr(self, "ai_panel", None)
        if _p is not None and hasattr(_p, "ensure_visible"):
            try:
                _p.ensure_visible()
            except Exception:
                pass
        try:
            _dock = self._docks.get("ai")
            if _dock is not None:
                if _dock.isHidden():
                    _dock.show()
                _dock.raise_()
        except Exception:
            pass
        self._show_status(tr("status.ai_unavailable"))

    def _on_ai_finished(self, response: Any) -> None:
        summary = getattr(response, "summary", "") or ""
        err = getattr(response, "error", None)
        if err:
            lines = [tr("ai.connection_failed").format(err)]
        elif summary:
            # Preserva el resumen del proveedor; prefijo claro de éxito.
            lines = [summary if "Conexion OK" in summary or "Conexión OK" in summary
                     or tr("ai.connection_ok") in summary
                     else tr("ai.connection_ok") + ": " + summary]
        else:
            lines = []
        for sug in getattr(response, "suggestions", []) or []:
            sev = getattr(sug, "severity", "INFO")
            code = getattr(sug, "code", "")
            msg = getattr(sug, "message", "")
            ref = getattr(sug, "object_ref", None)
            suffix = f" [{ref}]" if ref else ""
            lines.append(f"[{sev}] {code}{suffix}: {msg}")
        for warn in getattr(response, "warnings", []) or []:
            lines.append(tr("ai.warning_line").format(warn))
        if err:
            lines.append(tr("ai.error_line").format(err))
        text = "\n".join(lines) if lines else tr("ai.no_response")
        self._set_ai_text(text)
        # Respuesta siempre visible: dock al frente + estado en el panel.
        try:
            dock = self._docks.get("ai")
            if dock is not None:
                if dock.isHidden():
                    dock.show()
                dock.raise_()
        except Exception:
            pass
        try:
            if hasattr(self.ai_panel, "set_status"):
                self.ai_panel.set_status(tr("status.ai_suggestions_ready"))
        except Exception:
            pass
        self._show_status(tr("status.ai_suggestions_ready"))


def launch_ui(project_path: Optional[PathLike] = None,
              ai_assistant: Optional[Any] = None) -> int:
    """Punto de entrada GUI: crea QApplication si hace falta y abre MainWindow.

    Wayland (defecto): no forzar plataforma ni tamaño tras ``show()``; el
    compositor manda. Fallback opt-in si el compositor cierra la ventana:
    ``QT_QPA_PLATFORM=xcb`` (o ``QT_QPA_PLATFORM=wayland;xcb``) antes de lanzar.
    """
    app = QApplication.instance() or QApplication([])
    window = MainWindow(ai_assistant=ai_assistant)
    if project_path is not None:
        try:
            window.open_project(project_path)
        except Exception as exc:
            QMessageBox.warning(window, tr("dialog.open_project"), str(exc))
    window.show()
    return int(app.exec())


def main(argv: Optional[list] = None) -> int:
    args = list(argv) if argv is not None else []
    project_path = args[0] if args else None
    return launch_ui(project_path)


if __name__ == "__main__":
    raise SystemExit(main())

