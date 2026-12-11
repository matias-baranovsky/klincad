"""Tema visual fusionado KlinCAD + MB (QSS ligera, PySide6).

Identidad: fondo azul-noche profundo y acentos violeta/magenta/ámbar de
KlinCAD combinados con superficies oscuras limpias y verde
esmeralda/lima de MB para estados correctos/activos/confirmados.

Solo estilos: sin efectos pesados ni repintados innecesarios. Los
colores de canvas (símbolos, cables, pistas, vías, zonas, grilla) se
exponen como constantes para mantener contraste sobre el fondo oscuro.
Este módulo vive en ``klincad.ui`` y nunca se importa desde el núcleo.
"""
from __future__ import annotations

from typing import Optional

__all__ = [
    "application_stylesheet", "apply_theme",
    "COLORS", "CANVAS_COLORS",
]

# Paleta fusionada (hex). Centralizada: widgets y QSS comparten fuente.
COLORS = {
    "night_bg": "#0B1220",       # azul-noche profundo (KlinCAD)
    "night_surface": "#0E1626",  # superficie principal oscura (MB)
    "panel": "#131E33",          # paneles / docks
    "panel_alt": "#182740",      # filas alternas / hover suave
    "border": "#2A3A5C",         # bordes sobrios
    "border_strong": "#3B517A",
    "text": "#E6EDF7",           # texto principal alto contraste
    "text_dim": "#9FB0C9",       # texto secundario
    "text_muted": "#6E82A3",     # placeholders / deshabilitado
    "violet": "#8B7CFF",         # acento KlinCAD
    "magenta": "#E04DFF",        # acento KlinCAD (uso puntual)
    "amber": "#F5B544",          # acento KlinCAD (advertencias cálidas)
    "emerald": "#2ED3A3",        # activo/correcto (MB)
    "emerald_dark": "#0F3D33",
    "lime": "#A6E22E",           # confirmado (MB, puntual)
    "danger": "#FF6B7A",
    "danger_bg": "#3A1620",
    "warning_bg": "#3A2C10",
    "info_bg": "#14283F",
}

# Colores de canvas: pensados sobre fondo azul-noche, alto contraste.
CANVAS_COLORS = {
    "background": COLORS["night_bg"],
    "grid_minor": "#1C2A44",
    "grid_major": "#2E4470",
    "schematic_wire": "#5BB0FF",
    "schematic_wire_preview": "#5BB0FF",
    "schematic_ink": "#E6EDF7",
    "schematic_pin": "#FF8A9B",
    "schematic_pin_dot": "#FF5C74",
    "schematic_selected": COLORS["emerald"],
    "schematic_highlight": COLORS["danger"],
    "schematic_body_fill": "#22365E",
    "net_label": COLORS["violet"],
    "pcb_f_cu": COLORS["emerald"],
    "pcb_b_cu": COLORS["amber"],
    "pcb_via": COLORS["violet"],
    "pcb_via_fill": "#8B7CFF",
    "pcb_zone_f": "#2ED3A3",
    "pcb_zone_b": "#5BB0FF",
    "pcb_pad": "#F5B544",
    "pcb_pad_edge": "#B57E1E",
    "pcb_drill": "#E6EDF7",
    "pcb_outline": "#E6EDF7",
    "pcb_board_fill": "#101A2E",
    "pcb_fp_top": COLORS["emerald"],
    "pcb_fp_bottom": "#5BB0FF",
    "pcb_highlight": COLORS["danger"],
}


def _qss() -> str:
    c = COLORS
    return f"""
QMainWindow, QWidget {{ background-color: {c['night_surface']}; color: {c['text']}; }}
QMenuBar {{ background-color: {c['night_bg']}; color: {c['text']}; border-bottom: 1px solid {c['border']}; spacing: 4px; }}
QMenuBar::item {{ background: transparent; padding: 6px 10px; border-radius: 4px; }}
QMenuBar::item:selected {{ background-color: {c['panel_alt']}; color: {c['emerald']}; }}
QMenu {{ background-color: {c['panel']}; color: {c['text']}; border: 1px solid {c['border']}; padding: 4px; }}
QMenu::item {{ padding: 6px 22px 6px 12px; border-radius: 4px; }}
QMenu::item:selected {{ background-color: {c['emerald_dark']}; color: {c['emerald']}; }}
QMenu::separator {{ height: 1px; background: {c['border']}; margin: 5px 8px; }}
QToolBar {{ background-color: {c['night_bg']}; border-bottom: 1px solid {c['border']}; spacing: 4px; padding: 4px 6px; }}
QToolButton {{ background-color: transparent; color: {c['text']}; border: 1px solid transparent; border-radius: 5px; padding: 5px 8px; }}
QToolButton:hover {{ background-color: {c['panel_alt']}; border-color: {c['border']}; }}
QToolButton:pressed, QToolButton:checked {{ background-color: {c['emerald_dark']}; color: {c['emerald']}; border-color: {c['emerald']}; }}
QDockWidget {{ color: {c['text']}; }}
QDockWidget::title {{ background-color: {c['night_bg']}; padding: 6px 8px; border-bottom: 1px solid {c['border']}; text-align: left; }}
QDockWidget::title:hover {{ background-color: {c['panel']}; }}
QTabWidget::pane {{ border: 1px solid {c['border']}; background-color: {c['night_bg']}; top: -1px; }}
QTabBar::tab {{ background-color: {c['panel']}; color: {c['text_dim']}; border: 1px solid {c['border']}; border-bottom: none; padding: 7px 16px; margin-right: 2px; border-top-left-radius: 6px; border-top-right-radius: 6px; }}
QTabBar::tab:selected {{ background-color: {c['night_bg']}; color: {c['emerald']}; border-top: 2px solid {c['emerald']}; }}
QTabBar::tab:hover {{ color: {c['text']}; }}
QPushButton {{ background-color: {c['panel_alt']}; color: {c['text']}; border: 1px solid {c['border_strong']}; border-radius: 6px; padding: 6px 12px; min-height: 22px; }}
QPushButton:hover {{ border-color: {c['violet']}; color: {c['text']}; }}
QPushButton:pressed {{ background-color: {c['emerald_dark']}; }}
QPushButton:disabled {{ color: {c['text_muted']}; border-color: {c['border']}; }}
QPushButton#AiPrimary {{ background-color: {c['emerald_dark']}; color: {c['emerald']}; border: 1px solid {c['emerald']}; font-weight: 600; }}
QPushButton#AiPrimary:hover {{ background-color: {c['emerald']}; color: {c['night_bg']}; }}
QLineEdit, QPlainTextEdit, QTextEdit, QComboBox, QDoubleSpinBox, QSpinBox {{
    background-color: {c['night_bg']}; color: {c['text']}; border: 1px solid {c['border']};
    border-radius: 5px; padding: 5px 7px; selection-background-color: {c['emerald_dark']}; }}
QLineEdit:focus, QPlainTextEdit:focus, QComboBox:focus, QDoubleSpinBox:focus {{ border-color: {c['violet']}; }}
QLineEdit:disabled, QComboBox:disabled, QDoubleSpinBox:disabled {{ color: {c['text_muted']}; }}
QComboBox::drop-down {{ border: none; width: 20px; }}
QComboBox QAbstractItemView {{ background-color: {c['panel']}; color: {c['text']}; border: 1px solid {c['border']}; selection-background-color: {c['emerald_dark']}; }}
QCheckBox {{ spacing: 6px; color: {c['text']}; }}
QCheckBox::indicator {{ width: 15px; height: 15px; border: 1px solid {c['border_strong']}; border-radius: 3px; background-color: {c['night_bg']}; }}
QCheckBox::indicator:hover {{ border-color: {c['violet']}; }}
QCheckBox::indicator:checked {{ background-color: {c['emerald_dark']}; border-color: {c['emerald']}; }}
QLabel {{ color: {c['text']}; }}
QLabel#SectionTitle {{ color: {c['violet']}; font-weight: 600; }}
QLabel#MutedHint {{ color: {c['text_dim']}; }}
QLabel#BrandMark {{ color: {c['emerald']}; background: transparent; padding: 2px 10px 2px 4px; font-weight: 600; letter-spacing: 1px; }}
QLabel#BrandMark:hover {{ color: {c['lime']}; }}
QGroupBox {{ border: 1px solid {c['border']}; border-radius: 6px; margin-top: 10px; padding-top: 12px; color: {c['text']}; }}
QGroupBox::title {{ subcontrol-origin: margin; left: 10px; padding: 0 5px; color: {c['violet']}; font-weight: 600; }}
QTableWidget, QTableView {{ background-color: {c['night_bg']}; alternate-background-color: {c['panel']}; color: {c['text']}; gridline-color: {c['border']}; border: 1px solid {c['border']}; }}
QTableWidget::item:selected, QTableView::item:selected {{ background-color: {c['emerald_dark']}; color: {c['text']}; }}
QHeaderView::section {{ background-color: {c['panel']}; color: {c['text_dim']}; border: none; border-right: 1px solid {c['border']}; padding: 6px 8px; font-weight: 600; }}
QStatusBar {{ background-color: {c['night_bg']}; color: {c['text_dim']}; border-top: 1px solid {c['border']}; padding: 2px 8px; }}
QStatusBar::item {{ border: none; }}
QScrollBar:vertical {{ background: {c['night_bg']}; width: 12px; margin: 0; }}
QScrollBar::handle:vertical {{ background: {c['border_strong']}; border-radius: 6px; min-height: 28px; }}
QScrollBar::handle:vertical:hover {{ background: {c['emerald']}; }}
QScrollBar:horizontal {{ background: {c['night_bg']}; height: 12px; margin: 0; }}
QScrollBar::handle:horizontal {{ background: {c['border_strong']}; border-radius: 6px; min-width: 28px; }}
QScrollBar::handle:horizontal:hover {{ background: {c['emerald']}; }}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; width: 0; }}
QToolTip {{ background-color: {c['panel']}; color: {c['text']}; border: 1px solid {c['border_strong']}; padding: 5px 8px; border-radius: 4px; }}
QGraphicsView {{ background-color: {c['night_bg']}; border: 1px solid {c['border']}; }}
QScrollArea {{ background-color: transparent; border: none; }}
"""


def application_stylesheet() -> str:
    """Hoja QSS fusionada KlinCAD+MB (determinista)."""
    return _qss()


def apply_theme(widget=None) -> None:
    """Aplica la hoja al widget dado, o a la QApplication si es None."""
    try:
        from PySide6.QtWidgets import QApplication

        target = widget
        if target is None:
            target = QApplication.instance()
        if target is not None:
            target.setStyleSheet(application_stylesheet())
    except Exception:
        return None


apply_stylesheet = apply_theme
