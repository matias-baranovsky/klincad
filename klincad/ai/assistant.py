"""Asistente IA opcional: heuristico local o OpenAI-compatible. Solo stdlib.

Aislamiento: depende solo de klincad.core/drc en lectura. Nunca importa
klincad.ui ni PySide6, nunca muta el Project y nunca expone api_key.
"""
from __future__ import annotations

import json
import math
import re
import socket
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Callable, Dict, List, Optional, Sequence

from klincad.core.model import ControlRole, ElectricalType, Project, Schematic
from klincad.core.netlist import Netlist, extract_netlist

__all__ = [
    "AiMode", "AiProviderKind", "AiConfig", "AiResponse", "AiSuggestion",
    "AiAssistant", "Assistant", "HeuristicAssistant", "AiError",
    "analyze", "create_assistant", "heuristic_analyze", "normalize_endpoint",
]


class AiMode(str, Enum):
    HEURISTIC = "heuristic"
    LOCAL_OPENAI = "local_openai"
    BYOK = "byok"

    @classmethod
    def from_string(cls, value: Any) -> "AiMode":
        if isinstance(value, cls):
            return value
        if not isinstance(value, str):
            raise ValueError(f"Modo IA invalido: {value!r}. Valores: heuristic, local_openai, byok.")
        key = value.strip().lower().replace("-", "_").replace(" ", "_")
        aliases = {
            "heuristic": cls.HEURISTIC, "local": cls.LOCAL_OPENAI,
            "local_openai": cls.LOCAL_OPENAI, "openai_local": cls.LOCAL_OPENAI,
            "openai": cls.LOCAL_OPENAI, "byok": cls.BYOK,
            "bring_your_own_key": cls.BYOK, "remote": cls.BYOK, "external": cls.BYOK,
        }
        try:
            return aliases[key]
        except KeyError:
            raise ValueError(
                f"Modo IA invalido: {value!r}. Valores validos: heuristic, local_openai, byok."
            ) from None


AiProviderKind = AiMode


class AiError(Exception):
    """Fallo explicito del proveedor IA (kind estable, mensaje siempre redactado)."""

    def __init__(self, kind: str, message: str) -> None:
        super().__init__(message)
        self.kind = kind


def normalize_endpoint(value: Any) -> Optional[str]:
    """Extrae URL limpia de Markdown/espacios; None si vacío/no-str."""
    if not isinstance(value, str):
        return None
    s = value.strip().strip("\"'<\u00a0")
    if not s:
        return None
    # Markdown [texto](https://x) en cualquier posición: preferir destino.
    m = re.search(r"\[[^\]]*\]\(\s*(https?://[^)\s]+)\s*\)", s)
    if m:
        s = m.group(1)
    else:
        # Autolink <https://x> o URL embebida entre texto.
        m = re.search(r"https?://[^\s\)\]\"'>]+", s)
        if m:
            s = m.group(0)
        else:
            m = re.match(r"^[^\s\]]+\(([^)\s]+)\)$", s)
            s = m.group(1) if m else (s.split()[0] if s.split() else s)
    s = s.strip().strip("\"'<").rstrip(").,;\"'>")
    return s or None


_DEFAULT_MODELS = {AiMode.LOCAL_OPENAI: "llama3.1", AiMode.BYOK: "gpt-4o-mini"}


@dataclass(repr=False)
class AiConfig:
    """Config tipada. api_key nunca se imprime ni se loguea (repr redactado)."""

    mode: AiMode = AiMode.HEURISTIC
    endpoint: Optional[str] = None
    base_url: Optional[str] = None
    api_key: Optional[str] = field(default=None, repr=False)
    model: Optional[str] = None
    timeout_s: float = 5.0
    max_retries: int = 0
    fallback_to_heuristic: bool = False

    def __post_init__(self) -> None:
        self.mode = AiMode.from_string(self.mode)
        for name in ("endpoint", "base_url"):
            v = getattr(self, name)
            if v is not None:
                if not isinstance(v, str):
                    raise ValueError(f"AiConfig.{name} debe ser str u opcional.")
                setattr(self, name, normalize_endpoint(v))
        for name in ("api_key", "model"):
            v = getattr(self, name)
            if v is not None:
                if not isinstance(v, str):
                    raise ValueError(f"AiConfig.{name} debe ser str u opcional.")
                setattr(self, name, v.strip() or None)
        if self.endpoint and not self.base_url:
            self.base_url = self.endpoint
        if self.base_url and not self.endpoint:
            self.endpoint = self.base_url
        if not self.model:
            self.model = _DEFAULT_MODELS.get(self.mode)
        if isinstance(self.timeout_s, bool) or not isinstance(self.timeout_s, (int, float)) \
                or not math.isfinite(float(self.timeout_s)) or not (0 < float(self.timeout_s) <= 300):
            raise ValueError("AiConfig.timeout_s debe ser finito en (0, 300].")
        self.timeout_s = float(self.timeout_s)
        if isinstance(self.max_retries, bool) or not isinstance(self.max_retries, int) \
                or not (0 <= self.max_retries <= 3):
            raise ValueError("AiConfig.max_retries debe ser entero entre 0 y 3.")
        if not isinstance(self.fallback_to_heuristic, bool):
            raise ValueError("AiConfig.fallback_to_heuristic debe ser bool.")

    @property
    def resolved_endpoint(self) -> Optional[str]:
        # Re-normaliza: cubre mutaciones post-construcción del dataclass.
        return normalize_endpoint(self.base_url) or normalize_endpoint(self.endpoint)

    @property
    def effective_base_url(self) -> Optional[str]:
        return self.resolved_endpoint

    @property
    def effective_endpoint(self) -> Optional[str]:
        return self.resolved_endpoint

    def __repr__(self) -> str:
        key = "'***'" if self.api_key else "None"
        return (f"AiConfig(mode={self.mode.value!r}, endpoint={self.endpoint!r}, "
                f"base_url={self.base_url!r}, api_key={key}, model={self.model!r}, "
                f"timeout_s={self.timeout_s!r}, max_retries={self.max_retries!r}, "
                f"fallback_to_heuristic={self.fallback_to_heuristic!r})")


_SEVERITIES = ("ERROR", "WARNING", "INFO")


@dataclass(frozen=True)
class AiSuggestion:
    """Recomendacion propuesta; aplicarla es decision explicita del usuario."""

    code: str
    message: str
    severity: str = "INFO"
    object_ref: Optional[str] = None
    net_name: Optional[str] = None

    def __post_init__(self) -> None:
        sev = str(self.severity).strip().upper()
        object.__setattr__(self, "severity", sev if sev in _SEVERITIES else "INFO")
        if not self.code or not str(self.code).strip():
            raise ValueError("AiSuggestion.code no puede estar vacio.")
        if not self.message or not str(self.message).strip():
            raise ValueError("AiSuggestion.message no puede estar vacio.")

    @property
    def text(self) -> str:
        return self.message

    @property
    def description(self) -> str:
        return self.message

    @property
    def title(self) -> str:
        return self.code

    def to_dict(self) -> Dict[str, Any]:
        return {"code": self.code, "message": self.message, "severity": self.severity,
                "object_ref": self.object_ref, "net_name": self.net_name}


@dataclass
class AiResponse:
    mode: AiMode = AiMode.HEURISTIC
    summary: str = ""
    suggestions: List[AiSuggestion] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    error: Optional[str] = None
    model: Optional[str] = None
    fallback_used: bool = False

    def __post_init__(self) -> None:
        self.mode = AiMode.from_string(self.mode)
        self.suggestions = list(self.suggestions)
        self.warnings = [str(w) for w in self.warnings]

    @property
    def ok(self) -> bool:
        return self.error is None

    def to_dict(self) -> Dict[str, Any]:
        return {"mode": self.mode.value, "model": self.model, "summary": self.summary,
                "suggestions": [s.to_dict() for s in self.suggestions],
                "warnings": list(self.warnings), "error": self.error,
                "fallback_used": self.fallback_used}


def _redact(text: str, secret: Optional[str]) -> str:
    return text.replace(secret, "***") if secret else text


def _coerce_schematic(project_or_schematic: Any, netlist: Optional[Netlist]) -> Schematic:
    if isinstance(project_or_schematic, Schematic):
        return project_or_schematic
    if isinstance(project_or_schematic, Project):
        return project_or_schematic.schematic
    raise TypeError("Se espera Project o Schematic.")


def _project_meta(project_or_schematic: Any) -> Dict[str, Any]:
    if isinstance(project_or_schematic, Project):
        b = project_or_schematic.board
        return {"name": project_or_schematic.name, "version": project_or_schematic.version,
                "components": len(project_or_schematic.schematic.components),
                "board": ({"width_mm": b.width_mm, "height_mm": b.height_mm,
                           "tracks": len(b.tracks), "vias": len(b.vias)} if b else None)}
    sch = project_or_schematic
    return {"name": getattr(sch, "title", None), "components": len(sch.components), "board": None}


def _netlist_summary(netlist: Netlist) -> Dict[str, Any]:
    return {
        "nets": [{"name": n.name, "is_anonymous": n.is_anonymous,
                  "resolved_role": getattr(n.resolved_role, "value", str(n.resolved_role)),
                  "pins": [{"ref": p.component_ref, "pin": p.pin_id, "name": p.pin_name}
                           for p in n.pins]} for n in netlist.get_ordered_nets()],
        "floating_pins": [{"ref": p.component_ref, "pin": p.pin_id, "name": p.pin_name}
                          for p in netlist.floating_pins],
        "issues": [{"type": getattr(i.issue_type, "value", str(i.issue_type)),
                    "severity": getattr(i.severity, "value", str(i.severity)),
                    "message": i.message, "net_name": i.net_name,
                    "net_names": list(getattr(i, "net_names", []) or [])}
                   for i in netlist.issues],
    }


def _drc_summary(report: Any) -> Optional[Dict[str, Any]]:
    if report is None:
        return None
    findings = [{"code": f.code, "severity": getattr(f.severity, "value", str(f.severity)),
                 "message": f.message, "object_ref": getattr(f, "object_ref", None),
                 "net_name": getattr(f, "net_name", None)} for f in report.findings]
    return {"findings": findings, "errors": len(report.errors), "warnings": len(report.warnings)}


def _build_context(project_or_schematic: Any, netlist: Optional[Netlist],
                   drc_report: Any) -> Dict[str, Any]:
    sch = _coerce_schematic(project_or_schematic, netlist)
    nl = netlist if netlist is not None else extract_netlist(sch)
    return {"project": _project_meta(project_or_schematic),
            "components": [{"ref": c.ref, "symbol": c.symbol_name,
                            "pins": [{"number": p.number, "name": p.name,
                                      "role": getattr(p.role, "value", str(p.role)),
                                      "electrical_type": getattr(p.electrical_type, "value",
                                                                str(p.electrical_type))}
                                     for p in c.pins]} for c in sch.components],
            "netlist": _netlist_summary(nl), "drc": _drc_summary(drc_report)}


def _heuristic_suggestions(project_or_schematic: Any, netlist: Netlist,
                           drc_report: Any) -> List[AiSuggestion]:
    sch = _coerce_schematic(project_or_schematic, netlist)
    out: List[AiSuggestion] = []
    for p in netlist.floating_pins:
        out.append(AiSuggestion(
            code="FLOATING_PIN", severity="WARNING",
            message=f"Revisar pin flotante {p.component_ref}.{p.pin_id} ({p.pin_name}): conectar o marcar NC.",
            object_ref=p.component_ref))
    for i in netlist.issues:
        t = getattr(i.issue_type, "value", str(i.issue_type))
        if t == "NET_COLLISION":
            out.append(AiSuggestion(code="NET_COLLISION", severity="ERROR",
                message=f"Resolver colision de nets: {i.message}", net_name=i.net_name))
        elif t == "CONTROL_ROLE_CONFLICT":
            out.append(AiSuggestion(code="CONTROL_ROLE_CONFLICT", severity="WARNING",
                message=f"Separar roles en conflicto: {i.message}"))
    sch_nets = netlist.get_ordered_nets()
    for n in sch_nets:
        if n.is_anonymous and len(n.pins) >= 2:
            refs = ", ".join(f"{p.component_ref}.{p.pin_id}" for p in n.pins)
            out.append(AiSuggestion(code="ANONYMOUS_NET", severity="INFO",
                message=f"Net anonima {n.name} ({refs}): considerar NetLabel descriptiva.",
                net_name=n.name))
    # Desacoplo: cada MCU/reg/driver con VDD/VM/power debería tener un C en su rail.
    cap_refs = {c.ref.upper() for c in sch.components
                if (c.symbol_name or "").upper() in ("C", "CAP") or "CAP" in (c.symbol_name or "").upper()}
    has_cap = bool(cap_refs)
    for c in sch.components:
        sym = (c.symbol_name or "").upper()
        if sym in ("MCU", "REG", "LDO", "PWR") or sym.startswith("DRV") or sym.startswith("SENS"):
            needs = any(p.role == ControlRole.PWR or p.electrical_type == ElectricalType.POWER for p in c.pins)
            if needs and not has_cap:
                out.append(AiSuggestion(code="MISSING_DECOUPLING", severity="WARNING",
                    message=f"{c.ref} ({c.symbol_name}) con pines de potencia y sin capacitor de desacoplo en el proyecto: agregar 100nF a GND en VDD/VM y verificar bulk 10uF en la entrada.",
                    object_ref=c.ref))
    # Buses críticos: net BUS con <2 pines, o pin BUS flotante (sin net).
    for n in sch_nets:
        if n.resolved_role == ControlRole.BUS and len(n.pins) < 2:
            refs = ", ".join(f"{p.component_ref}.{p.pin_id}" for p in n.pins) or n.name
            out.append(AiSuggestion(code="BUS_INCOMPLETE", severity="WARNING",
                message=f"Bus {n.name} ({refs}): verificar terminacion/pull-ups y segundo extremo (UART TX/RX, I2C SCL/SDA, CAN_H/L).",
                net_name=n.name))
    for p in netlist.floating_pins:
        comp = next((c for c in sch.components if c.ref == p.component_ref), None)
        pin = next((x for x in (comp.pins if comp else [])
                    if x.number == p.pin_id), None)
        role = pin.role if pin is not None else ControlRole.UNSPECIFIED
        if role == ControlRole.BUS:
            out.append(AiSuggestion(code="BUS_INCOMPLETE", severity="WARNING",
                message=f"Pin de bus flotante {p.component_ref}.{p.pin_id} ({p.pin_name}): conectar el segundo extremo y verificar terminacion/pull-ups.",
                object_ref=p.component_ref))
        elif role in (ControlRole.ADC, ControlRole.ENC, ControlRole.PWM):
            out.append(AiSuggestion(code="CRITICAL_SIGNAL_SINGLE", severity="INFO",
                message=f"Senal critica {role.value} flotante en {p.component_ref}.{p.pin_id} ({p.pin_name}): revisar conexion del sensor/driver.",
                object_ref=p.component_ref))
    # ADC/ENC/PWM: senal critica con un solo pin en su net.
    for n in sch_nets:
        if n.resolved_role in (ControlRole.ADC, ControlRole.ENC, ControlRole.PWM) and len(n.pins) == 1:
            p = n.pins[0]
            out.append(AiSuggestion(code="CRITICAL_SIGNAL_SINGLE", severity="INFO",
                message=f"Senal critica {n.resolved_role.value} en {p.component_ref}.{p.pin_id} ({p.pin_name}) con un solo pin: revisar conexion/pin de salida del sensor/driver.",
                object_ref=p.component_ref, net_name=n.name))
    pwr, sig = [], []
    for c in sch.components:
        for pin in c.pins:
            if pin.role == ControlRole.PWR or pin.electrical_type == ElectricalType.POWER:
                pwr.append((c, pin))
            elif pin.role in (ControlRole.ADC, ControlRole.ENC, ControlRole.PWM, ControlRole.BUS):
                sig.append((c, pin))
    for pc, pp in pwr:
        for sc, sp in sig:
            out.append(AiSuggestion(code="PWR_SIGNAL_REVIEW", severity="INFO",
                message=(f"Verificar separacion PWR {pc.ref}.{pp.number} vs senal "
                         f"{sc.ref}.{sp.number} ({sp.role.value}): ruido y proximidad en PCB."),
                object_ref=pc.ref))
    if drc_report is not None:
        for f in drc_report.findings:
            sev = getattr(f.severity, "value", str(f.severity)).upper()
            if f.code == "TRACK_WIDTH_TOO_SMALL":
                msg = f"Revisar ancho de pista (minimo DRC): {f.message}"
            elif f.code == "CLEARANCE_INSUFFICIENT_TRACK_PAD":
                msg = f"Revisar clearance pista-pad: {f.message}"
            elif f.code == "POWER_PROXIMITY":
                msg = f"Revisar proximidad potencia/senal: {f.message}"
            elif f.code in ("FLOATING_PIN", "NET_COLLISION", "CONTROL_ROLE_CONFLICT"):
                continue
            else:
                msg = f"Revisar hallazgo DRC {f.code}: {f.message}"
            out.append(AiSuggestion(code=f.code, severity=sev if sev in _SEVERITIES else "INFO",
                message=msg, object_ref=getattr(f, "object_ref", None),
                net_name=getattr(f, "net_name", None)))
    seen, deduped = set(), []
    for s in out:
        key = (s.code, s.message, s.object_ref, s.net_name)
        if key not in seen:
            seen.add(key)
            deduped.append(s)
    rank = {"ERROR": 0, "WARNING": 1, "INFO": 2}
    deduped.sort(key=lambda s: (rank.get(s.severity, 3), s.code, s.message))
    return deduped


def _focus_suggestions(suggestions: List[AiSuggestion], user_prompt: str) -> List[AiSuggestion]:
    """Prioriza/focaliza sugerencias según keywords del prompt (determinista)."""
    if not user_prompt:
        return suggestions
    q = user_prompt.lower()
    keys = []
    if any(k in q for k in ("aliment", "power", "pwr", "5v", "3v3", "vdd", "gnd", "lDO".lower(), "regulador")):
        keys += ["PWR", "DECOUPLING"]
    if any(k in q for k in ("flotante", "sin conectar", "floating", "nc", "pin")):
        keys += ["FLOATING", "CRITICAL"]
    if any(k in q for k in ("bus", "uart", "i2c", "spi", "can", "tx", "rx")):
        keys += ["BUS"]
    if any(k in q for k in ("drc", "rutear", "pcb", "pista", "track", "clearance")):
        keys += ["TRACK_WIDTH", "CLEARANCE", "POWER_PROXIMITY"]
    if any(k in q for k in ("mal", "revisá", "revisa", "diagnóstico", "diagnostico", "problema", "error")):
        keys += ["ERROR", "COLLISION", "FLOATING"]
    if not keys:
        return suggestions
    def score(s: AiSuggestion) -> int:
        hay = f"{s.code} {s.message}".lower()
        return sum(1 for k in keys if k.lower() in hay)
    # Estable: conserva el orden (severidad) previo ante empates.
    return sorted(suggestions, key=lambda s: -score(s))


def heuristic_analyze(project_or_schematic: Any, netlist: Optional[Netlist] = None,
                      drc_report: Any = None, *, config: Optional[AiConfig] = None,
                      user_prompt: Optional[str] = None) -> AiResponse:
    sch = _coerce_schematic(project_or_schematic, netlist)
    nl = netlist if netlist is not None else extract_netlist(sch)
    suggestions = _heuristic_suggestions(project_or_schematic, nl, drc_report)
    prompt = (user_prompt or "").strip()
    if prompt:
        suggestions = _focus_suggestions(suggestions, prompt)
    if suggestions:
        e = sum(1 for s in suggestions if s.severity == "ERROR")
        w = sum(1 for s in suggestions if s.severity == "WARNING")
        summary = (f"Analisis heuristico: {len(suggestions)} sugerencia(s) "
                   f"({e} error(es), {w} warning(s)). No se modifico el modelo.")
    else:
        summary = "Analisis heuristico: sin problemas evidentes de netlist/DRC. No se modifico el modelo."
    if prompt:
        summary += f" Consulta: {prompt[:200]}"
    return AiResponse(mode=AiMode.HEURISTIC, summary=summary, suggestions=suggestions,
                      model=(config.model if config else None))


UrlopenFn = Callable[..., Any]

_SYSTEM_PROMPT = (
    "Eres el asistente de revision de KlinCAD. Responde SOLO JSON valido con claves "
    '"summary" (str), "suggestions" (lista de {code,message,severity,object_ref,net_name}) '
    'y "warnings" (lista de str). No inventes pines inexistentes. No mutas el modelo.'
)


def _chat_url(base_url: str) -> str:
    u = (normalize_endpoint(base_url) or "").rstrip("/")
    return u if u.endswith("/chat/completions") else f"{u}/chat/completions"


def _extract_content(payload: Any) -> str:
    if not isinstance(payload, dict):
        raise AiError("invalid_response", "Respuesta del proveedor no es un objeto JSON.")
    choices = payload.get("choices")
    if isinstance(choices, list) and choices and isinstance(choices[0], dict):
        msg = choices[0].get("message")
        if isinstance(msg, dict) and isinstance(msg.get("content"), str):
            return msg["content"]
        if isinstance(choices[0].get("text"), str):
            return choices[0]["text"]
    out = payload.get("output_text")
    if isinstance(out, str):
        return out
    output = payload.get("output")
    if isinstance(output, list):
        parts: List[str] = []
        for item in output:
            if isinstance(item, dict):
                for block in item.get("content") or []:
                    if isinstance(block, dict) and isinstance(block.get("text"), str):
                        parts.append(block["text"])
        if parts:
            return "".join(parts)
    raise AiError("invalid_response", "Respuesta sin contenido tipo Chat Completions.")


def _parse_remote_content(content: str, mode: AiMode, model: Optional[str],
                          secret: Optional[str]) -> AiResponse:
    text = content.strip()
    if text.startswith("```"):
        lines = text.splitlines()
        text = "\n".join(lines[1:-1] if len(lines) > 2 and lines[-1].strip() == "```" else lines[1:])
    try:
        data = json.loads(text)
    except (ValueError, TypeError):
        raise AiError("invalid_json", "El proveedor devolvio JSON invalido.") from None
    if not isinstance(data, dict):
        raise AiError("invalid_response", "El JSON del proveedor no es un objeto.")
    raw_sug = data.get("suggestions")
    if raw_sug is None:
        raw_sug = []
    if not isinstance(raw_sug, list):
        raise AiError("invalid_response", "'suggestions' del proveedor no es una lista.")
    suggestions: List[AiSuggestion] = []
    for idx, item in enumerate(raw_sug[:50]):
        if isinstance(item, str):
            suggestions.append(AiSuggestion(code=f"SUGGESTION_{idx+1:02d}", message=_redact(item, secret)))
            continue
        if not isinstance(item, dict):
            raise AiError("invalid_response", "Sugerencia del proveedor invalida.")
        message = item.get("message") or item.get("text") or item.get("description")
        code = item.get("code") or item.get("title") or f"SUGGESTION_{idx+1:02d}"
        if not isinstance(message, str) or not message.strip():
            raise AiError("invalid_response", "Sugerencia del proveedor sin 'message'.")
        if not isinstance(code, str) or not code.strip():
            code = f"SUGGESTION_{idx+1:02d}"
        ref, net = item.get("object_ref"), item.get("net_name")
        suggestions.append(AiSuggestion(
            code=_redact(code.strip(), secret), message=_redact(message.strip(), secret),
            severity=str(item.get("severity", "INFO")),
            object_ref=_redact(ref, secret) if isinstance(ref, str) else None,
            net_name=_redact(net, secret) if isinstance(net, str) else None))
    raw_warn = data.get("warnings") or []
    if not isinstance(raw_warn, list):
        raw_warn = [str(raw_warn)]
    summary = data.get("summary")
    return AiResponse(
        mode=mode, model=model,
        summary=_redact(summary, secret) if isinstance(summary, str) and summary.strip()
        else "Respuesta del proveedor recibida.",
        suggestions=suggestions,
        warnings=[_redact(str(w), secret) for w in raw_warn])


class AiAssistant:
    """Asistente enchufable. Transporte inyectable: urlopen/opener/http_client."""

    def __init__(self, config: Optional[AiConfig] = None, *,
                 urlopen: Optional[UrlopenFn] = None,
                 opener: Optional[Any] = None,
                 http_client: Optional[Any] = None) -> None:
        self.config = config or AiConfig()
        self._urlopen: UrlopenFn = urlopen or urllib.request.urlopen
        self._opener = opener
        self._http_client = http_client

    def analyze(self, project_or_schematic: Any, netlist: Optional[Netlist] = None,
                drc_report: Any = None, *, user_prompt: Optional[str] = None,
                prompt: Optional[str] = None) -> AiResponse:
        # `prompt` es alias retrocompatible de `user_prompt`.
        user_prompt = user_prompt if user_prompt is not None else prompt
        if self.config.mode == AiMode.HEURISTIC:
            return heuristic_analyze(project_or_schematic, netlist, drc_report,
                                     config=self.config, user_prompt=user_prompt)
        try:
            self._validate_remote()
            return self._analyze_remote(project_or_schematic, netlist, drc_report,
                                        user_prompt=user_prompt)
        except AiError as exc:
            return self._remote_failure(exc, project_or_schematic, netlist, drc_report,
                                        user_prompt=user_prompt)

    __call__ = analyze
    suggest = analyze
    review = analyze

    def test_connection(self, project_or_schematic: Any = None) -> AiResponse:
        """Prueba liviana de endpoint sin enviar contexto completo."""
        if self.config.mode == AiMode.HEURISTIC:
            return AiResponse(mode=AiMode.HEURISTIC,
                              summary="Modo heuristico: sin red que probar.")
        try:
            self._validate_remote()
            payload = {"model": self.config.model,
                       "messages": [{"role": "user", "content": "ping"}],
                       "temperature": 0, "max_tokens": 1}
            remote = self._post_json(payload)
            content = _extract_content(remote) if isinstance(remote, dict) else ""
            return AiResponse(mode=self.config.mode, model=self.config.model,
                              summary=f"Conexion OK ({self.config.mode.value}): respuesta recibida.")
        except AiError as exc:
            msg = _redact(str(exc), self.config.api_key)
            return AiResponse(mode=self.config.mode, model=self.config.model,
                              summary="Conexion IA no disponible.",
                              error=f"{exc.kind}: {msg}")

    def _validate_remote(self) -> None:
        if not self.config.resolved_endpoint:
            raise AiError("missing_endpoint",
                          "Falta endpoint/base_url para el modo remoto (local_openai/byok).")
        # Enforce HTTPS for remote endpoints (BYOK y local_openai).
        # Se permite http:// solo para localhost/127.0.0.1 en desarrollo.
        ep = self.config.resolved_endpoint
        if ep and not ep.startswith("https://"):
            if not (ep.startswith("http://127.0.0.1") or ep.startswith("http://localhost")):
                raise AiError("invalid_endpoint",
                              f"Endpoint inseguro: '{ep}'. Usá https:// para conexiones remotas. "
                              f"Para localhost usá http://127.0.0.1 o http://localhost.")
        if self.config.mode == AiMode.BYOK and not self.config.api_key:
            raise AiError("missing_api_key",
                          "Modo BYOK requiere api_key en AiConfig (sin hardcodear).")

    def _remote_failure(self, exc: AiError, project_or_schematic: Any,
                        netlist: Optional[Netlist], drc_report: Any,
                        user_prompt: Optional[str] = None) -> AiResponse:
        msg = _redact(str(exc), self.config.api_key)
        if self.config.fallback_to_heuristic:
            fb = heuristic_analyze(project_or_schematic, netlist, drc_report,
                                   config=self.config, user_prompt=user_prompt)
            fb.mode = self.config.mode
            fb.model = self.config.model
            fb.fallback_used = True
            fb.warnings = [f"Fallback heuristico tras error {exc.kind}: {msg}"] + list(fb.warnings)
            fb.error = None
            return fb
        return AiResponse(mode=self.config.mode, model=self.config.model,
                          summary="El asistente remoto no devolvio un resultado utilizable.",
                          suggestions=[], warnings=[], error=f"{exc.kind}: {msg}")

    def _post_json(self, payload: Dict[str, Any]) -> Any:
        cfg = self.config
        url = _chat_url(cfg.resolved_endpoint or "")
        body = json.dumps(payload, ensure_ascii=False, sort_keys=True).encode("utf-8")
        headers = {"Content-Type": "application/json", "Accept": "application/json"}
        if cfg.api_key:
            headers["Authorization"] = f"Bearer {cfg.api_key}"
        last_exc: Optional[AiError] = None
        for attempt in range(cfg.max_retries + 1):
            try:
                return self._send(url, body, headers)
            except AiError as exc:
                last_exc = exc
                if exc.kind in ("timeout", "connection_error") and attempt < cfg.max_retries:
                    continue
                raise
        raise last_exc or AiError("connection_error", "Sin respuesta del proveedor.")

    def _send(self, url: str, body: bytes, headers: Dict[str, str]) -> Any:
        cfg = self.config
        secret = cfg.api_key
        try:
            if self._http_client is not None:
                response = self._http_client.post(
                    url, json=json.loads(body.decode("utf-8")),
                    headers=headers, timeout=cfg.timeout_s)
                status = getattr(response, "status_code", None) or getattr(response, "status", None)
                if status is not None and int(status) >= 400:
                    raise AiError("http_error", f"El proveedor respondio HTTP {int(status)}.")
                if hasattr(response, "json"):
                    return response.json()
                raw = response.read() if hasattr(response, "read") else response.content
                return json.loads(raw.decode("utf-8") if isinstance(raw, (bytes, bytearray)) else str(raw))
            request = urllib.request.Request(url, data=body, headers=headers, method="POST")
            if self._opener is not None:
                opener = self._opener
                if callable(opener) and not hasattr(opener, "open"):
                    opener = opener()
                response = opener.open(request, timeout=cfg.timeout_s)
            else:
                response = self._urlopen(request, timeout=cfg.timeout_s)
            with response:
                raw = response.read()
            return json.loads(raw.decode("utf-8"))
        except AiError:
            raise
        except urllib.error.HTTPError as exc:
            raise AiError("http_error", "El proveedor respondio HTTP " + str(exc.code) + ".") from None
        except (TimeoutError, socket.timeout) as exc:
            raise AiError("timeout", _redact(f"Tiempo de espera agotado ({cfg.timeout_s}s): {exc}", secret)) from None
        except urllib.error.URLError as exc:
            reason = getattr(exc, "reason", exc)
            if isinstance(reason, (TimeoutError, socket.timeout)) or "timed out" in str(reason).lower():
                raise AiError("timeout", f"Tiempo de espera agotado ({cfg.timeout_s}s).") from None
            raise AiError("connection_error", _redact(f"Error de conexion con el proveedor: {reason}", secret)) from None
        except ValueError as exc:
            raise AiError("invalid_json", _redact(f"Respuesta del proveedor no es JSON valido: {exc}", secret)) from None
        except OSError as exc:
            raise AiError("connection_error", _redact(f"Error de conexion: {exc}", secret)) from None

    def _analyze_remote(self, project_or_schematic: Any, netlist: Optional[Netlist],
                        drc_report: Any, user_prompt: Optional[str] = None) -> AiResponse:
        cfg = self.config
        context = _build_context(project_or_schematic, netlist, drc_report)
        prompt_text = (user_prompt or "").strip()
        user_content = "Contexto KlinCAD (JSON):\n" + json.dumps(
            context, ensure_ascii=False, sort_keys=True)
        if prompt_text:
            user_content += f"\n\nConsulta del usuario: {prompt_text}"
        payload = {
            "model": cfg.model,
            "messages": [
                {"role": "system", "content": _SYSTEM_PROMPT},
                {"role": "user", "content": user_content},
            ],
            "temperature": 0,
        }
        remote = self._post_json(payload)
        content = _extract_content(remote)
        return _parse_remote_content(content, cfg.mode, cfg.model, cfg.api_key)


Assistant = AiAssistant
HeuristicAssistant = AiAssistant


def create_assistant(config: Optional[AiConfig] = None, **kwargs: Any) -> AiAssistant:
    return AiAssistant(config, **kwargs)


def analyze(project_or_schematic: Any, config: Optional[AiConfig] = None,
            netlist: Optional[Netlist] = None, drc_report: Any = None,
            user_prompt: Optional[str] = None, **kwargs: Any) -> AiResponse:
    prompt = kwargs.pop("prompt", None)
    return AiAssistant(config, **kwargs).analyze(
        project_or_schematic, netlist, drc_report,
        user_prompt=user_prompt if user_prompt is not None else prompt)
