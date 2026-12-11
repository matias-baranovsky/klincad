# KlinCAD

*([English / Inglés](README.md))*

KlinCAD es una herramienta EDA liviana, determinista y funcional (captura esquemática + PCB de 2 capas) en Python, orientada a mecatrónica, control y el ecosistema **KlinNode** (`Klin-RTOS`, `Klinedge`, `KlinCtrl`, `KlinBus`, `KlinBench`). El núcleo determinista *headless* no necesita red; la GUI PySide6 y el asistente IA opcional son capas delgadas y enchufables sobre él.

## Arquitectura en Capas

1. **Núcleo (`klincad/core/`, `klincad/io/`, `klincad/drc/`, `klincad/export/`, `klincad/cli.py`)**:
   - Modelo tipado (`model.py`): `Project` (esquemático + placa opcional + `DesignRules`), `Component`, `Wire`, `NetLabel`, `PcbBoard`, `PlacedFootprint`, `Track`, `Via`, `CopperZone`; valores semánticos `ControlRole` (`ADC`, `PWM`, `ENC`, `BUS`, `PWR`, `TEST`, `GPIO`, ...).
   - Biblioteca incorporada (`library.py`): 51 símbolos y 33 footprints (categorías como `Potencia`, `Sensado`, `Comunicaciones`, `Control`, `Test`), con búsqueda por texto/categoría/rol.
   - Netlist (`netlist.py`): `extract_netlist` construye nets ordenadas y reporta `NET_COLLISION`, `CONTROL_ROLE_CONFLICT` y pines flotantes.
   - E/S JSON determinista (`io/project_io.py`): serialización estable y amigable para Git (`sort_keys`, listas ordenadas); `design_rules` ausente usa valores por defecto.
   - DRC (`drc/engine.py`): `run_drc` con reglas persistidas o `DrcConfig` explícita; códigos como `FLOATING_PIN`, `TRACK_WIDTH_TOO_SMALL`, `VIA_DIAMETER_TOO_SMALL`, `VIA_DRILL_TOO_BIG`, `VIA_DRILL_TOO_SMALL`, `CLEARANCE_INSUFFICIENT_TRACK_PAD`, `POWER_PROXIMITY` y `POWER_VOLTAGE_DROP_WARNING`.
   - Exportaciones (`export/`): `board_hw.h` en C99 + manifiesto KlinBench (`board_hw.py`), BOM CSV/JSON (`bom.py`), y resumen de fabricación, reporte de taladros, Gerber RS-274X mínimo determinista (`F_CU`/`B_CU`) y archivo Excellon (`fabrication.py`). Sin autorouter.
   - CLI (`cli.py`, `python -m klincad`): `info`, `validate`/`check`, `netlist`, `drc`, `lib list|inspect`, `export board-hw|klinbench|bom|fab|gerber` y `ui` (importación perezosa de PySide6).

2. **Asistente IA (`klincad/ai/`)**:
   - Siempre opcional y enchufable; nunca bloquea el uso offline ni muta el modelo canónico.
   - Modos: `heuristic` (offline, solo stdlib), `local_openai` (endpoint local compatible con OpenAI, modelo por defecto `llama3.1`) y `byok` (*bring your own key*, modelo por defecto `gpt-4o-mini`), con fallback heurístico opcional.
   - La API key BYOK vive **solo en memoria** (campo con contraseña en el panel): nunca se persiste en el JSON del proyecto, ni se loguea, ni se incluye en exportaciones.

3. **Interfaz gráfica (`klincad/ui/`)**:
   - Capa delgada PySide6: editor de esquemático (paleta de símbolos con filtro/categoría, cables, etiquetas de net, grilla/snap, deshacer/rehacer, copiar/cortar/pegar) y editor PCB (2 capas `F_CU`/`B_CU`, footprints, pistas, vías, zonas de cobre, cambio de capa).
   - Paneles de propiedades y DRC, más un panel IA que ejecuta consultas vía `QThreadPool` para no bloquear la UI.
   - Idioma de interfaz ES/EN (`i18n.py`, `Language.ES`/`Language.EN`) cambiable en caliente desde el menú Ver.

## Estructura del repositorio

```text
.
├── klincad/            # Paquete Python (core + io + drc + export + ai + ui + cli)
│   ├── core/           # Modelo tipado, biblioteca incorporada, netlist (model.py, library.py, netlist.py)
│   ├── io/             # E/S JSON determinista de proyectos (project_io.py)
│   ├── drc/            # Verificación de reglas de diseño (engine.py)
│   ├── export/         # board_hw.h/KlinBench, BOM, fabricación/Gerber/Excellon
│   ├── ai/             # Asistente opcional: heuristic / local_openai / byok (assistant.py)
│   ├── ui/             # GUI PySide6 delgada: editores, paneles, i18n ES/EN, tema
│   ├── cli.py          # CLI headless (python -m klincad)
│   └── __main__.py     # Punto de entrada del módulo
├── examples/           # Ejemplo KlinNode determinista (klinnode.py, headless)
├── libs/               # Espacio para bibliotecas de usuario (.gitkeep)
├── tests/              # Suite pytest (24 módulos: core, io, drc, export, ai, ui, cli)
├── pyproject.toml      # Metadatos del paquete (klincad 0.1.0, MIT, PySide6>=6.0.0, Python>=3.8)
└── README.md           # Archivo principal en inglés (ver README.es.md)
```

## Restricciones y Estándares

- **Núcleo determinista**: la misma entrada produce siempre los mismos bytes de salida; orden estable de claves/listas para *diffs* limpios en Git.
- **Separación de capas**: `klincad/core/`, `klincad/io/`, `klincad/drc/` y `klincad/export/` no dependen obligatoriamente de PySide6, red ni IA; la GUI delega validación, serialización, DRC y exportación al núcleo.
- **Modelo tipado**: validación explícita con excepciones, sin fallos silenciosos ni diccionarios opacos.
- **Sin persistencia de secretos**: las API keys viven solo en memoria y nunca se escriben en archivos de proyecto, logs ni exportaciones.
- **Alcance honesto**: sin autorouter ni promesas de ruteo PCB listo para producción; la edición PCB es una base funcional/inicial (ver Estado actual).

## Estado Actual y Próximos Pasos

- **Base funcional con pruebas**:
  - Captura esquemática (componentes, cables, etiquetas de net), extracción de netlist, ida y vuelta JSON y `DesignRules` persistidas.
  - DRC sobre netlist y geometría de placa, con hallazgos visibles en CLI y GUI.
  - Exportaciones: `board_hw.h`, manifiesto KlinBench, BOM CSV/JSON, resumen de fabricación, reporte de taladros, Gerber mínimo y Excellon.
  - El ejemplo `examples/klinnode.py` construye un proyecto KlinNode completo y determinista (80x60 mm, 2 capas) sin PySide6.
- **Modo PCB: base inicial en desarrollo**:
  - Existe colocación interactiva de footprints/pistas/vías/zonas en `F_CU`/`B_CU` con grilla/snap y refresco de DRC, pero **no hay autorouter** y la salida de ruteo/fabricación debe tratarse como base a validar, no como flujo de fabricación terminado.
- **Próximos pasos**: seguir endureciendo el editor PCB y la cobertura DRC, y ampliar la fidelidad de exportación de fabricación antes de reclamar preparación para producción.

## Compilación y Ejecución de Pruebas

Requiere Python >= 3.8 (desarrollado y verificado con el `.venv` del proyecto, Python 3.12) y PySide6 solo para la GUI; núcleo y CLI corren *headless*.

- **Instalación (editable) y GUI**:
  ```bash
  .venv/bin/python -m pip install -e ".[dev]"
  .venv/bin/python -m klincad ui
  ```
- **CLI**:
  ```bash
  .venv/bin/python -m klincad --help
  .venv/bin/python -m klincad --version
  .venv/bin/python -m klincad info
  .venv/bin/python -m klincad validate mi_proyecto.json
  .venv/bin/python -m klincad drc mi_proyecto.json
  .venv/bin/python -m klincad export bom mi_proyecto.json --format csv
  ```
- **Ejecución de pruebas**:
  ```bash
  QT_QPA_PLATFORM=offscreen .venv/bin/python -m pytest -q
  ```

