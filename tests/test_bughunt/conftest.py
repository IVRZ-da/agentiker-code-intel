"""Bughunt-Test-Infrastruktur (uebernommen aus Scout) fuer code_intel.

Setzt frueh eine isolierte Datenwurzel (SCOUT_DATA_DIR/BUGHUNT_DATA_DIR), baut
die Hermes-Mocks und stellt Fixtures (bh, ctx, sample_finding, sample_session).
"""

import importlib.util
import json
import os
import shutil
import sys
import tempfile
import types
from pathlib import Path

import pytest

# --- Daten-Isolation (HART, vor jedem bughunt-Import) ---
_TEST_DATA_DIR = Path(tempfile.mkdtemp(prefix="bughunt-testdata-"))
os.environ.setdefault("SCOUT_DATA_DIR", str(_TEST_DATA_DIR))
os.environ.setdefault("BUGHUNT_DATA_DIR", str(_TEST_DATA_DIR))


def pytest_sessionfinish(session, exitstatus):  # noqa: ARG001
    shutil.rmtree(_TEST_DATA_DIR, ignore_errors=True)


# --- sys.path setup ---
_plugin_root = Path(__file__).resolve().parent.parent.parent  # code_intel/
_parent = str(_plugin_root.parent)
if _parent not in sys.path:
    sys.path.insert(0, _parent)
if str(_plugin_root) not in sys.path:
    sys.path.insert(0, str(_plugin_root))


# --- Mocks ---
class MockPluginContext:
    def __init__(self):
        self.hooks = {}
        self.skills = []
        self.tools = {}

    def register_hook(self, name, cb):
        self.hooks.setdefault(name, []).append(cb)

    def register_skill(self, n, p, d):
        self.skills.append({"name": n, "path": str(p), "description": d})

    def register_tool(self, name, toolset=None, schema=None, handler=None,
                      description=None, emoji=None, override=False, **kw):
        self.tools[name] = {"toolset": toolset, "schema": schema, "handler": handler,
                            "description": description, "emoji": emoji, "override": override}


class MockEntry:
    def __init__(self, schema=None):
        self.schema = schema or {"description": ""}


class MockRegistry:
    def __init__(self):
        self.entries = {}

    def get_entry(self, name):
        return self.entries.get(name)

    def register(self, name, **kw):
        self.entries[name] = MockEntry(kw.get("schema", {"description": ""}))

    def deregister(self, name):
        self.entries.pop(name, None)

    def dispatch(self, name, args):
        return json.dumps({"tool": name, "status": "mocked", "args": args})


# --- sys.modules injection ---
_h = types.ModuleType("hermes_cli")
_h.plugins = types.ModuleType("hermes_cli.plugins")
_h.plugins.PluginContext = MockPluginContext
sys.modules["hermes_cli"] = _h
sys.modules["hermes_cli.plugins"] = _h.plugins

# Plugin-Registry: dieselbe Modul-Instanz wie im Plugin
# (code_intel.bughunt._compat.registry), damit "from tools.registry import
# registry" und der Plugin-Import dasselbe Singleton sehen.
import code_intel.bughunt._compat.registry as _plugin_registry_mod  # noqa: E402

_real_registry = _plugin_registry_mod.registry
_mock_registry = MockRegistry()
_mock_registry.dispatch = lambda n, a=None, **kw: json.dumps(
    {"tool": n, "status": "mocked", "args": a}
)


@pytest.fixture(autouse=True)
def _registry_mock():
    """Installiert den MockRegistry nur fuer die Dauer eines Tests."""
    _plugin_registry_mod.registry = _mock_registry
    try:
        yield
    finally:
        _plugin_registry_mod.registry = _real_registry


# --- Legacy-namespace aliases fuer Tests (bughunt.*, bughunt_core.*) ---
import code_intel.bughunt as _bp  # noqa: E402

sys.modules.setdefault("bughunt", _bp)
sys.modules.setdefault("bughunt.bughunt_core", sys.modules["code_intel.bughunt.bughunt_core"])
sys.modules.setdefault("bughunt_core", sys.modules["code_intel.bughunt.bughunt_core"])


# --- Fixtures ---

@pytest.fixture
def bh(tmp_path):
    """Fresh bughunt_core module with isolated data dir."""
    bd = _plugin_root / "bughunt"
    core_dir = bd / "core"
    core_mod = types.ModuleType("code_intel.bughunt.core")
    core_mod.__path__ = [str(core_dir)]
    sys.modules["code_intel.bughunt.core"] = core_mod

    for sub_name in ["model", "patterns", "persistence", "tracking"]:
        sub_path = core_dir / f"{sub_name}.py"
        sub_mod_name = f"code_intel.bughunt.core.{sub_name}"
        sub_spec = importlib.util.spec_from_file_location(sub_mod_name, sub_path)
        sub_mod = importlib.util.module_from_spec(sub_spec)
        sub_mod.__package__ = "code_intel.bughunt.core"
        sys.modules[sub_mod_name] = sub_mod
        sub_spec.loader.exec_module(sub_mod)
        setattr(core_mod, sub_name, sub_mod)

    source = bd / "bughunt_core.py"
    mod_name = f"code_intel.bughunt.bughunt_core.{tmp_path.name}"
    spec = importlib.util.spec_from_file_location(mod_name, source)
    mod = importlib.util.module_from_spec(spec)
    mod.__package__ = "code_intel.bughunt"
    sys.modules[mod_name] = mod
    spec.loader.exec_module(mod)
    mod.DATA_DIR = tmp_path / "data"
    mod.DATA_DIR.mkdir(parents=True, exist_ok=True)
    mod.SESSIONS_DIR = mod.DATA_DIR / "sessions"
    mod.SESSIONS_DIR.mkdir(exist_ok=True)
    mod.PATTERNS_DIR = mod.DATA_DIR / "patterns"
    mod.PATTERNS_DIR.mkdir(exist_ok=True)
    mod.PLUGIN_DIR = tmp_path
    for sub_name in ["model", "patterns", "persistence", "tracking"]:
        sm = sys.modules[f"code_intel.bughunt.core.{sub_name}"]
        sm.DATA_DIR = mod.DATA_DIR
        sm.SESSIONS_DIR = mod.SESSIONS_DIR
        sm.PATTERNS_DIR = mod.PATTERNS_DIR
        sm.PLUGIN_DIR = tmp_path
    return mod


@pytest.fixture
def ctx():
    return MockPluginContext()


@pytest.fixture
def sample_finding(bh):
    return bh.Finding(
        title="execSync in stt.ts", severity="P0", category="security",
        file="src/modules/agent/providers/stt.ts", line=78,
        description="execSync mit user-gesteuerten Parametern",
        evidence="execSync(`ffmpeg ...`)", pattern_id="S001",
        suggested_fix="execFile mit param-Array",
    )


@pytest.fixture
def sample_session(bh):
    s = bh.BugHuntSession(project="/test/project", scope="quick")
    bh.save_session(s)
    return s


@pytest.fixture
def sample_session_with_findings(bh, sample_finding):
    s = bh.BugHuntSession(project="/test/project", scope="comprehensive")
    s.add_finding(sample_finding)
    s.add_finding(bh.Finding(title="console.log", severity="P2", category="code-quality",
                             file="src/api/route.ts", line=10, pattern_id="C002"))
    s.add_finding(bh.Finding(title="Silent Catch", severity="P1", category="code-quality",
                             file="src/api/auth.ts", line=42, pattern_id="C001"))
    bh.save_session(s)
    return s
