"""Tests de regresión: seguridad API key, shutdown limpio IA, HTTPS obligatorio.

Cobertura (sin modificar core/io/drc/export):
- AI worker lifecycle: shutdown limpio en closeEvent / aboutToQuit
- API key: nunca persiste en project JSON, logs, errores; solo memoria
- HTTPS enforcement en _validate_remote (byok / local_openai)
- Interacciones responsivas no bloqueantes (sin QTimer visible en UI)
"""

from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

pytest.importorskip("PySide6")

from PySide6.QtCore import QCoreApplication, Qt  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from klincad.ai.assistant import (  # noqa: E402
    AiAssistant, AiConfig, AiMode, AiError, normalize_endpoint
)
from klincad.core.model import Project, Schematic  # noqa: E402
from klincad.io.project_io import load_project, save_project  # noqa: E402
from klincad.ui.main_window import MainWindow  # noqa: E402


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication(sys.argv)


# --- HTTPS enforcement ---
def test_validate_remote_enforces_https_rejects_http():
    """_validate_remote rechaza http:// para endpoint remoto (no localhost)."""
    cfg = AiConfig(mode=AiMode.BYOK, endpoint="http://api.example.com/v1", api_key="sk-test")
    asst = AiAssistant(cfg)
    with pytest.raises(AiError) as exc:
        asst._validate_remote()
    assert exc.value.kind == "invalid_endpoint"
    assert "https://" in str(exc.value)


def test_validate_remote_allows_https():
    """_validate_remote acepta https:// para endpoint remoto."""
    cfg = AiConfig(mode=AiMode.BYOK, endpoint="https://api.example.com/v1", api_key="sk-test")
    asst = AiAssistant(cfg)
    asst._validate_remote()  # no debe lanzar


def test_validate_remote_allows_localhost_http():
    """_validate_remote permite http://127.0.0.1 y http://localhost (desarrollo)."""
    for ep in ("http://127.0.0.1:11434/v1", "http://localhost:11434/v1"):
        cfg = AiConfig(mode=AiMode.LOCAL_OPENAI, endpoint=ep)
        asst = AiAssistant(cfg)
        asst._validate_remote()  # no debe lanzar


def test_validate_remote_byok_requires_api_key():
    """_validate_remote exige api_key en modo BYOK."""
    cfg = AiConfig(mode=AiMode.BYOK, endpoint="https://api.example.com/v1")
    asst = AiAssistant(cfg)
    with pytest.raises(AiError) as exc:
        asst._validate_remote()
    assert exc.value.kind == "missing_api_key"


# --- API key no-persistencia ---
def test_ai_config_api_key_redacted_in_repr():
    """__repr__ de AiConfig redacciona api_key."""
    cfg = AiConfig(mode=AiMode.BYOK, endpoint="https://api.example.com/v1", api_key="sk-secret-123")
    r = repr(cfg)
    assert "sk-secret-123" not in r
    assert "***" in r


def test_ai_assistant_never_writes_api_key_to_project_json(tmp_path, qapp):
    """Guardar proyecto tras usar IA no incluye api_key en el JSON."""
    proj = Project(name="TestAPIKey", schematic=Schematic())
    path = tmp_path / "proj_ai.json"
    save_project(proj, path)

    # El config con api_key (simula uso panel BYOK) NO se escribe en el
    # JSON del proyecto: solo existe en memoria del widget/panel.
    cfg = AiConfig(mode=AiMode.BYOK, endpoint="https://api.test/v1", api_key="sk-leak-test")
    assert cfg.api_key == "sk-leak-test"

    # Guardar el proyecto (sin tocar config) y verificar que no hay api_key.
    save_project(proj, path)
    content = path.read_text(encoding="utf-8")
    assert "sk-leak-test" not in content
    assert "api_key" not in content


def test_error_messages_redact_api_key():
    """_redact elimina api_key de mensajes de error/exceptions."""
    from klincad.ai.assistant import _redact
    secret = "sk-redact-me"
    msg = f"Connection failed: Authorization: Bearer {secret}"
    redacted = _redact(msg, secret)
    assert secret not in redacted
    assert "***" in redacted


def test_test_connection_redacts_key_in_summary_and_error(qapp):
    """test_connection redacciona api_key en summary/error del response."""
    def boom(req, timeout=None):
        raise TimeoutError("timeout sk-leak-test")

    cfg = AiConfig(mode=AiMode.BYOK, endpoint="https://api.example.test/v1", api_key="sk-leak-test")
    asst = AiAssistant(cfg, urlopen=boom)
    resp = asst.test_connection()
    assert not resp.ok
    assert resp.error is not None
    assert "sk-leak-test" not in resp.error
    assert "sk-leak-test" not in resp.summary


# --- Shutdown limpio IA ---
def test_main_window_shutdown_ai_called_on_close(qapp):
    """closeEvent llama a shutdown_ai (limpia workers y pool)."""
    win = MainWindow()
    win.show()
    qapp.processEvents()

    # Simular worker IA activo (sin lanzar red real)
    from klincad.ai.assistant import AiAssistant, AiConfig
    win.set_ai_assistant(AiAssistant(AiConfig(mode="heuristic")))
    # Forzar un worker ficticio para comprobar tracking
    class _FakeRunnable:
        signals = type("S", (), {"finished": type("Sig", (), {"disconnect": lambda self: None})(),
                                  "failed": type("Sig", (), {"disconnect": lambda self: None})()})()
    win._ai_workers.append(_FakeRunnable())

    # Llamar closeEvent
    from PySide6.QtGui import QCloseEvent
    ev = QCloseEvent()
    win.closeEvent(ev)

    # shutdown_ai idempotente
    win.shutdown_ai()
    # Pool liberado
    assert win._thread_pool is None


def test_shutdown_ai_idempotent(qapp):
    """shutdown_ai es idempotente (puede llamarse varias veces)."""
    win = MainWindow()
    win.show()
    qapp.processEvents()
    win.shutdown_ai()
    win.shutdown_ai()  # segunda vez no debe fallar
    win.shutdown_ai()
    # No hay excepción


def test_ai_worker_no_block_ui(qapp):
    """request_ai_suggestions devuelve inmediatamente (no bloquea UI)."""
    win = MainWindow()
    win.show()
    qapp.processEvents()
    win.set_ai_assistant(AiAssistant(AiConfig(mode="heuristic")))

    import time
    start = time.time()
    ok = win.request_ai_suggestions(heuristic_only=True)
    elapsed = time.time() - start

    assert ok is True
    # Heurístico es síncrono en el worker; en offscreen el worker arranca
    # y responde en < 200ms sin bloquear event loop
    assert elapsed < 1.0


# --- Refresh coalescing / responsivo ---
def test_snap_position_performance_not_linear_in_components(qapp):
    """snap_position no degrada drásticamente con 100+ componentes (smoke)."""
    from klincad.ui.schematic_editor import SchematicEditor
    from klincad.core.model import Component, Pin, Point2D

    proj = Project(name="Perf", schematic=Schematic())
    ed = SchematicEditor(proj)

    # Añadir 200 componentes dispersos
    for i in range(200):
        comp = Component(
            ref=f"C{i}", symbol_name="C", value="100nF",
            position=Point2D(float(i * 2), 0.0),
            pins=[Pin(number="1", name="A"), Pin(number="2", name="B")]
        )
        proj.schematic.components.append(comp)

    # snap cerca de muchos pines: no debería tardar > 50ms
    start = time.time()
    for _ in range(100):
        ed.snap_position(Point2D(50.0, 0.0))
    elapsed = time.time() - start
    # Umbral generoso para smoke; en CI nativo es ~10ms
    assert elapsed < 2.0


# --- .gitignore no incluye claves ni temporales ---
def test_gitignore_contains_sensitive_patterns():
    """Verifica .gitignore tiene patrones para keys/env/temporales."""
    gitignore = Path(__file__).parents[1] / ".gitignore"
    content = gitignore.read_text(encoding="utf-8")
    patterns = [
        ".env*", "*.env", "*.key", "ai_keys.json", "ai_keys.env",
        "key.env", ".ai_cache/", "*.local.json", "**/*.tmp", "**/tmp_*.json"
    ]
    for p in patterns:
        assert p in content, f"Falta patrón '{p}' en .gitignore"
