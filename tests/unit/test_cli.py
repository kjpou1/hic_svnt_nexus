from pathlib import Path
from typing import Any

import pytest
import uvicorn

from hic_svnt_nexus.__main__ import main

EXAMPLE = str(Path(__file__).parents[2] / "config" / "nexus.example.toml")


def test_without_command_shows_identity(capsys: pytest.CaptureFixture[str]) -> None:
    main([])
    output = capsys.readouterr().out
    assert "Hic Svnt Nexus 0." in output
    assert "Same body. New brain. My rules." in output


@pytest.mark.parametrize(
    ("arguments", "host", "port"),
    [([], "127.0.0.1", 8000), (["--lan", "--port", "9000"], "0.0.0.0", 9000)],
)
def test_serve_binds_to_loopback_unless_lan_is_requested(
    monkeypatch: pytest.MonkeyPatch, arguments: list[str], host: str, port: int
) -> None:
    options: dict[str, Any] = {}
    monkeypatch.setattr(uvicorn, "run", lambda _app, **kwargs: options.update(kwargs))
    main(["serve", "--config", EXAMPLE, *arguments])
    assert (options["host"], options["port"], options["workers"]) == (host, port, 1)
    assert options["timeout_graceful_shutdown"] == 5


def test_serve_reports_missing_configuration(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    with pytest.raises(SystemExit):
        main(["serve", "--config", str(tmp_path / "absent.toml")])
    assert "configuration file not found" in capsys.readouterr().err
