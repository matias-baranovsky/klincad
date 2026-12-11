import argparse
import sys
import json
from pathlib import Path
from typing import Optional, List
from klincad import __version__
from klincad.io import load_project
from klincad.core import extract_netlist, get_symbol, get_footprint, list_symbols, list_footprints
from klincad.drc import run_drc, DrcConfig
from klincad.export import (
    generate_board_hw_h, export_board_hw, export_klinbench_bundle,
    export_bom_csv, export_bom_json,
    export_fabrication_summary, export_drill_report, export_fabrication_bundle,
    export_gerber_bundle, export_excellon
)

def create_parser():
    p = argparse.ArgumentParser(prog="klincad", description="KlinCAD CLI")
    p.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    s = p.add_subparsers(dest="command")
    s.add_parser("info").set_defaults(func=cmd_info)

    v = s.add_parser("validate", aliases=["check"])
    v.add_argument("project")
    v.set_defaults(func=cmd_validate)

    n = s.add_parser("netlist")
    n.add_argument("project")
    n.add_argument("--format", default="json")
    n.add_argument("--out", default=None)
    n.set_defaults(func=cmd_netlist)

    d = s.add_parser("drc")
    d.add_argument("project")
    d.add_argument("--min-clearance", type=float, default=None,
                   help="Default: reglas persistidas del proyecto (DesignRules)")
    d.add_argument("--strict", action="store_true")
    d.set_defaults(func=cmd_drc)

    lb = s.add_parser("lib")
    lbs = lb.add_subparsers(dest="lib_action")
    ll = lbs.add_parser("list")
    ll.add_argument("type", choices=["symbols", "footprints"])
    li = lbs.add_parser("inspect")
    li.add_argument("type", choices=["symbol", "footprint"])
    li.add_argument("name")
    lb.set_defaults(func=cmd_lib)

    ex = s.add_parser("export")
    exs = ex.add_subparsers(dest="export_type")
    bh = exs.add_parser("board-hw")
    bh.add_argument("project")
    bh.add_argument("--out", default=None)

    kb = exs.add_parser("klinbench")
    kb.add_argument("project")
    kb.add_argument("--out-dir", default=".")

    bm = exs.add_parser("bom")
    bm.add_argument("project")
    bm.add_argument("--format", default="csv")
    bm.add_argument("--out", default=None)

    fb = exs.add_parser("fab")
    fb.add_argument("project")
    fb.add_argument("--type", default="summary")
    fb.add_argument("--out", default=None)

    gb = exs.add_parser("gerber")
    gb.add_argument("project")
    gb.add_argument("--out-dir", default=".")
    gb.set_defaults(func=cmd_export)
    ex.set_defaults(func=cmd_export)

    ui = s.add_parser("ui", help="Abrir la interfaz grafica (requiere PySide6)")
    ui.add_argument("project", nargs="?", default=None)
    ui.set_defaults(func=cmd_ui)
    return p

def cmd_ui(args) -> int:
    """Lanza la GUI; el import de PySide6 es perezoso (CLI headless intacta)."""
    try:
        from klincad.ui.main_window import launch_ui
    except ImportError as e:
        print(f"Error: la GUI requiere PySide6 ({e}).", file=sys.stderr)
        return 2
    return launch_ui(args.project)

def cmd_info(args) -> int:
    print(f"KlinCAD v{__version__}")
    print("EDA liviano, determinista y funcional para mecatrónica y KlinNode.")
    return 0

def cmd_validate(args) -> int:
    try:
        proj = load_project(args.project)
        print(f"Proyecto '{proj.name}' cargado OK.")
        return 0
    except FileNotFoundError as e:
        print(f"Error: {e}", file=sys.stderr)
        return 2
    except Exception as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1

def cmd_netlist(args) -> int:
    try:
        proj = load_project(args.project)
        nl = extract_netlist(proj.schematic)
        out = json.dumps({"nets": [n.name for n in nl.nets]}, indent=2)
        if args.out:
            _p = Path(args.out); _p.parent.mkdir(parents=True, exist_ok=True); _p.write_text(out)
        else:
            print(out)
        return 0
    except FileNotFoundError as e:
        print(f"Error: {e}", file=sys.stderr)
        return 2
    except Exception as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1

def cmd_drc(args) -> int:
    try:
        proj = load_project(args.project)
        cfg = (DrcConfig(min_clearance_mm=args.min_clearance)
               if args.min_clearance is not None else None)
        rep = run_drc(proj, cfg)
        print(f"DRC errors={len(rep.errors)}, warnings={len(rep.warnings)}")
        if rep.errors or (args.strict and rep.warnings):
            return 1
        return 0
    except FileNotFoundError as e:
        print(f"Error: {e}", file=sys.stderr)
        return 2
    except Exception as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1

def cmd_lib(args) -> int:
    act = getattr(args, "lib_action", None)
    if not act:
        return 2
    if act == "list":
        for i in (list_symbols() if args.type == "symbols" else list_footprints()):
            print(i)
        return 0
    elif act == "inspect":
        try:
            print(get_symbol(args.name).name if args.type == "symbol" else get_footprint(args.name).name)
            return 0
        except KeyError as e:
            print(f"Error: {e}", file=sys.stderr)
            return 1
    return 2

def cmd_export(args) -> int:
    et = getattr(args, "export_type", None)
    if not et:
        return 2
    try:
        proj = load_project(args.project)
        if et == "board-hw":
            if args.out:
                export_board_hw(proj, args.out)
                res = f"Exportado a {args.out}"
            else:
                res = generate_board_hw_h(proj)
        elif et == "klinbench":
            b, m = export_klinbench_bundle(proj, args.out_dir)
            res = f"Bundle: {b}, {m}"
        elif et == "bom":
            res = export_bom_csv(proj) if args.format == "csv" else export_bom_json(proj)
        elif et == "gerber":
            files = export_gerber_bundle(proj, args.out_dir)
            res = f"Gerber bundle: {', '.join(files)}"
        elif et == "fab":
            ft = args.type
            if ft == "summary":
                res = export_fabrication_summary(proj)
            elif ft == "drill":
                res = export_drill_report(proj)
            else:
                files = export_fabrication_bundle(proj, args.out or ".")
                print(f"Bundle fab: {len(files)} files")
                return 0
        else:
            return 2

        if args.out and et != "board-hw" and et != "klinbench":
            _p = Path(args.out); _p.parent.mkdir(parents=True, exist_ok=True); _p.write_text(res)
        else:
            print(res)
        return 0
    except FileNotFoundError as e:
        print(f"Error: {e}", file=sys.stderr)
        return 2
    except Exception as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1

def main(argv: Optional[List[str]] = None) -> int:
    p = create_parser()
    args = p.parse_args(argv)
    return args.func(args) if hasattr(args, "func") else (p.print_help() or 0)

if __name__ == "__main__":
    sys.exit(main())
