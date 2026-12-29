"""CPU-only WebMCP contract suite; no running server or browser required."""

import shutil
import subprocess
from pathlib import Path

import pytest


def test_webmcp_browser_contracts():
    node = shutil.which("node")
    if node is None:
        pytest.skip("WebMCP JavaScript contract tests require Node.js 20 or newer")
    root = Path(__file__).resolve().parents[1]
    result = subprocess.run(
        [node, "--test", "tests/test_webmcp_bridge.cjs"],
        cwd=root,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
