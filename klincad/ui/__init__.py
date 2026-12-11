"""UI de escritorio PySide6 (MT-10/MT-11). Importar requiere PySide6."""

from klincad.ui.ai_panel import AiPanel
from klincad.ui.drc_panel import DrcPanel
from klincad.ui.i18n import (
    Language, current_language, set_language, tr,
)
from klincad.ui.main_window import MainWindow, launch_ui, main
from klincad.ui.properties_panel import PropertiesPanel
from klincad.ui.pcb_editor import PcbEditor, PcbEditorMode, PcbScene
from klincad.ui.schematic_editor import (
    EditorMode, SchematicEditor, SchematicScene,
)
from klincad.ui.theme import (
    CANVAS_COLORS, COLORS, application_stylesheet, apply_theme,
)

__all__ = [
    "MainWindow", "PropertiesPanel", "DrcPanel", "launch_ui", "main",
    "AiPanel",
    "SchematicEditor", "SchematicScene", "EditorMode",
    "PcbEditor", "PcbScene", "PcbEditorMode",
    "Language", "tr", "set_language", "current_language",
    "COLORS", "CANVAS_COLORS", "application_stylesheet", "apply_theme",
]
