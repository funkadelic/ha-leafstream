import importlib
import subprocess
import sys
from pathlib import Path

import pytest

PROBE = Path(__file__).parents[1] / "scripts" / "probe_controller.py"


def test_probe_selftest_passes() -> None:
    result = subprocess.run([sys.executable, str(PROBE), "--selftest"], capture_output=True, text=True, check=False)
    assert result.returncode == 0, result.stderr
    assert "selftest: ok" in result.stdout


def test_token_on_the_command_line_warns(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    """Passing the token on the command line warns and points at --token-env."""
    monkeypatch.syspath_prepend(str(PROBE.parent))
    monkeypatch.delenv("LEAFSTREAM_HOST", raising=False)
    probe = importlib.import_module("probe_controller")

    assert probe.main(["--token", "t"]) == 2
    assert "--token-env" in capsys.readouterr().err
    assert probe.main([]) == 2
    assert "--token-env" not in capsys.readouterr().err
