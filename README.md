# KlinCAD

*([Español / Spanish](README.es.md))*

KlinCAD is a lightweight, deterministic, functional EDA tool (schematic capture + 2-layer PCB) in Python, oriented to mechatronics, control and the **KlinNode** ecosystem (`Klin-RTOS`, `Klinedge`, `KlinCtrl`, `KlinBus`, `KlinBench`). The deterministic headless core needs no network; the PySide6 GUI and the optional AI assistant are thin, pluggable layers on top of it.

## Layered Architecture

1. **Core (`klincad/core/`, `klincad/io/`, `klincad/drc/`, `klincad/export/`, `klincad/cli.py`)**:
   - Typed model (`model.py`): `Project` (schematic + optional board + `DesignRules`), `Component`, `Wire`, `NetLabel`, `PcbBoard`, `PlacedFootprint`, `Track`, `Via`, `CopperZone`; semantic `ControlRole` values (`ADC`, `PWM`, `ENC`, `BUS`, `PWR`, `TEST`, `GPIO`, ...).
   - Built-in library (`library.py`): 51 symbols and 33 footprints (categories such as `Potencia`, `Sensado`, `Comunicaciones`, `Control`, `Test`), with search by text/category/role.
   - Netlist (`netlist.py`): `extract_netlist` builds ordered nets and reports `NET_COLLISION`, `CONTROL_ROLE_CONFLICT` and floating pins.
   - Deterministic JSON I/O (`io/project_io.py`): stable, diff-friendly serialization (`sort_keys`, sorted lists); missing `design_rules` falls back to defaults.
   - DRC (`drc/engine.py`): `run_drc` with persisted rules or explicit `DrcConfig`; codes include `FLOATING_PIN`, `TRACK_WIDTH_TOO_SMALL`, `VIA_DIAMETER_TOO_SMALL`, `VIA_DRILL_TOO_BIG`, `VIA_DRILL_TOO_SMALL`, `CLEARANCE_INSUFFICIENT_TRACK_PAD`, `POWER_PROXIMITY` and `POWER_VOLTAGE_DROP_WARNING`.
   - Exports (`export/`): C99 `board_hw.h` + KlinBench manifest (`board_hw.py`), BOM CSV/JSON (`bom.py`), and fabrication summary, drill report, minimal deterministic Gerber RS-274X (`F_CU`/`B_CU`) and Excellon drill file (`fabrication.py`). No autorouter.
   - CLI (`cli.py`, `python -m klincad`): `info`, `validate`/`check`, `netlist`, `drc`, `lib list|inspect`, `export board-hw|klinbench|bom|fab|gerber`, and `ui` (lazy PySide6 import).

2. **AI Assistant (`klincad/ai/`)**:
   - Always optional and pluggable; never blocks offline use and never mutates the canonical model.
   - Modes: `heuristic` (offline, stdlib only), `local_openai` (local OpenAI-compatible endpoint, default model `llama3.1`), and `byok` (bring your own key/endpoint, default model `gpt-4o-mini`), with optional heuristic fallback.
   - The BYOK API key lives **only in memory** (password field in the panel): it is never persisted to the project JSON, logged, or included in exported files.

3. **Graphical Interface (`klincad/ui/`)**:
   - Thin PySide6 layer: schematic editor (symbol palette with filter/category, wires, net labels, grid/snap, undo/redo, copy/cut/paste) and PCB editor (2-layer `F_CU`/`B_CU`, footprints, tracks, vias, copper zones, layer flip).
   - Properties and DRC panels, plus an AI panel that runs queries via `QThreadPool` so the UI never blocks.
   - ES/EN interface language (`i18n.py`, `Language.ES`/`Language.EN`) switchable live from the View menu.


## Repository Layout

```text
.
├── klincad/            # Python package (core + io + drc + export + ai + ui + cli)
│   ├── core/           # Typed model, built-in library, netlist (model.py, library.py, netlist.py)
│   ├── io/             # Deterministic JSON project I/O (project_io.py)
│   ├── drc/            # Design-rule checks (engine.py)
│   ├── export/         # board_hw.h/KlinBench, BOM, fabrication/Gerber/Excellon
│   ├── ai/             # Optional assistant: heuristic / local_openai / byok (assistant.py)
│   ├── ui/             # Thin PySide6 GUI: editors, panels, i18n ES/EN, theme
│   ├── cli.py          # Headless CLI (python -m klincad)
│   └── __main__.py     # Module entry point
├── examples/           # Deterministic KlinNode example (klinnode.py, headless)
├── libs/               # Placeholder for user libraries (.gitkeep)
├── tests/              # pytest suite (24 test modules: core, io, drc, export, ai, ui, cli)
├── pyproject.toml      # Package metadata (klincad 0.1.0, MIT, PySide6>=6.0.0, Python>=3.8)
└── README.md           # This file (see README.es.md for Spanish)
```

## Constraints and Standards

- **Deterministic core**: same input produces the same output bytes; stable key/list ordering for clean Git diffs.
- **Layer separation**: `klincad/core/`, `klincad/io/`, `klincad/drc/` and `klincad/export/` have no mandatory PySide6, network or AI dependency; the GUI delegates validation, serialization, DRC and export to the core.
- **Typed model**: explicit validation with exceptions instead of silent failures or opaque dictionaries.
- **No secret persistence**: API keys are memory-only and never written to project files, logs or exports.
- **Honest scope**: no autorouter and no claim of production-ready PCB routing; PCB editing is a working base/initial implementation (see Current Status).

## Current Status and Next Steps

- **Functional base with tests**:
  - Schematic capture (components, wires, net labels), netlist extraction, JSON round-trip and persisted `DesignRules`.
  - DRC over netlist and board geometry, with findings surfaced in CLI and GUI.
  - Exports: `board_hw.h`, KlinBench manifest, BOM CSV/JSON, fabrication summary, drill report, minimal Gerber and Excellon.
  - Example `examples/klinnode.py` builds a complete deterministic KlinNode project (80x60 mm, 2-layer) without PySide6.
- **PCB mode: initial base under development**:
  - Interactive placement of footprints/tracks/vias/zones on `F_CU`/`B_CU` with grid/snap and DRC refresh exists, but there is **no autorouter** and routing/manufacturing output should be treated as a base to validate, not a finished fabrication flow.
- **Next steps**: keep hardening the PCB editor and DRC coverage, and expand fabrication export fidelity before claiming production readiness.

## Building and Running Tests

Requires Python >= 3.8 (developed and verified with the project `.venv`, Python 3.12) and PySide6 for the GUI only; the core and CLI run headless.

- **Install (editable) and run the GUI**:
  ```bash
  .venv/bin/python -m pip install -e ".[dev]"
  .venv/bin/python -m klincad ui
  ```
- **CLI**:
  ```bash
  .venv/bin/python -m klincad --help
  .venv/bin/python -m klincad --version
  .venv/bin/python -m klincad info
  .venv/bin/python -m klincad validate my_project.json
  .venv/bin/python -m klincad drc my_project.json
  .venv/bin/python -m klincad export bom my_project.json --format csv
  ```
- **Running tests**:
  ```bash
  QT_QPA_PLATFORM=offscreen .venv/bin/python -m pytest -q
  ```



