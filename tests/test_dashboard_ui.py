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
const META = (value, extra) => Object.assign(
  { value: value, source: "config", type: "bool", live: true, label: "", description: "", env: "", choices: [] },
  extra || {}
);
const eager = process.env.CI_EAGER || "code_search,code_lsp";
const SETTINGS = {
  grep_guard: META(process.env.CI_MASTER === "off" ? false : true, { label: "LABEL_grep_guard", description: "d1" }),
  read_file_guard: META(true, { label: "LABEL_read_file_guard", description: "d2" }),
  search_files_guard: META(false, { label: "LABEL_search_files_guard", description: "d3" }),
  policy_enforce: META(true, { label: "LABEL_policy_enforce", description: "d4" }),
  transform_enabled: META(true, { label: "LABEL_transform_enabled", description: "d5" }),
  eager_tools: META(eager, { type: "str", live: false, label: "LABEL_eager_tools", description: "d6" }),
  ticket_ttl_min: META("45", { type: "str", label: "LABEL_ticket_ttl_min", description: "d7" }),
  log_level: META("WARNING", { type: "str", live: false, label: "LABEL_log_level", description: "d8",
    choices: ["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] }),
  backup_dir: META("", { type: "str", label: "LABEL_backup_dir", description: "d9" }),
};
const envKeys = (process.env.CI_ENV || "").split(",").filter(Boolean);
for (const k of envKeys) { if (SETTINGS[k]) SETTINGS[k].source = "env"; }
const STATUS = {
  version: "0.0.0",
  settings: SETTINGS,
  readonly: { namespaces: true, tool_profile: "all" },
  usage: { available: true, days: 7, calls: 1, guard_served: 2, errors: 0, top_tools: { code_search: 1 } },
  now: 0,
};
let hookCalls = 0;
const useState = (init) => { hookCalls += 1; return hookCalls === 1 ? [STATUS, noop] : [init, noop]; };
const calls = [];
const Button = function Button() { return null; };
const components = new Proxy({ Button: Button }, { get: (t, k) => t[k] || function () { return null; } });
global.window = {
  __HERMES_PLUGIN_SDK__: {
    React: { createElement: h },
    hooks: { useState: useState, useEffect: noop, useCallback: (fn) => fn },
    components: components,
    fetchJSON: (url, opts) => {
      calls.push({ url: url, method: (opts || {}).method || "GET", body: (opts || {}).body || "" });
      return Promise.resolve(STATUS);
    },
  },
  __HERMES_PLUGINS__: { register: (name, comp) => { registered = { name, comp }; } },
};
eval(fs.readFileSync(path, "utf8"));
if (!registered) throw new Error("kein register()");
if (registered.name !== "agentiker-code-intel") throw new Error("falscher Name: " + registered.name);
const tree = registered.comp();
if (!tree || typeof tree !== "object") throw new Error("kein Baum");
const buttons = [];
let rowLabel = "";
function render(node) {
  if (node == null || node === false || node === true) return [];
  if (typeof node === "string" || typeof node === "number") return [String(node)];
  if (Array.isArray(node)) {
    let out = [];
    for (const n of node) out = out.concat(render(n));
    return out;
  }
  if (typeof node === "object") {
    let out = [];
    if (node.type === "span" && (node.props || {}).className === "text-sm") {
      const lab = (node.children || []).filter((c) => typeof c === "string").join("");
      if (lab) rowLabel = lab;
    }
    if (node.type === Button) {
      const p = node.props || {};
      const label = (node.children || []).filter((c) => typeof c === "string").join("");
      buttons.push({ label: label, row: rowLabel, disabled: !!p.disabled, title: String(p.title || ""), onClick: p.onClick });
    }
    if (typeof node.type === "function" && node.type !== Button) {
      out = out.concat(render(node.type(Object.assign({}, node.props || {}, { children: node.children }))));
    }
    out = out.concat(render(node.children || []));
    return out;
  }
  return [];
}
const text = render(tree);
const target = buttons.find((b) => b.label === "bughunt");
let clickError = "";
if (target && typeof target.onClick === "function") {
  try { target.onClick(); } catch (e) { clickError = String(e && e.message ? e.message : e); }
}
setTimeout(() => {
  process.stdout.write(JSON.stringify({
    name: registered.name,
    ok: true,
    text: text,
    buttons: buttons.map((b) => ({ label: b.label, row: b.row, disabled: b.disabled, title: b.title })),
    calls: calls,
    clickError: clickError,
  }));
}, 20);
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
    data = _run_stub(CI_EAGER="code_search,code_lsp")
    assert data["name"] == "agentiker-code-intel"
    assert data["ok"] is True
    text = "\n".join(data["text"])
    for key in ("grep_guard", "read_file_guard", "search_files_guard", "policy_enforce",
                "transform_enabled", "eager_tools", "ticket_ttl_min", "log_level", "backup_dir"):
        assert "LABEL_" + key in text, f"Setting fehlt in der UI: {key}"
    assert "Neustart nötig" in text
    assert "wirkt sofort" in text
    assert "8 Dispatcher (Namespaces)" in text
    assert "45" in text  # ticket_ttl_min in der Status-Karte
    labels = [b["label"] for b in data["buttons"]]
    for name in ("code_search", "code_lsp", "code_graph", "code_edit",
                 "code_review", "code_git", "code_meta", "bughunt"):
        assert name in labels, f"Dispatcher-Button fehlt: {name}"
    assert data["clickError"] == ""
    puts = [c for c in data["calls"] if c["method"] == "PUT"]
    assert len(puts) == 1
    assert puts[0]["url"] == "/api/plugins/agentiker-code-intel/settings"
    body = json.loads(puts[0]["body"])
    assert body["values"]["eager_tools"] == "code_search,code_lsp,bughunt"


def _run_stub(**extra_env):
    env = {**os.environ, "CI_APP_JS": str(APP_JS), **extra_env}
    run = subprocess.run(["node", "-e", NODE_SCRIPT], capture_output=True, text=True, env=env)
    assert run.returncode == 0, run.stderr
    return json.loads(run.stdout)


def test_eager_tools_letzter_dispatcher_bleibt_eager():
    if shutil.which("node") is None:
        pytest.skip("node nicht installiert")
    data = _run_stub(CI_EAGER="code_search")
    by_label = {b["label"]: b for b in data["buttons"]}
    assert by_label["code_search"]["disabled"] is True
    assert "mindestens ein Dispatcher bleibt eager" in by_label["code_search"]["title"]
    assert by_label["bughunt"]["disabled"] is False


def test_env_quelle_deaktiviert_schalter():
    if shutil.which("node") is None:
        pytest.skip("node nicht installiert")
    data = _run_stub(CI_ENV="read_file_guard,ticket_ttl_min,log_level,eager_tools")
    text = "\n".join(data["text"])
    assert text.count("env gewinnt") >= 4
    env_buttons = [b for b in data["buttons"] if "env gewinnt" in b["title"]]
    assert len(env_buttons) >= 2
    assert all(b["disabled"] for b in env_buttons)
    eager_buttons = [b for b in data["buttons"] if b["row"] == "LABEL_eager_tools"]
    assert eager_buttons
    assert all(b["disabled"] for b in eager_buttons)
    assert all("env gewinnt" in b["title"] for b in eager_buttons)


def test_master_aus_markiert_abhaengige_guards():
    if shutil.which("node") is None:
        pytest.skip("node nicht installiert")
    data = _run_stub(CI_MASTER="off")
    text = "\n".join(data["text"])
    assert "durch Master aus" in text
    rows = {b["row"]: b for b in data["buttons"]}
    rf = rows["LABEL_read_file_guard"]
    assert rf["label"] == "AUS"
    assert rf["disabled"] is True
    assert "durch Master aus" in rf["title"]
    sf = rows["LABEL_search_files_guard"]
    assert sf["label"] == "AUS"
    assert sf["disabled"] is True
    assert "durch Master aus" in sf["title"]
    gg = rows["LABEL_grep_guard"]
    assert gg["label"] == "AUS"
    assert gg["disabled"] is False
    assert gg["title"] == "Klick: einschalten"
    pe = rows["LABEL_policy_enforce"]
    assert pe["label"] == "AN"
    assert pe["disabled"] is False
    assert pe["title"] == "Klick: ausschalten"


def test_master_an_kein_master_hinweis():
    if shutil.which("node") is None:
        pytest.skip("node nicht installiert")
    data = _run_stub()
    text = "\n".join(data["text"])
    assert "durch Master aus" not in text
    rows = {b["row"]: b for b in data["buttons"]}
    rf = rows["LABEL_read_file_guard"]
    assert rf["label"] == "AN"
    assert rf["disabled"] is False
    assert rf["title"] == "Klick: ausschalten"
    sf = rows["LABEL_search_files_guard"]
    assert sf["label"] == "AUS"
    assert sf["disabled"] is False
