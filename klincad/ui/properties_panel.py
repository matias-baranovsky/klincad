"""Inspector de propiedades: edita Project/Component sincronizado con el modelo."""
from __future__ import annotations

from typing import Optional

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QComboBox, QDoubleSpinBox, QFormLayout, QGroupBox, QLabel, QLineEdit,
    QVBoxLayout, QWidget,
)

from klincad.core.model import Component, Point2D, Project
from klincad.ui.i18n import tr
from klincad.ui.schematic_editor import normalize_rotation_deg


class PropertiesPanel(QWidget):
    """Muestra/edita nombre/version del proyecto y datos del componente seleccionado."""

    projectChanged = Signal(object)  # Project ya mutado
    componentSelected = Signal(object)  # Optional[Component]

    def _schematic_editor(self):
        return getattr(self.window(), "schematic_editor", None)

    def __init__(self, project: Optional[Project] = None,
                 parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.project: Optional[Project] = project
        self._updating = False

        self.project_name_edit = QLineEdit()
        self.project_version_edit = QLineEdit()
        self.schematic_title_edit = QLineEdit()
        self.component_combo = QComboBox()
        self.component_ref_edit = QLineEdit()
        self.symbol_name_edit = QLineEdit()
        self.component_value_edit = QLineEdit()
        self.footprint_name_edit = QLineEdit()
        self.rotation_spin = QDoubleSpinBox()
        self.rotation_spin.setRange(-3600.0, 3600.0)
        self.rotation_spin.setDecimals(2)
        self.rotation_spin.setSingleStep(1.0)  # fino: 1° por paso (Shift = x10 en Qt)
        self.rotation_spin.setToolTip(tr("props.rotation.tooltip"))
        self.position_x_spin = QDoubleSpinBox()
        self.position_y_spin = QDoubleSpinBox()
        for spin in (self.position_x_spin, self.position_y_spin):
            spin.setRange(-1e6, 1e6)
            spin.setDecimals(3)
            # Paso fino por defecto 0.1 mm (editable: 0.5 / 1.0 según editor).
            spin.setSingleStep(0.1)
            spin.setToolTip(tr("props.position.tooltip"))

        # Etiquetas guardadas: retranslate_ui() solo re-escribe textos.
        self._row_labels = []

        def _row(form, key, widget):
            label = QLabel(tr(key))
            self._row_labels.append((label, key))
            form.addRow(label, widget)

        project_form = QFormLayout()
        project_form.setContentsMargins(6, 6, 6, 6)
        project_form.setSpacing(6)
        _row(project_form, "props.project", self.project_name_edit)
        _row(project_form, "props.version", self.project_version_edit)
        _row(project_form, "props.schematic", self.schematic_title_edit)
        self.project_group = QGroupBox(tr("props.group.project"))
        pg_layout = QVBoxLayout(self.project_group)
        pg_layout.setContentsMargins(4, 4, 4, 4)
        pg_layout.addLayout(project_form)

        component_form = QFormLayout()
        component_form.setContentsMargins(6, 6, 6, 6)
        component_form.setSpacing(6)
        _row(component_form, "props.component", self.component_combo)
        _row(component_form, "props.reference", self.component_ref_edit)
        _row(component_form, "props.symbol", self.symbol_name_edit)
        _row(component_form, "props.value", self.component_value_edit)
        _row(component_form, "props.footprint", self.footprint_name_edit)
        _row(component_form, "props.rotation", self.rotation_spin)
        _row(component_form, "props.position_x", self.position_x_spin)
        _row(component_form, "props.position_y", self.position_y_spin)
        self.component_group = QGroupBox(tr("props.group.component"))
        cg_layout = QVBoxLayout(self.component_group)
        cg_layout.setContentsMargins(4, 4, 4, 4)
        cg_layout.addLayout(component_form)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(8)
        layout.addWidget(self.project_group)
        layout.addWidget(self.component_group)
        layout.addStretch(1)

        for edit in (self.project_name_edit, self.project_version_edit,
                     self.schematic_title_edit):
            edit.editingFinished.connect(self._apply_project_fields)
        for edit in (self.component_ref_edit, self.symbol_name_edit,
                     self.component_value_edit, self.footprint_name_edit):
            edit.editingFinished.connect(self.apply_edits)
        for spin in (self.rotation_spin, self.position_x_spin, self.position_y_spin):
            spin.valueChanged.connect(lambda _v: self.apply_edits())
        self.component_combo.currentIndexChanged.connect(self._on_combo_index_changed)
        if project is not None:
            self.set_project(project)


    def set_project(self, project: Optional[Project]) -> None:
        self.project = project
        self._updating = True
        try:
            self.component_combo.clear()
            if project is None:
                self.project_name_edit.clear()
                self.project_version_edit.clear()
                self.schematic_title_edit.clear()
            else:
                self.project_name_edit.setText(project.name)
                self.project_version_edit.setText(project.version)
                self.schematic_title_edit.setText(project.schematic.title)
                for comp in project.schematic.components:
                    self.component_combo.addItem(comp.ref)
            self._populate_component_fields(self.selected_component())
        finally:
            self._updating = False

    def selected_component(self) -> Optional[Component]:
        if self.project is None:
            return None
        ref = self.component_combo.currentText()
        for comp in self.project.schematic.components:
            if comp.ref == ref:
                return comp
        return None

    def _on_combo_index_changed(self, _index: int) -> None:
        if self._updating:
            return
        comp = self.selected_component()
        self._populate_component_fields(comp)
        self.componentSelected.emit(comp)

    def select_component(self, ref: Optional[str]) -> Optional[Component]:
        prev_ref = self.component_combo.currentText() or None
        # Bloquear la señal del combo: emitimos una sola vez aquí (sin eco).
        was_updating = self._updating
        self._updating = True
        try:
            if ref is None:
                self.component_combo.setCurrentIndex(-1)
            else:
                idx = self.component_combo.findText(ref)
                # Ref inexistente: limpiar (antes devolvía el componente previo).
                self.component_combo.setCurrentIndex(idx)
        finally:
            self._updating = was_updating
        comp = self.selected_component()
        self._populate_component_fields(comp)
        if (comp.ref if comp else None) != prev_ref:
            self.componentSelected.emit(comp)
        return comp

    def refresh_from_model(self) -> None:
        """Reconcilia combo y campos con el modelo (añade/borra refs externas)."""
        if self.project is None:
            return
        # currentText (no selected_component): si la ref fue borrada del modelo,
        # selected_component() ya devuelve None y perderiamos la pista.
        keep = self.component_combo.currentText() or None
        refs_now = [c.ref for c in self.project.schematic.components]
        if keep is not None and keep not in refs_now:
            # Undo/redo de un renombre: el combo aún tiene la ref vieja pero
            # el canvas (ya restaurado) conserva la selección válida.
            _ed = self._schematic_editor()
            _sel = None
            if _ed is not None and hasattr(_ed, "selected_component"):
                try:
                    _sel = _ed.selected_component()
                except Exception:
                    _sel = None
            if _sel is not None and _sel.ref in refs_now:
                keep = _sel.ref
        self._updating = True
        try:
            refs = [c.ref for c in self.project.schematic.components]
            if [self.component_combo.itemText(i)
                    for i in range(self.component_combo.count())] != refs:
                self.component_combo.clear()
                self.component_combo.addItems(refs)
            if keep is not None:
                # -1 si fue borrada: no forzar auto-seleccion al primer item.
                self.component_combo.setCurrentIndex(
                    self.component_combo.findText(keep))
        finally:
            self._updating = False
        self._populate_component_fields(self.selected_component())

    def retranslate_ui(self) -> None:
        """Re-escribe etiquetas/tooltips con el idioma actual (sin tocar datos)."""
        for label, key in getattr(self, "_row_labels", []):
            label.setText(tr(key))
        if hasattr(self, "project_group"):
            self.project_group.setTitle(tr("props.group.project"))
        if hasattr(self, "component_group"):
            self.component_group.setTitle(tr("props.group.component"))
        self.rotation_spin.setToolTip(tr("props.rotation.tooltip"))
        for spin in (self.position_x_spin, self.position_y_spin):
            spin.setToolTip(tr("props.position.tooltip"))

    def clear_component_selection(self) -> None:
        self._populate_component_fields(None)
        self.componentSelected.emit(None)

    def apply_edits(self) -> None:
        """Vuelca widgets al modelo; revierte refs vacias/duplicadas."""
        if self._updating or self.project is None:
            return
        self._apply_project_fields()
        comp = self.selected_component()
        if comp is None:
            return
        new_ref = self.component_ref_edit.text().strip()
        symbol = self.symbol_name_edit.text().strip()
        if not new_ref or not symbol:
            self._populate_component_fields(comp)
            return
        if new_ref != comp.ref and any(
                c.ref == new_ref for c in self.project.schematic.components):
            self._populate_component_fields(comp)
            return
        # Snapshot único antes de mutar (solo si el valor widget difiere).
        _new_pos = Point2D(round(float(self.position_x_spin.value()), 3),
                           round(float(self.position_y_spin.value()), 3))
        _new_rot = normalize_rotation_deg(self.rotation_spin.value())
        _new_fp = self.footprint_name_edit.text().strip() or None
        _changed = (
            new_ref != comp.ref or symbol != comp.symbol_name
            or self.component_value_edit.text().strip() != comp.value
            or _new_fp != comp.footprint_name or _new_rot != comp.rotation_deg
            or _new_pos != comp.position)
        if _changed:
            _ed = self._schematic_editor()
            if _ed is not None and hasattr(_ed, "_push_history"):
                _ed._push_history()
            if new_ref != comp.ref:
                _pe = getattr(self.window(), "pcb_editor", None)
                if _pe is not None and hasattr(_pe, "_push_history"):
                    _pe._push_history()
        old_ref = comp.ref
        comp.ref = new_ref
        if new_ref != old_ref and self.project.board is not None:
            for _fp in self.project.board.footprints:
                if _fp.ref == old_ref:
                    _fp.ref = new_ref
        comp.symbol_name = symbol
        comp.value = self.component_value_edit.text().strip()
        fp = self.footprint_name_edit.text().strip()
        comp.footprint_name = fp or None
        comp.rotation_deg = normalize_rotation_deg(self.rotation_spin.value())
        comp.position = Point2D(round(float(self.position_x_spin.value()), 3),
                                round(float(self.position_y_spin.value()), 3))
        if new_ref != old_ref:
            idx = self.component_combo.findText(old_ref)
            if idx >= 0:
                self._updating = True
                try:
                    self.component_combo.setItemText(idx, new_ref)
                finally:
                    self._updating = False
            try:
                from klincad.ui.schematic_editor import ROLE_REF as _RR
                for _it in self._schematic_editor().scene.items():
                    if _it.data(_RR) == old_ref:
                        _it.setData(_RR, new_ref)
            except Exception:
                pass
        self.projectChanged.emit(self.project)

    def _apply_project_fields(self) -> None:
        if self._updating or self.project is None:
            return
        name = self.project_name_edit.text().strip()
        version = self.project_version_edit.text().strip()
        title = self.schematic_title_edit.text().strip()
        changed = False
        if name and name != self.project.name:
            self.project.name = name
            changed = True
        if version and version != self.project.version:
            self.project.version = version
            changed = True
        if title and title != self.project.schematic.title:
            self.project.schematic.title = title
            changed = True
        if not name:
            self.project_name_edit.setText(self.project.name)
        if changed:
            self.projectChanged.emit(self.project)

    def _populate_component_fields(self, comp: Optional[Component]) -> None:
        self._updating = True
        try:
            if comp is None:
                for w in (self.component_ref_edit, self.symbol_name_edit,
                          self.component_value_edit, self.footprint_name_edit):
                    w.clear()
                self.rotation_spin.setValue(0.0)
                self.position_x_spin.setValue(0.0)
                self.position_y_spin.setValue(0.0)
                return
            self.component_ref_edit.setText(comp.ref)
            self.symbol_name_edit.setText(comp.symbol_name)
            self.component_value_edit.setText(comp.value)
            self.footprint_name_edit.setText(comp.footprint_name or "")
            self.rotation_spin.setValue(normalize_rotation_deg(comp.rotation_deg))
            self.position_x_spin.setValue(float(comp.position.x))
            self.position_y_spin.setValue(float(comp.position.y))
        finally:
            self._updating = False
