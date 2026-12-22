"""Smoke-Test fuer dashboard/app.js und dashboard/manifest.json.

Prueft ohne Browser: IIFE laeuft unter einem Stub-SDK, registriert sich unter
"agentiker-code-intel", und die Komponente rendert einen Baum (Lade-Zustand).
Node muss vorhanden sein (auf dem Host ja; sonst skip).
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

PLUGIN_DIR = Path(__file__).resolve().parent.parent
if str(PLUGIN_DIR.parent) not in sys.path:
    sys.path.insert(0, str(PLUGIN_DIR.parent))

APP_JS = PLUGIN_DIR / "dashboard" / "app.js"
MANIFEST = PLUGIN_DIR / "dashboard" / "manifest.json"

NODE_SCRIPT = r"""
const fs = require("fs");
const path = process.env.CI_APP_JS;
let registered = null;
const h = (type, props, ...children) => ({ type, props, children });
const noop = () => {};
global.window = {
  __HERMES_PLUGIN_SDK__: {
    React: { createElement: h },
    hooks: { useState: (init) => [init, noop], useEffect: noop, useCallback: (fn) => fn },
    components: new Proxy({}, { get: () => function () { return null; } }),
    fetchJSON: () => Promise.resolve({}),
  },
  __HERMES_PLUGINS__: { register: (name, comp) => { registered = { name, comp }; } },
};
eval(fs.readFileSync(path, "utf8"));
if (!registered) throw new Error("kein register()");
if (registered.name !== "agentiker-code-intel") throw new Error("falscher Name: " + registered.name);
const tree = registered.comp();
if (!tree || typeof tree !== "object") throw new Error("kein Baum");
process.stdout.write(JSON.stringify({ name: registered.name, ok: true }));
"""


def test_manifest_fields():
    data = json.loads(MANIFEST.read_text(encoding="utf-8"))
    assert data["name"] == "agentiker-code-intel"  # muss in plugins.enabled stehen (API-Gate)
    assert data["entry"] == "app.js"
    assert data["api"] == "plugin_api.py"
    assert data["tab"]["path"] == "/code-intel"
    assert data["version"] == (PLUGIN_DIR / "VERSION").read_text(encoding="utf-8").strip()
    assert (PLUGIN_DIR / "dashboard" / data["entry"]).is_file()
    assert (PLUGIN_DIR / "dashboard" / data["api"]).is_file()
    # Kein dist/: plugin-deploy schliesst "dist" beim Staging aus
    assert "dist" not in data["entry"].split("/")


def test_app_js_registers_and_renders_with_stub_sdk():
    if shutil.which("node") is None:
        pytest.skip("node nicht installiert")
    done = subprocess.run(["node", "--check", str(APP_JS)], capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    run = subprocess.run(["node", "-e", NODE_SCRIPT], capture_output=True, text=True,
                         env={**os.environ, "CI_APP_JS": str(APP_JS)})
    assert run.returncode == 0, run.stderr
    assert json.loads(run.stdout) == {"name": "agentiker-code-intel", "ok": True}
