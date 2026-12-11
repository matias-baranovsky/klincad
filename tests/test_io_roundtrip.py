import hashlib
import json
from pathlib import Path
import pytest

from klincad.core.model import (
    BoardLayer,
    Component,
    ControlRole,
    CopperZone,
    ElectricalType,
    Footprint,
    NetLabel,
    Pad,
    PcbBoard,
    Pin,
    PlacedFootprint,
    Point2D,
    Project,
    Schematic,
    Track,
    Via,
    Wire,
)
from klincad.io.project_io import load_project, save_project


def create_sample_project() -> Project:
    pin_enc = Pin(number="1", name="ENC_A", electrical_type=ElectricalType.INPUT, role=ControlRole.ENC)
    pin_pwr = Pin(number="2", name="PWR", electrical_type=ElectricalType.POWER, role=ControlRole.PWR)

    comp = Component(
        ref="U1",
        symbol_name="KlinNode_MCU",
        value="STM32",
        footprint_name="QFP-32",
        position=Point2D(10.0, 15.0),
        rotation_deg=45.0,
        pins=[pin_enc, pin_pwr],
        attributes={"Manufacturer": "KlinCorp", "MPN": "KN-MCU-32"},
    )

    schematic = Schematic(
        title="Test KlinNode System",
        components=[comp],
        wires=[Wire(start=Point2D(0.0, 0.0), end=Point2D(10.0, 0.0), net_name="ENC_A")],
        net_labels=[NetLabel(name="ENC_A", position=Point2D(10.0, 0.0), role=ControlRole.ENC)],
    )

    pad1 = Pad(number="1", position=Point2D(-5.0, 0.0), width_mm=1.5, height_mm=0.8)
    pad2 = Pad(number="2", position=Point2D(5.0, 0.0), width_mm=1.6, height_mm=1.6, drill_mm=0.8, layer=BoardLayer.THRU_HOLE)
    fp = Footprint(name="QFP-32", description="Test footprint", pads=[pad1, pad2])

    placed_fp = PlacedFootprint(ref="U1", footprint=fp, position=Point2D(10.0, 15.0), layer=BoardLayer.F_CU)

    zone_points = [
        Point2D(0.0, 0.0),
        Point2D(80.0, 0.0),
        Point2D(80.0, 60.0),
        Point2D(0.0, 60.0),
    ]

    board = PcbBoard(
        width_mm=80.0,
        height_mm=60.0,
        footprints=[placed_fp],
        tracks=[Track(start=Point2D(10.0, 15.0), end=Point2D(20.0, 15.0), width_mm=0.3, layer=BoardLayer.F_CU, net_name="ENC_A")],
        vias=[Via(position=Point2D(20.0, 15.0), diameter_mm=0.8, drill_mm=0.4, net_name="ENC_A")],
        copper_zones=[CopperZone(layer=BoardLayer.B_CU, points=zone_points, net_name="GND", clearance_mm=0.25)],
    )

    return Project(name="TestKlinNodeProject", schematic=schematic, board=board, version="0.1.0")


def test_roundtrip_project(tmp_path):
    proj = create_sample_project()
    file_path = tmp_path / "test_project.klincad"

    save_project(proj, file_path)
    assert file_path.exists()

    loaded_proj = load_project(file_path)

    assert loaded_proj.name == proj.name
    assert loaded_proj.version == proj.version
    assert loaded_proj.schematic.title == proj.schematic.title
    assert len(loaded_proj.schematic.components) == len(proj.schematic.components)
    assert loaded_proj.schematic.components[0].ref == proj.schematic.components[0].ref
    assert loaded_proj.schematic.components[0].attributes["MPN"] == "KN-MCU-32"
    assert loaded_proj.schematic.components[0].pins[0].role == ControlRole.ENC

    assert loaded_proj.board is not None
    assert loaded_proj.board.width_mm == proj.board.width_mm
    assert len(loaded_proj.board.footprints) == len(proj.board.footprints)
    assert len(loaded_proj.board.tracks) == len(proj.board.tracks)
    assert len(loaded_proj.board.vias) == len(proj.board.vias)
    assert len(loaded_proj.board.copper_zones) == len(proj.board.copper_zones)
    assert loaded_proj.board.copper_zones[0].net_name == "GND"


def test_determinism_byte_for_byte(tmp_path):
    proj = create_sample_project()
    file1 = tmp_path / "proj1.klincad"
    file2 = tmp_path / "proj2.klincad"

    save_project(proj, file1)
    save_project(proj, file2)

    content1 = file1.read_bytes()
    content2 = file2.read_bytes()

    assert content1 == content2
    hash1 = hashlib.sha256(content1).hexdigest()
    hash2 = hashlib.sha256(content2).hexdigest()
    assert hash1 == hash2


def test_load_nonexistent_file(tmp_path):
    nonexistent = tmp_path / "does_not_exist.klincad"
    with pytest.raises(FileNotFoundError):
        load_project(nonexistent)


def test_load_invalid_json(tmp_path):
    bad_json_file = tmp_path / "bad.klincad"
    bad_json_file.write_text("{ invalid json ...", encoding="utf-8")
    with pytest.raises(ValueError, match="formato JSON válido"):
        load_project(bad_json_file)


def test_load_invalid_domain_data(tmp_path):
    invalid_domain_file = tmp_path / "invalid_domain.klincad"
    invalid_data = {
        "name": "Broken",
        "version": "0.1.0",
        "schematic": {"title": "T", "components": [], "wires": [], "net_labels": []},
        "board": {"width_mm": -10.0, "height_mm": 50.0, "footprints": [], "tracks": [], "vias": [], "copper_zones": []},
    }
    invalid_domain_file.write_text(json.dumps(invalid_data), encoding="utf-8")
    with pytest.raises(ValueError, match="Datos de dominio inválidos"):
        load_project(invalid_domain_file)
