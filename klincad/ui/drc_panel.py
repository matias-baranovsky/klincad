"""Panel de resultados DRC: tabla ordenada por severidad y re-ejecucion."""
from __future__ import annotations

from typing import List, Optional, Sequence

from PySide6.QtCore import Signal
from PySide6.QtGui import QBrush, QColor
from PySide6.QtWidgets import (
    QHBoxLayout, QHeaderView, QLabel, QPushButton, QTableWidget,
    QTableWidgetItem, QVBoxLayout, QWidget,
)

from klincad.drc.engine import DrcFinding, DrcReport
from klincad.ui.i18n import tr
from klincad.ui.theme import COLORS

_HEADERS = ("Severidad", "Código", "Mensaje", "Referencia", "Ubicación", "Net")
HEADER_KEYS = (
    "drc.header.severity", "drc.header.code", "drc.header.message",
    "drc.header.reference", "drc.header.location", "drc.header.net",
)
_SEVERITY_RANK = {"ERROR": 0, "WARNING": 1, "INFO": 2}
# Fondos oscuros con texto claro (tema fusionado); la severidad técnica
# (ERROR/WARNING/INFO) no se traduce.
_SEVERITY_COLORS = {
    "ERROR": QColor(COLORS["danger_bg"]),
    "WARNING": QColor(COLORS["warning_bg"]),
    "INFO": QColor(COLORS["info_bg"]),
}
_SEVERITY_FG = {
    "ERROR": QColor(COLORS["danger"]),
    "WARNING": QColor(COLORS["amber"]),
    "INFO": QColor(COLORS["text"]),
}


def severity_text(finding: DrcFinding) -> str:
    """`run_drc` mezcla DrcSeverity/NetlistIssueSeverity: normaliza por .value."""
    sev = getattr(finding.severity, "value", finding.severity)
    return str(sev).strip().upper() or "INFO"


def location_text(finding: DrcFinding) -> str:
    loc = finding.location
    if loc is None:
        return ""
    return f"({loc.x:.2f}, {loc.y:.2f})"


def sorted_findings(findings: Sequence[DrcFinding]) -> List[DrcFinding]:
    return sorted(
        findings,
        key=lambda f: (_SEVERITY_RANK.get(severity_text(f), 3), f.code, f.message),
    )


class DrcPanel(QWidget):
    """Lista los DrcFinding y emite findingSelected / rerunRequested."""

    findingSelected = Signal(object)  # Optional[DrcFinding]
    rerunRequested = Signal()

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._report: Optional[DrcReport] = None
        self._findings: List[DrcFinding] = []
        self._updating = False

        self.summary_label = QLabel(tr("drc.summary.none"))
        self.table = QTableWidget(0, len(_HEADERS))
        self.table.setAlternatingRowColors(True)
        self.table.setHorizontalHeaderLabels([tr(k) for k in HEADER_KEYS])
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        self.table.setSelectionMode(QTableWidget.SingleSelection)
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setSectionResizeMode(
            2, QHeaderView.Stretch)
        self.table.itemSelectionChanged.connect(self._emit_selection)
        # Clic en cualquier fila (incluso la ya seleccionada): re-emitir
        # para que el marcador DRC se centre/mueva a ese hallazgo.
        self.table.cellClicked.connect(self._on_cell_clicked)

        self.rerun_button = QPushButton(tr("drc.rerun"))
        self.rerun_button.clicked.connect(self.rerunRequested.emit)

        top = QHBoxLayout()
        top.setContentsMargins(6, 4, 6, 4)
        top.setSpacing(8)
        top.addWidget(self.summary_label, 1)
        top.addWidget(self.rerun_button)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(6)
        layout.addLayout(top)
        layout.addWidget(self.table)

    @property
    def report(self) -> Optional[DrcReport]:
        return self._report

    @property
    def findings(self) -> List[DrcFinding]:
        return list(self._findings)

    def show_report(self, report: DrcReport) -> None:
        self._report = report
        rows = sorted_findings(report.findings)
        self._findings = rows
        # Sin señales durante el repoblado: setRowCount/setItem disparan
        # itemSelectionChanged con filas en transición (acceso inseguro).
        self._updating = True
        try:
            self.table.setRowCount(len(rows))
            for row, finding in enumerate(rows):
                sev = severity_text(finding)
                values = [sev, finding.code, finding.message,
                          finding.object_ref or finding.target or "",
                          location_text(finding), finding.net_name or ""]
                for col, value in enumerate(values):
                    item = QTableWidgetItem(value)
                    if col == 0:
                        item.setBackground(QBrush(_SEVERITY_COLORS.get(sev, QColor())))
                        item.setForeground(QBrush(_SEVERITY_FG.get(sev, QColor())))
                    self.table.setItem(row, col, item)
            self._update_summary()
        finally:
            self._updating = False

    def _update_summary(self) -> None:
        if not self._findings and self._report is None:
            self.summary_label.setText(tr("drc.summary.none"))
            return
        rows = self._findings
        errors = sum(1 for f in rows if severity_text(f) == "ERROR")
        warnings = sum(1 for f in rows if severity_text(f) == "WARNING")
        self.summary_label.setText(
            tr("drc.summary.counts").format(len(rows), errors, warnings))

    def clear(self) -> None:
        self._report = None
        self._findings = []
        self._updating = True
        try:
            self.table.clearSelection()
            self.table.setRowCount(0)
            self.summary_label.setText(tr("drc.summary.none"))
        finally:
            self._updating = False

    def selected_finding(self) -> Optional[DrcFinding]:
        try:
            model = self.table.selectionModel()
            rows = model.selectedRows() if model is not None else []
        except RuntimeError:
            return None
        if not rows or not self._findings:
            return None
        row = rows[0].row()
        return self._findings[row] if 0 <= row < len(self._findings) else None

    def _on_cell_clicked(self, row: int, _col: int) -> None:
        if getattr(self, "_updating", False):
            return
        f = self._findings[row] if 0 <= row < len(self._findings) else None
        self.findingSelected.emit(f)

    def _emit_selection(self) -> None:
        if getattr(self, "_updating", False):
            return
        self.findingSelected.emit(self.selected_finding())

    def retranslate_ui(self) -> None:
        """Re-aplica el idioma actual a encabezados, resumen y botón."""
        self.table.setHorizontalHeaderLabels([tr(k) for k in HEADER_KEYS])
        self.rerun_button.setText(tr("drc.rerun"))
        self._update_summary()
