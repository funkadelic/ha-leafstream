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


def test_stream_probe_selftest_passes() -> None:
    probe = PROBE.with_name("probe_stream.py")
    result = subprocess.run([sys.executable, str(probe), "--selftest"], capture_output=True, text=True, check=False)
    assert result.returncode == 0, result.stderr
    assert "selftest: ok" in result.stdout


def test_length_abort_stops_the_run(monkeypatch: pytest.MonkeyPatch) -> None:
    """A /length mismatch in one step runs no later step and exits nonzero."""
    monkeypatch.syspath_prepend(str(PROBE.parent))
    import probe_stream

    paths: list[str] = []

    def request(self: object, method: str, path: str, body: object = None, **kwargs: object) -> dict[str, object]:
        paths.append(path)
        return {"body": {"numLEDs": 9}}

    monkeypatch.setattr(probe_stream.Recorder, "request", request)
    monkeypatch.setattr(probe_stream, "_write_outputs", lambda rec, args: 0)
    code = probe_stream.main(["--host", "192.0.2.1", "--token", "t", "--steps", "delta_hold,fps"])
    assert (code, paths) == (1, ["/length"])


@pytest.mark.parametrize("name", ["probe_controller", "probe_stream"])
def test_token_on_the_command_line_warns(name: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    """Passing the token on the command line warns and points at --token-env."""
    monkeypatch.syspath_prepend(str(PROBE.parent))
    monkeypatch.delenv("LEAFSTREAM_HOST", raising=False)
    probe = importlib.import_module(name)

    assert probe.main(["--token", "t"]) == 2
    assert "--token-env" in capsys.readouterr().err
    assert probe.main([]) == 2
    assert "--token-env" not in capsys.readouterr().err
