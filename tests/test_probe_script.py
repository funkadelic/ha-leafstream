import subprocess
import sys
from pathlib import Path

PROBE = Path(__file__).parents[1] / "scripts" / "probe_controller.py"


def test_probe_selftest_passes() -> None:
    result = subprocess.run([sys.executable, str(PROBE), "--selftest"], capture_output=True, text=True, check=False)
    assert result.returncode == 0, result.stderr
    assert "selftest: ok" in result.stdout


def test_stream_probe_selftest_passes() -> None:
    probe = PROBE.with_name("probe_stream.py")
    result = subprocess.run([sys.executable, str(probe), "--selftest"], capture_output=True, text=True, check=False)
    assert result.returncode == 0, result.stderr
    assert "selftest: ok" in result.stdout
