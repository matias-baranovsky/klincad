"""Regresiones UI puntuales: marca KlinCAD centrada y rueda en el panel IA.

1. El rótulo ``KlinCAD`` de la esquina superior derecha debe quedar centrado
   verticalmente dentro de la barra de menús (antes quedaba pegado arriba
   porque el corner widget conserva su altura natural menor que la barra).
2. La rueda del mouse debe desplazar todo el panel ``Asistente IA`` con
   fluidez, sin depender de apuntar a un control concreto ni de arrastrar
   la barra de scroll: los controles sin scroll propio no deben "comerse"
   el evento, y los que sí tienen (consulta/respuesta) conservan primero
   su desplazamiento propio hasta su extremo.
"""
from __future__ import annotations

import os
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QPoint, QPointF, Qt  # noqa: E402
from PySide6.QtGui import QWheelEvent  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication(sys.argv)


def _wheel_event(target, dy=-120):
    center = target.rect().center()
    return QWheelEvent(
        QPointF(center), QPointF(target.mapToGlobal(center)),
        QPoint(0, 0), QPoint(0, dy),
        Qt.NoButton, Qt.NoModifier, Qt.ScrollPhase.NoScrollPhase, False,
    )


def _send_wheel(qapp, target, dy=-120):
    event = _wheel_event(target, dy)
    QApplication.sendEvent(target, event)
    qapp.processEvents()
    return event


# --- 1. Marca KlinCAD centrada verticalmente ---------------------------------

def test_brand_label_vertically_centered_in_menu_bar(qapp):
    from klincad.ui.main_window import MainWindow

    win = MainWindow()
    win.resize(1100, 700)
    win.show()
    qapp.processEvents()
    try:
        label = win.brand_label
        bar = win.menuBar()
        # Sin cambios de texto ni de identidad visual.
        assert label.text() == "KlinCAD"
        assert label.objectName() == "BrandMark"
        assert bar.cornerWidget(Qt.TopRightCorner) is label
        # Alineación vertical centrada (y a la derecha, como antes).
        assert label.alignment() & Qt.AlignVCenter
        assert label.alignment() & Qt.AlignRight
        # Centrado real: el centro del rótulo coincide con el de la barra
        # (antes el rótulo, de 18px en una barra de 26px, quedaba arriba).
        assert label.height() >= bar.height() - 1
        label_center = label.pos().y() + label.height() / 2.0
        bar_center = bar.height() / 2.0
        assert abs(label_center - bar_center) <= 1.0
    finally:
        win.close()
        qapp.processEvents()



# --- 2. Rueda sobre todo el panel Asistente IA --------------------------------

def _reset_wheel_bars(panel, qapp, outer=0):
    panel.scroll_area.verticalScrollBar().setValue(outer)
    panel.response_edit.verticalScrollBar().setValue(0)
    panel.prompt_edit.verticalScrollBar().setValue(0)
    qapp.processEvents()


def test_ai_panel_wheel_scrolls_over_controls_without_own_scroll(qapp):
    from klincad.ui.ai_panel import AiPanel

    panel = AiPanel()
    panel.resize(420, 250)  # dock bajo: el contenido excede el viewport
    panel.show()
    qapp.processEvents()
    try:
        outer = panel.scroll_area.verticalScrollBar()
        assert outer.maximum() > outer.minimum()
        targets = [
            panel.scroll_area.viewport(),
            panel.endpoint_edit,
            panel.model_edit,
            panel.timeout_spin,
            panel.mode_combo,
            panel.api_key_edit,
            panel.fallback_check,
            panel.prompt_edit,
            panel.response_edit,
            panel._scroll_inner,
            panel.config_group,
            panel.query_group,
            panel.response_group,
            panel.status_label,
            panel,
        ]
        primary = (panel.heuristic_button if panel.heuristic_button.isVisible()
                   else panel.run_button)
        targets.append(primary)
        for target in targets:
            _reset_wheel_bars(panel, qapp, outer=0)
            event = _send_wheel(qapp, target, dy=-120)
            assert event.isAccepted(), type(target).__name__
            assert outer.value() > 0, (
                f"la rueda sobre {type(target).__name__} no desplazó el panel")
        # Rueda hacia arriba sobre un campo de texto: sube el panel.
        _reset_wheel_bars(panel, qapp, outer=120)
        _send_wheel(qapp, panel.endpoint_edit, dy=120)
        assert outer.value() < 120
        # Saturación en ambos extremos sin error ni valores fuera de rango.
        _reset_wheel_bars(panel, qapp, outer=outer.maximum())
        _send_wheel(qapp, panel.endpoint_edit, dy=-120)
        assert outer.value() == outer.maximum()
        _reset_wheel_bars(panel, qapp, outer=0)
        _send_wheel(qapp, panel.endpoint_edit, dy=120)
        assert outer.value() == 0
    finally:
        panel.close()


def test_ai_panel_wheel_chains_after_own_scroll_extreme(qapp):
    from klincad.ui.ai_panel import AiPanel

    panel = AiPanel()
    panel.resize(420, 250)
    panel.show()
    qapp.processEvents()
    try:
        outer = panel.scroll_area.verticalScrollBar()
        panel.response_edit.setPlainText(
            "\n".join(f"línea {i} de respuesta" for i in range(120)))
        panel.prompt_edit.setPlainText(
            "\n".join(f"consulta {i}" for i in range(120)))
        qapp.processEvents()
        resp_bar = panel.response_edit.verticalScrollBar()
        prompt_bar = panel.prompt_edit.verticalScrollBar()
        assert resp_bar.maximum() > 0
        assert prompt_bar.maximum() > 0
        # Con margen propio, la rueda desplaza primero el área misma.
        _reset_wheel_bars(panel, qapp, outer=0)
        _send_wheel(qapp, panel.response_edit.viewport(), dy=-120)
        assert resp_bar.value() > 0
        assert outer.value() == 0
        _send_wheel(qapp, panel.prompt_edit.viewport(), dy=-120)
        assert prompt_bar.value() > 0
        assert outer.value() == 0
        # Sobre la barra propia ocurre lo mismo (no la roba el panel).
        _reset_wheel_bars(panel, qapp, outer=0)
        _send_wheel(qapp, resp_bar, dy=-120)
        assert resp_bar.value() > 0
        assert outer.value() == 0
        # En el extremo propio, la rueda sigue desplazando el panel.
        resp_bar.setValue(resp_bar.maximum())
        qapp.processEvents()
        _send_wheel(qapp, panel.response_edit.viewport(), dy=-120)
        assert resp_bar.value() == resp_bar.maximum()
        assert outer.value() > 0
        # Con el panel desplazado, la rueda hacia arriba vuelve primero
        # al área propia (respuesta) y no al panel.
        outer_before = outer.value()
        _send_wheel(qapp, panel.response_edit.viewport(), dy=120)
        assert resp_bar.value() < resp_bar.maximum()
        assert outer.value() == outer_before
    finally:
        panel.close()
        qapp.processEvents()

        qapp.processEvents()
