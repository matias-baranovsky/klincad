"""Tests MT-09b: asistente IA opcional (heuristic / local_openai / byok) sin red real."""
from __future__ import annotations

import ast
import copy
import json
import socket
import subprocess
import sys
import urllib.error
from pathlib import Path
from typing import Any

import pytest

from klincad.ai import AiAssistant, AiConfig, AiMode, AiProviderKind
from klincad.core.model import (
    BoardLayer, Component, ControlRole, ElectricalType, NetLabel, PcbBoard,
    Pin, Point2D, Project, Schematic, Track, Wire,
)
from klincad.drc import DrcConfig, run_drc

SECRET = "sk-test-" + "secreto-no-filtrar"
ROOT = Path(__file__).resolve().parents[1]


def clean_project() -> Project:
    u1 = Component(ref="U1", symbol_name="MCU",
                   pins=[Pin(number="1", name="VDD", position=Point2D(0.0, 0.0))])
    u2 = Component(ref="U2", symbol_name="SENSOR",
                   pins=[Pin(number="1", name="VDD", position=Point2D(10.0, 0.0))])
    sch = Schematic(components=[u1, u2], net_labels=[
        NetLabel(name="VCC", position=Point2D(0.0, 0.0)),
        NetLabel(name="VCC", position=Point2D(10.0, 0.0)),
    ])
    return Project(name="Clean", schematic=sch)


def problem_project() -> Project:
    pwr = Component(ref="J1", symbol_name="Power", position=Point2D(0.0, 0.0), pins=[
        Pin(number="1", name="PWR", electrical_type=ElectricalType.POWER,
            role=ControlRole.PWR, position=Point2D(0.0, 0.0))])
    enc = Component(ref="U2", symbol_name="Encoder", position=Point2D(1.0, 0.0), pins=[
        Pin(number="1", name="ENC_A", electrical_type=ElectricalType.INPUT,
            role=ControlRole.ENC, position=Point2D(0.0, 0.0))])
    u1 = Component(ref="U1", symbol_name="MCU", position=Point2D(10.0, 10.0), pins=[
        Pin(number="1", name="IN", position=Point2D(0.0, 0.0)),
        Pin(number="3", name="NC", position=Point2D(0.0, 20.0))])
    sch = Schematic(components=[u1, pwr, enc], wires=[
        Wire(start=Point2D(10.0, 10.0), end=Point2D(30.0, 10.0)),
    ], net_labels=[
        NetLabel(name="NET_A", position=Point2D(10.0, 10.0)),
        NetLabel(name="NET_B", position=Point2D(30.0, 10.0)),
    ])
    board = PcbBoard(width_mm=50.0, height_mm=50.0, tracks=[
        Track(start=Point2D(0.0, 5.0), end=Point2D(10.0, 5.0), width_mm=0.1,
              layer=BoardLayer.F_CU)])
    return Project(name="Problem", schematic=sch, board=board)


class FakeResponse:
    def __init__(self, payload: Any) -> None:
        self._body = payload if isinstance(payload, bytes) else json.dumps(payload).encode()

    def read(self) -> bytes:
        return self._body

    def __enter__(self) -> "FakeResponse":
        return self

    def __exit__(self, *exc: Any) -> bool:
        return False


def chat_payload(content: Any) -> dict:
    text = content if isinstance(content, str) else json.dumps(content)
    return {"choices": [{"message": {"role": "assistant", "content": text}}]}


class FakeTransport:
    """urlopen falso: captura request/timeout y devuelve o lanza lo configurado."""

    def __init__(self, payload: Any = None, exc_factory: Any = None, fail_times: int = 0) -> None:
        self.payload = chat_payload({"summary": "ok", "suggestions": [], "warnings": []}) \
            if payload is None else payload
        self.exc_factory = exc_factory
        self.fail_times = fail_times
        self.calls: list = []

    def __call__(self, request: Any, timeout: Any = None) -> FakeResponse:
        self.calls.append((request, timeout))
        if self.exc_factory is not None and (self.fail_times == 0 or len(self.calls) <= self.fail_times):
            raise self.exc_factory()
        return FakeResponse(self.payload)

    def headers(self, idx: int = 0) -> dict:
        req = self.calls[idx][0]
        return {k.lower(): v for k, v in req.header_items()}

    def body_json(self, idx: int = 0) -> dict:
        return json.loads(self.calls[idx][0].data.decode("utf-8"))


def remote_config(mode: Any, **kw: Any) -> AiConfig:
    base = {"endpoint": "http://127.0.0.1:11434/v1", "timeout_s": 2.0}
    base.update(kw)
    return AiConfig(mode=mode, **base)


# --- Config / enums ----------------------------------------------------------

def test_ai_modes_alias_and_normalization() -> None:
    assert AiProviderKind is AiMode
    assert AiMode.from_string("LOCAL-OPENAI") is AiMode.LOCAL_OPENAI
    assert AiMode.from_string(" byok ") is AiMode.BYOK
    assert AiConfig(mode="Heuristic").mode is AiMode.HEURISTIC
    with pytest.raises(ValueError):
        AiMode.from_string("magia")


def test_ai_config_validation_and_secret_redacted_repr() -> None:
    cfg = AiConfig(mode="byok", base_url="http://x/v1", api_key=SECRET)
    assert cfg.endpoint == cfg.base_url == "http://x/v1"
    assert SECRET not in repr(cfg) and "***" in repr(cfg)
    with pytest.raises(ValueError):
        AiConfig(timeout_s=0)
    with pytest.raises(ValueError):
        AiConfig(max_retries=99)


# --- Heuristic ---------------------------------------------------------------

def test_heuristic_clean_project_no_problems() -> None:
    resp = AiAssistant(AiConfig(mode="heuristic")).analyze(clean_project())
    assert resp.mode is AiMode.HEURISTIC and resp.ok
    assert resp.suggestions == []
    assert "sin problemas" in resp.summary


def test_heuristic_problem_project_flags_issues() -> None:
    proj = problem_project()
    resp = AiAssistant(AiConfig(mode=AiMode.HEURISTIC)).analyze(proj, drc_report=run_drc(proj))
    codes = {s.code for s in resp.suggestions}
    assert {"FLOATING_PIN", "NET_COLLISION", "PWR_SIGNAL_REVIEW",
            "TRACK_WIDTH_TOO_SMALL"} <= codes
    assert any(s.severity == "ERROR" for s in resp.suggestions)


def test_heuristic_is_deterministic_and_does_not_mutate() -> None:
    proj = problem_project()
    before = copy.deepcopy(proj)
    a = AiAssistant().analyze(proj)
    b = AiAssistant().analyze(proj)
    assert a.to_dict() == b.to_dict()
    assert proj == before


def test_heuristic_accepts_schematic_and_explicit_netlist_first_argument() -> None:
    from klincad.core.netlist import extract_netlist  # noqa: PLC0415
    proj = problem_project()
    resp = AiAssistant().analyze(proj.schematic, netlist=extract_netlist(proj.schematic))
    assert any(s.code == "FLOATING_PIN" for s in resp.suggestions)


# --- local_openai ------------------------------------------------------------

def test_local_openai_valid_response_and_request_shape() -> None:
    inner = {"summary": "Revisar U1.3", "warnings": ["aviso"],
             "suggestions": [{"code": "FLOATING_PIN", "message": "U1.3 flotante",
                              "severity": "warning", "object_ref": "U1"}]}
    t = FakeTransport(chat_payload(inner))
    resp = AiAssistant(remote_config("local_openai"), urlopen=t).analyze(problem_project())
    assert resp.ok and resp.mode is AiMode.LOCAL_OPENAI and resp.summary == "Revisar U1.3"
    assert resp.suggestions[0].code == "FLOATING_PIN"
    assert resp.suggestions[0].severity == "WARNING"
    assert t.calls[0][1] == 2.0  # timeout propagado
    assert t.calls[0][0].full_url.endswith("/v1/chat/completions")
    body = t.body_json()
    assert body["temperature"] == 0 and body["model"]
    assert "U1" in body["messages"][1]["content"]


@pytest.mark.parametrize("exc_factory,kind", [
    (lambda: socket.timeout("timed out"), "timeout"),
    (lambda: TimeoutError("timed out"), "timeout"),
    (lambda: urllib.error.URLError(ConnectionError("refused")), "connection_error"),
    (lambda: OSError("network unreachable"), "connection_error"),
])
def test_local_openai_transport_errors_are_explicit(exc_factory: Any, kind: str) -> None:
    t = FakeTransport(exc_factory=exc_factory)
    resp = AiAssistant(remote_config("local_openai"), urlopen=t).analyze(clean_project())
    assert not resp.ok and resp.error is not None and resp.error.startswith(kind + ":")
    assert resp.suggestions == []


def test_local_openai_invalid_json_content_and_shape() -> None:
    bad = FakeTransport(chat_payload("esto no es json"))
    resp = AiAssistant(remote_config("local_openai"), urlopen=bad).analyze(clean_project())
    assert resp.error is not None and resp.error.startswith("invalid_json:")
    bad_shape = FakeTransport({"choices": []})
    resp2 = AiAssistant(remote_config("local_openai"), urlopen=bad_shape).analyze(clean_project())
    assert resp2.error is not None and resp2.error.startswith("invalid_response:")
    raw = FakeTransport(b"no-json{{{")
    resp3 = AiAssistant(remote_config("local_openai"), urlopen=raw).analyze(clean_project())
    assert resp3.error is not None and resp3.error.startswith("invalid_json:")


def test_local_openai_missing_endpoint_and_retry_then_success() -> None:
    t = FakeTransport(exc_factory=lambda: socket.timeout("timed out"), fail_times=1)
    resp = AiAssistant(remote_config("local_openai", max_retries=1), urlopen=t).analyze(clean_project())
    assert resp.ok and len(t.calls) == 2
    missing = AiAssistant(AiConfig(mode="local_openai"), urlopen=FakeTransport()).analyze(clean_project())
    assert missing.error is not None and missing.error.startswith("missing_endpoint:")


def test_local_openai_http_500_and_bounded_retries() -> None:
    def http500() -> Any:
        raise urllib.error.HTTPError("http://127.0.0.1/v1/chat/completions", 500, "Server Error", {}, None)
    t = FakeTransport(exc_factory=http500)
    cfg = remote_config("local_openai", max_retries=2)
    resp = AiAssistant(cfg, urlopen=t).analyze(clean_project())
    assert resp.error is not None and resp.error.startswith("http_error:") and "500" in resp.error
    assert len(t.calls) == 1  # HTTP no se reintenta


def test_local_openai_fallback_to_heuristic_when_configured() -> None:
    t = FakeTransport(exc_factory=lambda: socket.timeout("timed out"))
    cfg = remote_config("local_openai", fallback_to_heuristic=True)
    resp = AiAssistant(cfg, urlopen=t).analyze(problem_project())
    assert resp.ok and resp.fallback_used and resp.mode is AiMode.LOCAL_OPENAI
    assert any(s.code == "FLOATING_PIN" for s in resp.suggestions)
    assert any("Fallback" in w for w in resp.warnings)


# --- byok --------------------------------------------------------------------

def test_byok_sends_authorization_and_never_leaks_key() -> None:
    t = FakeTransport(chat_payload({"summary": "ok", "suggestions": []}))
    cfg = AiConfig(mode="byok", endpoint="https://api.example.test/v1",
                   api_key=SECRET, timeout_s=3.0)
    resp = AiAssistant(cfg, urlopen=t).analyze(clean_project())
    assert resp.ok
    assert t.headers()["authorization"] == f"Bearer {SECRET}"
    assert SECRET not in json.dumps(resp.to_dict())


def test_byok_errors_redact_key_on_timeout_and_http() -> None:
    def leaky_timeout() -> Any:
        raise TimeoutError(f"fallo con {SECRET} adentro")
    cfg = AiConfig(mode="byok", endpoint="https://api.example.test/v1", api_key=SECRET)
    resp = AiAssistant(cfg, urlopen=FakeTransport(exc_factory=leaky_timeout)).analyze(clean_project())
    assert resp.error is not None and SECRET not in resp.error

    def http401() -> Any:
        raise urllib.error.HTTPError("http://x", 401, f"Unauthorized {SECRET}", {}, None)
    resp2 = AiAssistant(cfg, urlopen=FakeTransport(exc_factory=http401)).analyze(clean_project())
    assert resp2.error is not None and resp2.error.startswith("http_error:") and "401" in resp2.error
    assert SECRET not in resp2.error and SECRET not in json.dumps(resp2.to_dict())


def test_byok_missing_api_key_is_explicit() -> None:
    cfg = AiConfig(mode="byok", endpoint="https://api.example.test/v1")
    resp = AiAssistant(cfg, urlopen=FakeTransport()).analyze(clean_project())
    assert resp.error is not None and resp.error.startswith("missing_api_key:")


# --- Aislamiento -------------------------------------------------------------

def _imported_modules(path: Path) -> set:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    mods = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            mods.update(a.name.split(".")[0] for a in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            mods.add(node.module.split(".")[0])
            if node.level:
                mods.add("klincad")
    return mods


def test_ai_module_does_not_import_pyside_or_ui() -> None:
    for py in sorted((ROOT / "klincad" / "ai").glob("*.py")):
        mods = _imported_modules(py)
        assert "PySide6" not in mods, py
        assert "klincad.ui" not in mods, py
    src = (ROOT / "klincad" / "ai" / "assistant.py").read_text(encoding="utf-8")
    assert "from klincad.ui" not in src and "import PySide6" not in src


def test_core_cli_do_not_require_ai_or_pyside_subprocess() -> None:
    code = (
        "import sys\n"
        "import klincad.core, klincad.drc, klincad.export, klincad.cli\n"
        "assert 'klincad.ai' not in sys.modules, sorted(sys.modules)\n"
        "assert 'PySide6' not in sys.modules\n"
        "print('isolation ok')\n"
    )
    proc = subprocess.run([sys.executable, "-c", code], cwd=str(ROOT),
                          capture_output=True, text=True, timeout=60, check=False)
    assert proc.returncode == 0, proc.stderr
    assert "isolation ok" in proc.stdout


def test_normalize_endpoint_markdown_and_whitespace() -> None:
    from klincad.ai.assistant import normalize_endpoint
    assert normalize_endpoint("  http://127.0.0.1:11434/v1  ") == "http://127.0.0.1:11434/v1"
    md = "[http://127.0.0.1:11434/v1](http://127.0.0.1:11434/v1)"
    assert normalize_endpoint(md) == "http://127.0.0.1:11434/v1"
    assert normalize_endpoint("[local](https://api.example.com/v1)") == "https://api.example.com/v1"
    assert normalize_endpoint("endpoint: <http://127.0.0.1:11434/v1>") == "http://127.0.0.1:11434/v1"
    assert normalize_endpoint("   ") is None
    assert normalize_endpoint(None) is None
    assert normalize_endpoint(42) is None


def test_ai_config_sanitizes_markdown_endpoint() -> None:
    md = "[https://api.example.com/v1](https://api.example.com/v1)"
    cfg = AiConfig(mode=AiMode.LOCAL_OPENAI, endpoint=f"  {md}  ")
    assert cfg.endpoint == "https://api.example.com/v1"
    assert cfg.base_url == "https://api.example.com/v1"
    assert cfg.resolved_endpoint == "https://api.example.com/v1"
    # Mutación post-construcción también se sanitiza al resolver.
    cfg.base_url = "[x](https://api.example.com/v2)"
    assert cfg.resolved_endpoint == "https://api.example.com/v2"
