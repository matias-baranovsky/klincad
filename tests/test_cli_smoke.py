import sys
import subprocess
import pytest
from klincad import __version__
from klincad.cli import main


def test_version_constant():
    assert __version__ == "0.1.0"


def test_cli_help(capsys):
    with pytest.raises(SystemExit) as excinfo:
        main(["--help"])
    # argparse --help typically exits with 0
    assert excinfo.value.code == 0
    captured = capsys.readouterr()
    assert "KlinCAD" in captured.out or "KlinCAD" in captured.err


def test_cli_version(capsys):
    with pytest.raises(SystemExit) as excinfo:
        main(["--version"])
    assert excinfo.value.code == 0
    captured = capsys.readouterr()
    assert __version__ in captured.out or __version__ in captured.err


def test_cli_info(capsys):
    exit_code = main(["info"])
    assert exit_code == 0
    captured = capsys.readouterr()
    assert f"KlinCAD v{__version__}" in captured.out
    assert "mechatrónica" in captured.out.lower() or "klinnode" in captured.out.lower()


def test_python_m_klincad_execution():
    cmd = [sys.executable, "-m", "klincad", "info"]
    result = subprocess.run(cmd, capture_output=True, text=True)
    assert result.returncode == 0
    assert f"KlinCAD v{__version__}" in result.stdout
