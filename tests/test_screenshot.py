import pytest

from ly_lock import cli
from ly_lock.config import Config
from ly_lock.console import find_font
from ly_lock.screenshot import render_screenshot


def test_headless_screenshot_cli(tmp_path):
    try:
        find_font()
    except FileNotFoundError:
        pytest.skip("no console fonts installed")

    out1 = tmp_path / "shot.png"
    render_screenshot(Config({"animation": "tokyo"}), str(out1), width=320, height=180, bare=True)
    assert out1.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"

    out2 = tmp_path / "cli.png"
    rc = cli.main(
        [
            "--no-user-config",
            "--animation",
            "plankton",
            "--bare",
            "--screenshot-size",
            "320x180",
            "--screenshot",
            str(out2),
        ]
    )
    assert rc == 0
    assert out2.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"
