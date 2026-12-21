"""Live-Paketname: bughunt darf nicht absolut `code_intel` importieren."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]


def test_bughunt_imports_and_registers_under_foreign_package_name() -> None:
    script = r"""
import importlib.util
import sys
from pathlib import Path

root = Path.cwd()
name = "agentiker_code_intel_live"
spec = importlib.util.spec_from_file_location(
    name, root / "__init__.py", submodule_search_locations=[str(root)]
)
assert spec and spec.loader
mod = importlib.util.module_from_spec(spec)
sys.modules[name] = mod
spec.loader.exec_module(mod)

from agentiker_code_intel_live.bughunt import bughunt_hooks
assert hasattr(bughunt_hooks, "on_post_tool_call")

class Target:
    def __init__(self):
        self.tools = []
    def register_tool(self, **kwargs):
        self.tools.append(kwargs["name"])

target = Target()
mod._register_bughunt(target)
assert len(target.tools) == 14, target.tools
print("OK")
"""
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    result = subprocess.run(
        [sys.executable, "-c", script],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        timeout=60,
        env=env,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "OK" in result.stdout
