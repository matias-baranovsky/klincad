import sys
import json
import pytest
from pathlib import Path
from klincad.cli import main
from klincad.core import Project, Schematic, Component, Pin, ElectricalType, PcbBoard, Track, Point2D, BoardLayer
from klincad.io import save_project


@pytest.fixture
def sample_project_file(tmp_path) -> Path:
    proj = Project(
        name="TestProj",
        schematic=Schematic(
            components=[
                Component(ref="R1", symbol_name="R", value="10k", pins=[Pin(number="1", name="1", electrical_type=ElectricalType.PASSIVE), Pin(number="2", name="2", electrical_type=ElectricalType.PASSIVE)])
            ]
        ),
        board=PcbBoard(width_mm=50.0, height_mm=50.0)
    )
    p = tmp_path / "test.klincad"
    save_project(proj, p)
    return p


@pytest.fixture
def bad_drc_project_file(tmp_path) -> Path:
    proj = Project(
        name="BadProj",
        schematic=Schematic(
            components=[
                Component(ref="U1", symbol_name="MCU", pins=[Pin(number="1", name="VCC", electrical_type=ElectricalType.POWER)])
            ]
        ),
        board=PcbBoard(
            width_mm=50.0,
            height_mm=50.0,
            tracks=[Track(start=Point2D(0, 0), end=Point2D(1, 1), width_mm=0.05, layer=BoardLayer.F_CU)]
        )
    )
    p = tmp_path / "bad.klincad"
    save_project(proj, p)
    return p


def test_cli_validate_success(sample_project_file, capsys):
    code = main(["validate", str(sample_project_file)])
    assert code == 0
    captured = capsys.readouterr()
    assert "cargado OK" in captured.out


def test_cli_validate_not_found(tmp_path):
    code = main(["validate", str(tmp_path / "nonexistent.klincad")])
    assert code == 2


def test_cli_netlist(sample_project_file, capsys):
    code = main(["netlist", str(sample_project_file)])
    assert code == 0
    captured = capsys.readouterr()
    assert "nets" in captured.out


def test_cli_netlist_export(sample_project_file, tmp_path):
    out_file = tmp_path / "netlist.json"
    code = main(["netlist", str(sample_project_file), "--out", str(out_file)])
    assert code == 0
    assert out_file.exists()


def test_cli_drc_clean(sample_project_file, capsys):
    code = main(["drc", str(sample_project_file)])
    assert code == 0
    captured = capsys.readouterr()
    assert "DRC errors=0" in captured.out


def test_cli_drc_error(bad_drc_project_file, capsys):
    code = main(["drc", str(bad_drc_project_file)])
    assert code == 1


def test_cli_lib_list(capsys):
    code = main(["lib", "list", "symbols"])
    assert code == 0
    captured = capsys.readouterr()
    assert len(captured.out.strip()) > 0


def test_cli_lib_inspect(capsys):
    code = main(["lib", "inspect", "symbol", "R"])
    assert code == 0
    captured = capsys.readouterr()
    assert "R" in captured.out


def test_cli_export_board_hw(sample_project_file, capsys):
    code = main(["export", "board-hw", str(sample_project_file)])
    assert code == 0
    captured = capsys.readouterr()
    assert "#ifndef" in captured.out or "KLINCAD" in captured.out


def test_cli_export_bom(sample_project_file, capsys):
    code = main(["export", "bom", str(sample_project_file), "--format", "csv"])
    assert code == 0
    captured = capsys.readouterr()
    assert "References" in captured.out or "Quantity" in captured.out

