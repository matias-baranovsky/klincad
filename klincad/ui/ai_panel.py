"""Panel Asistente IA: consulta libre + heurístico o remoto (local_openai/byok).

La API key vive solo en memoria del widget (EchoMode.Password); nunca se
guarda en el JSON del proyecto ni se loguea. La corrida remota es no
bloqueante vía QThreadPool (la dispara MainWindow). El texto libre se
envía como `user_prompt` en heuristic/local_openai/byok sin mutar el modelo.
"""
from __future__ import annotations

import weakref
from typing import Optional

from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QKeyEvent, QWheelEvent
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QCheckBox, QComboBox, QDoubleSpinBox,
    QFormLayout, QGroupBox, QHBoxLayout, QLabel, QLineEdit, QPlainTextEdit,
    QPushButton, QScrollArea, QScrollBar, QVBoxLayout, QWidget,
)

from klincad.ui.i18n import tr

try:
    from klincad.ai.assistant import AiConfig, AiMode, normalize_endpoint
except Exception:  # pragma: no cover
    AiConfig = None  # type: ignore
    AiMode = None  # type: ignore
    normalize_endpoint = lambda v: (v.strip() or None) if isinstance(v, str) else None  # type: ignore

AI_MODES = ("heuristic", "local_openai", "byok")


class _PromptEdit(QPlainTextEdit):
    """Prompt multilínea: Ctrl+Enter envía (vía callback), Enter inserta salto."""

    def __init__(self, on_submit=None, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._on_submit = on_submit
        self.retranslate_ui()
        self.setMinimumHeight(64)
        self.setMaximumHeight(96)

    def retranslate_ui(self) -> None:
        self.setPlaceholderText(tr("ai.prompt.placeholder"))
        self.setToolTip(tr("ai.prompt.tooltip"))

    def keyPressEvent(self, event: QKeyEvent) -> None:  # type: ignore[override]
        if (event.key() in (Qt.Key_Return, Qt.Key_Enter)
                and event.modifiers() & Qt.ControlModifier):
            if self._on_submit is not None:
                self._on_submit()
            event.accept()
            return
        super().keyPressEvent(event)

    def wheelEvent(self, event: QWheelEvent) -> None:  # type: ignore[override]
        panel = _ancestor_ai_panel(self)
        if panel is not None and panel._apply_panel_wheel(self, event):
            event.accept()
            return
        super().wheelEvent(event)


class _ResponseEdit(QPlainTextEdit):
    """Salida IA de solo lectura: la rueda se deriva al scroll del panel.

    Mismo comportamiento que ``QPlainTextEdit`` salvo ``wheelEvent``: si el
    área puede desplazarse en la dirección de la rueda lo hace ella;
    en caso contrario el panel ``AiPanel`` desplaza su ``QScrollArea``.
    """

    def wheelEvent(self, event: QWheelEvent) -> None:  # type: ignore[override]
        panel = _ancestor_ai_panel(self)
        if panel is not None and panel._apply_panel_wheel(self, event):
            event.accept()
            return
        super().wheelEvent(event)


def _ancestor_ai_panel(widget: Optional[QWidget]):
    """Devuelve el ``AiPanel`` ancestro de ``widget`` o ``None``."""
    parent = widget.parentWidget() if widget is not None else None
    while parent is not None:
        if isinstance(parent, AiPanel):
            return parent
        parent = parent.parentWidget()
    return None


class AiPanel(QWidget):
    """Configuración + salida del asistente IA (sin persistir secretos)."""

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.mode_combo = QComboBox()
        self.mode_combo.addItems(list(AI_MODES))
        self.mode_combo.setToolTip(tr("ai.mode.tooltip"))
        self.endpoint_edit = QLineEdit()
        self.endpoint_edit.setPlaceholderText("http://127.0.0.1:11434/v1")
        self.endpoint_edit.setToolTip(tr("ai.endpoint.tooltip"))
        self.model_edit = QLineEdit()
        self.model_edit.setPlaceholderText("llama3.1 / gpt-4o-mini")
        self.model_edit.setToolTip(tr("ai.model.tooltip"))
        self.timeout_spin = QDoubleSpinBox()
        self.timeout_spin.setRange(0.5, 300.0)
        self.timeout_spin.setValue(10.0)
        self.timeout_spin.setDecimals(1)
        self.timeout_spin.setToolTip(tr("ai.timeout.tooltip"))
        self.api_key_edit = QLineEdit()
        self.api_key_edit.setEchoMode(QLineEdit.Password)
        self.api_key_edit.setPlaceholderText(tr("ai.api_key.placeholder"))
        self.api_key_edit.setToolTip(tr("ai.api_key.tooltip"))
        self.fallback_check = QCheckBox(tr("ai.fallback"))
        self.prompt_edit = _PromptEdit(on_submit=self._submit_prompt)
        # Un único botón principal visible según el modo; los tres atributos se
        # conservan (tests y MainWindow) pero solo uno ocupa la barra a la vez.
        # En modo heurístico el principal ES el heurístico (mismo atributo).
        self.run_button = QPushButton(tr("ai.run_button"))
        self.run_button.setObjectName("AiPrimary")
        self.run_button.setToolTip(tr("ai.run_button.tooltip"))
        self.heuristic_button = QPushButton(tr("ai.heuristic_button"))
        self.heuristic_button.setObjectName("AiPrimary")
        self.heuristic_button.setToolTip(tr("ai.heuristic_button.tooltip"))
        self.test_button = QPushButton(tr("ai.test_button"))
        self.test_button.setToolTip(tr("ai.test_button.tooltip"))
        self.status_label = QLabel(tr("ai.status.default"))
        self.status_label.setObjectName("MutedHint")
        self.action_hint_label = QLabel(tr("ai.action_hint.heuristic"))
        self.action_hint_label.setObjectName("MutedHint")
        self.action_hint_label.setWordWrap(True)
        self.mode_combo.currentTextChanged.connect(self._on_mode_changed)

        self._row_labels = []

        def _row(form, key, widget):
            label = QLabel(tr(key))
            self._row_labels.append((label, key))
            form.addRow(label, widget)

        config_form = QFormLayout()
        config_form.setContentsMargins(6, 6, 6, 6)
        config_form.setSpacing(6)
        _row(config_form, "ai.field.mode", self.mode_combo)
        _row(config_form, "ai.field.endpoint", self.endpoint_edit)
        _row(config_form, "ai.field.model", self.model_edit)
        _row(config_form, "ai.field.timeout", self.timeout_spin)
        _row(config_form, "ai.field.api_key", self.api_key_edit)
        config_form.addRow("", self.fallback_check)
        self.config_group = QGroupBox(tr("ai.config.title"))
        cg = QVBoxLayout(self.config_group)
        cg.setContentsMargins(4, 4, 4, 4)
        cg.addLayout(config_form)

        self.query_group = QGroupBox(tr("ai.query.title"))
        qg = QVBoxLayout(self.query_group)
        qg.setContentsMargins(8, 8, 8, 8)
        qg.setSpacing(6)
        qg.addWidget(self.prompt_edit)
        qg.addWidget(self.action_hint_label)

        # Área de respuesta visible y scrollable dentro del propio panel:
        # MainWindow escribe aquí (y mantiene ai_output como espejo).
        self.response_group = QGroupBox(tr("ai.response.title"))
        rg = QVBoxLayout(self.response_group)
        rg.setContentsMargins(8, 8, 8, 8)
        rg.setSpacing(6)
        self.response_edit = _ResponseEdit()
        self.response_edit.setReadOnly(True)
        self.response_edit.setMinimumHeight(150)
        self.response_edit.setLineWrapMode(QPlainTextEdit.LineWrapMode.WidgetWidth)
        self.response_edit.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.response_edit.setPlaceholderText(tr("ai.response.placeholder"))
        self.response_edit.setToolTip(tr("ai.response.tooltip"))
        rg.addWidget(self.response_edit)
        # Alias de conveniencia para tests/consistencia.
        self.output_edit = self.response_edit
        self.ai_output = self.response_edit

        # Scroll externo del panel: con el dock bajo chico, Configuración y
        # Consulta no deben empujar Respuesta fuera de pantalla sin scroll.
        self.scroll_area = QScrollArea()
        self.scroll_area.setWidgetResizable(True)
        self.scroll_area.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.scroll_area.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        _inner = QWidget()
        _inner.setLayout(QVBoxLayout())
        _inner.layout().setContentsMargins(0, 0, 0, 0)
        _inner.layout().setSpacing(8)
        self.scroll_area.setWidget(_inner)
        self._scroll_inner = _inner

        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(8)
        row.addWidget(self.run_button, 1)
        row.addWidget(self.heuristic_button, 1)
        row.addWidget(self.test_button)
        inner = self._scroll_inner.layout()
        inner.addWidget(self.config_group)
        inner.addWidget(self.query_group)
        inner.addLayout(row)
        inner.addWidget(self.status_label)
        inner.addWidget(self.response_group, 1)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self.scroll_area, 1)
        # La rueda debe desplazar el panel estemos donde estemos: el filtro
        # captura el evento antes de que lo consuman controles sin scroll
        # propio (campos, combos, spines), que lo aceptaban sin mover nada.
        self._wheel_filter_targets: weakref.WeakSet = weakref.WeakSet()
        self.installEventFilter(self)
        self._install_wheel_filter()
        self._on_mode_changed(self.mode_combo.currentText())

    def _install_wheel_filter(self) -> None:
        """Instala el filtro de rueda en descendientes aún no cubiertos."""
        for _child in self.findChildren(QWidget):
            if _child not in self._wheel_filter_targets:
                _child.installEventFilter(self)
                self._wheel_filter_targets.add(_child)

    # -- desplazamiento con la rueda en todo el panel -------------------------

    def eventFilter(self, watched, event) -> bool:  # type: ignore[override]
        if event.type() == QEvent.Wheel and isinstance(event, QWheelEvent):
            # El despliegue abierto del combo conserva su rueda de selección.
            if isinstance(watched.parentWidget(), QAbstractItemView):
                return False
            if isinstance(watched, QScrollBar):
                # Sobre una barra, Qt ya desplaza la barra que corresponda:
                # la externa mueve el panel; una propia (consulta/respuesta)
                # se deja pasar mientras pueda y solo deriva al panel en su
                # extremo (si no, interceptarla robaría el scroll propio).
                if watched is self.scroll_area.verticalScrollBar():
                    return False
                if self._scrollable_bar_for(watched.parentWidget()) is watched:
                    return self._apply_panel_wheel(watched.parentWidget(), event)
                return False
            if self._apply_panel_wheel(watched, event):  # type: ignore[arg-type]
                return True
        return super().eventFilter(watched, event)

    def wheelEvent(self, event: QWheelEvent) -> None:  # type: ignore[override]
        if self._apply_panel_wheel(self, event):
            event.accept()
            return
        super().wheelEvent(event)

    def _apply_panel_wheel(self, source, event: QWheelEvent) -> bool:
        """Desplaza el scroll del panel según la rueda sobre ``source``.

        Encadenado: el control con scroll propio (consulta/respuesta) se
        desplaza primero mientras pueda en esa dirección; si no, o si el
        control no tiene scroll vertical, se desplaza el ``QScrollArea``
        externo. Devuelve ``True`` si alguien se movió (evento consumido).
        """
        bar = self.scroll_area.verticalScrollBar()
        if bar.maximum() <= bar.minimum():
            return False
        dy = event.angleDelta().y()
        if dy == 0:
            dy = -event.pixelDelta().y()
        if dy == 0:
            return False
        own_bar = self._scrollable_bar_for(source)
        if own_bar is not None and own_bar.maximum() > own_bar.minimum():
            if dy < 0 and own_bar.value() < own_bar.maximum():
                return False  # rueda hacia abajo: aún puede dentro del área
            if dy > 0 and own_bar.value() > own_bar.minimum():
                return False  # rueda hacia arriba: aún puede dentro del área
        step = bar.singleStep()
        lines = QApplication.wheelScrollLines()
        if lines > 0:
            step *= lines
        delta = -step * dy / 120.0
        new_value = max(bar.minimum(), min(bar.maximum(), bar.value() + delta))
        if new_value == bar.value():
            return False
        bar.setValue(new_value)
        return True

    @staticmethod
    def _scrollable_bar_for(source) -> Optional[QScrollBar]:
        """Barra vertical propia del control bajo la rueda, si la tiene."""
        widget = source if isinstance(source, QWidget) else None
        while widget is not None:
            if isinstance(widget, (QPlainTextEdit,)):
                return widget.verticalScrollBar()
            if isinstance(widget, QScrollBar):
                return None  # sobre la propia barra de scroll del panel
            widget = widget.parentWidget()
        return None

    def showEvent(self, event) -> None:  # type: ignore[override]
        super().showEvent(event)
        # Controles creados/visibles tras el __init__ quedan cubiertos igual.
        self._install_wheel_filter()

    def _submit_prompt(self) -> None:
        """Ctrl+Enter en la consulta: click en el botón principal del modo."""
        if self.mode() == "heuristic":
            self.heuristic_button.click()
        else:
            self.run_button.click()

    def user_prompt(self) -> Optional[str]:
        """Consulta libre normalizada (strip; vacío -> None)."""
        try:
            text = self.prompt_edit.toPlainText().strip()
        except Exception:
            return None
        return text or None

    def set_user_prompt(self, text: str) -> None:
        self.prompt_edit.setPlainText(text or "")

    def _on_mode_changed(self, mode: str) -> None:
        remote = mode in ("local_openai", "byok")
        self.endpoint_edit.setEnabled(remote)
        self.model_edit.setEnabled(remote)
        self.api_key_edit.setEnabled(mode == "byok")
        # Botón principal único visible: heurístico si heuristic, run si remoto.
        # El otro queda oculto pero el atributo/conexión se conservan.
        self.heuristic_button.setVisible(mode == "heuristic")
        self.run_button.setVisible(remote)
        self.test_button.setVisible(remote)
        hints = {
            "heuristic": tr("ai.status.heuristic"),
            "local_openai": tr("ai.status.local"),
            "byok": tr("ai.status.byok"),
        }
        self.status_label.setText(hints.get(mode, tr("ai.status.default")))
        if hasattr(self, "action_hint_label"):
            self.action_hint_label.setText(
                tr("ai.action_hint.heuristic" if not remote else "ai.action_hint.run"))

    def mode(self) -> str:
        return self.mode_combo.currentText()

    def build_config(self):
        """Devuelve AiConfig tipado (api_key solo en memoria) o None si no hay klincad.ai."""
        if AiConfig is None:
            return None
        endpoint = normalize_endpoint(self.endpoint_edit.text())
        model = self.model_edit.text().strip() or None
        api_key = self.api_key_edit.text().strip() or None
        try:
            return AiConfig(
                mode=self.mode_combo.currentText(),
                endpoint=endpoint, base_url=endpoint, model=model,
                timeout_s=float(self.timeout_spin.value()),
                api_key=api_key,
                fallback_to_heuristic=bool(self.fallback_check.isChecked()))
        except Exception:
            return None

    def set_status(self, text: str) -> None:
        self.status_label.setText(text)

    def ensure_visible(self) -> None:
        """Trae el área de respuesta al frente (dock padre visible)."""
        w = self.response_edit
        try:
            w.setVisible(True)
            w.ensureCursorVisible()
            area = getattr(self, "scroll_area", None)
            if area is not None:
                try:
                    area.ensureWidgetVisible(w, 8, 8)
                    area.verticalScrollBar().setValue(
                        area.verticalScrollBar().maximum())
                except Exception:
                    pass
            parent = w.parentWidget()
            while parent is not None:
                if hasattr(parent, "show"):
                    parent.show()
                parent = parent.parentWidget()
        except Exception:
            pass

    def set_response(self, text: str) -> None:
        """Muestra la respuesta/salida de la consulta en el área visible."""
        self.response_edit.setPlainText(text)
        self.response_edit.setPlaceholderText(tr("ai.response.placeholder"))
        self.ensure_visible()
        # La respuesta nueva siempre queda a la vista (scroll al inicio).
        try:
            self.response_edit.verticalScrollBar().setValue(0)
            self.response_edit.horizontalScrollBar().setValue(0)
        except Exception:
            pass

    def append_response(self, text: str) -> None:
        if text:
            self.response_edit.appendPlainText(text)

    def clear_response(self) -> None:
        self.response_edit.clear()

    def response_text(self) -> str:
        return self.response_edit.toPlainText()

    def retranslate_ui(self) -> None:
        """Re-aplica el idioma actual sin tocar valores ni la consulta."""
        self.mode_combo.setToolTip(tr("ai.mode.tooltip"))
        self.endpoint_edit.setToolTip(tr("ai.endpoint.tooltip"))
        self.model_edit.setToolTip(tr("ai.model.tooltip"))
        self.timeout_spin.setToolTip(tr("ai.timeout.tooltip"))
        self.api_key_edit.setPlaceholderText(tr("ai.api_key.placeholder"))
        self.api_key_edit.setToolTip(tr("ai.api_key.tooltip"))
        self.fallback_check.setText(tr("ai.fallback"))
        self.run_button.setText(tr("ai.run_button"))
        self.run_button.setToolTip(tr("ai.run_button.tooltip"))
        self.heuristic_button.setText(tr("ai.heuristic_button"))
        self.heuristic_button.setToolTip(tr("ai.heuristic_button.tooltip"))
        self.test_button.setText(tr("ai.test_button"))
        self.test_button.setToolTip(tr("ai.test_button.tooltip"))
        self.prompt_edit.retranslate_ui()
        for label, key in getattr(self, "_row_labels", []):
            label.setText(tr(key))
        if hasattr(self, "config_group"):
            self.config_group.setTitle(tr("ai.config.title"))
        if hasattr(self, "query_group"):
            self.query_group.setTitle(tr("ai.query.title"))
        if hasattr(self, "response_group"):
            self.response_group.setTitle(tr("ai.response.title"))
            self.response_edit.setToolTip(tr("ai.response.tooltip"))
            if not self.response_edit.toPlainText():
                self.response_edit.setPlaceholderText(tr("ai.response.placeholder"))
        self._on_mode_changed(self.mode_combo.currentText())
