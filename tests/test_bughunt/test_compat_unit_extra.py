"""Unit-Tests fuer die aus Scout uebernommenen Compat-Helfer (0.6.154)."""

from __future__ import annotations

import json
import sys
import types
from concurrent.futures import TimeoutError as FuturesTimeout
from pathlib import Path

import pytest
from code_intel.bughunt._compat import _fmt as _fmt_mod
from code_intel.bughunt._compat import memory as _memory_mod
from code_intel.bughunt._compat import paths as _paths_mod

# ─── _fmt ───────────────────────────────────────────────────────────────


def test_fmt_helpers_all():
    f = _fmt_mod
    assert json.loads(f.fmt_ok("fertig"))["message"] == "fertig"
    assert json.loads(f.fmt_ok({"a": 1}, "msg"))["a"] == 1
    assert json.loads(f.fmt_err("kaputt", {"x": 1}))["details"] == {"x": 1}
    p = json.loads(f.fmt_partial("halb", {"written": ["a"]}))
    assert p["status"] == "partial" and p["reason"] == "halb" and p["ok"] is True
    assert json.loads(f.fmt_warn("warn", {"w": 1}))["status"] == "warning"
    assert json.loads(f.fmt_info("info", {"i": 1}))["data"] == {"i": 1}
    assert "Titel" in f.fmt_table(["A", "B"], [["1", "2"]], title="Titel")
    assert "A | B" in f.fmt_table(["A", "B"], [["1", "2"]])
    assert f.fmt_code("x=1", "python").startswith("```python")
    assert f.fmt_code("x=1") == "```\nx=1\n```"
    assert f.fmt_markdown("  # hi  ") == "# hi"
    assert json.loads(f.fmt_json({"a": 1}))["a"] == 1


def test_condense_json_edge_cases():
    f = _fmt_mod
    assert f.condense_json({"not": "str"}) == {"not": "str"}
    assert f.condense_json("kein json") == "kein json"
    assert f.condense_json("{kein json") == "{kein json"
    out = f.condense_json(json.dumps({"notes": "y" * 1000}))
    assert len(json.loads(out)["notes"]) == f.CONCISE_STRING_LIMIT
    assert f.wants_concise(None) is False
    assert f.wants_concise({"response_format": "concise"}) is True
    # Skalar / Liste auf oberster Ebene
    assert f.condense(5) == 5
    assert f.condense([1, 2], list_limit=1) == [1]


# ─── paths ──────────────────────────────────────────────────────────────


def test_paths_ensure_dirs_describe_reload(monkeypatch, tmp_path):
    p = _paths_mod
    saved = {name: getattr(p, name) for name in p.PATH_ATTRS}
    saved_legacy = p.LEGACY_ROOT
    try:
        monkeypatch.setenv("BUGHUNT_DATA_DIR", str(tmp_path / "root"))
        monkeypatch.delenv("SCOUT_DATA_DIR", raising=False)
        monkeypatch.setattr(p, "LEGACY_ROOT", tmp_path / "no-legacy")
        reloaded = p.reload_paths()
        assert reloaded["DATA_ROOT"] == (tmp_path / "root").resolve()
        created = p.ensure_dirs()
        assert any(c.name == "sessions" for c in created)
        d = p.describe()
        assert d["sessions"].endswith("sessions")
    finally:
        for name, value in saved.items():
            setattr(p, name, value)
        p.LEGACY_ROOT = saved_legacy


def test_expand_returns_raw_on_expanduser_error(monkeypatch):
    p = _paths_mod
    monkeypatch.setattr(Path, "expanduser", lambda self: (_ for _ in ()).throw(RuntimeError("x")))
    assert p._expand("~kaputt") == Path("~kaputt")


def test_hermes_home_without_host(monkeypatch):
    p = _paths_mod
    monkeypatch.delenv("HERMES_HOME", raising=False)
    monkeypatch.setitem(sys.modules, "hermes_constants", None)
    assert p._hermes_home() == (Path.home() / ".hermes").resolve()


def test_migration_skips_non_bughunt_and_locks(monkeypatch, tmp_path):
    p = _paths_mod
    legacy = tmp_path / "legacy"
    (legacy / "bughunt" / "sessions").mkdir(parents=True)
    (legacy / "bughunt" / "sessions" / "s.json").write_text("{}")
    (legacy / "bughunt" / "sessions" / "s.lock").write_text("")
    (legacy / "research").mkdir()
    (legacy / "research" / "r.json").write_text("{}")
    new_root = tmp_path / "new"
    monkeypatch.delenv("BUGHUNT_DATA_DIR", raising=False)
    monkeypatch.delenv("SCOUT_DATA_DIR", raising=False)
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    monkeypatch.setattr(p, "LEGACY_ROOT", legacy)
    monkeypatch.setattr(p, "DATA_ROOT", new_root)
    assert p.migrate_legacy_root() == new_root
    assert (new_root / "bughunt" / "sessions" / "s.json").exists()
    assert not (new_root / "bughunt" / "sessions" / "s.lock").exists()
    assert not (new_root / "research").exists()


# ─── memory ─────────────────────────────────────────────────────────────


class _FakeStore:
    def __init__(self, **kwargs):
        self.kwargs = kwargs
        self.closed = False
        self.raise_on = set()

    def replace_origins(self, mapping):
        if "replace" in self.raise_on:
            raise RuntimeError("kaputt")
        return {"added": 1}

    def search(self, query, limit=6, scope=""):
        if "search" in self.raise_on:
            raise RuntimeError("suche kaputt")
        return [{"content": query, "scope": scope}]

    def stats(self):
        if "stats" in self.raise_on:
            raise RuntimeError("nicht lesbar")
        return {"count": 1}

    def close(self):
        self.closed = True


def test_memory_backend_variants(monkeypatch):
    m = _memory_mod
    monkeypatch.delenv(m.BACKEND_ENV, raising=False)
    assert m.backend() == "fts5"
    monkeypatch.setenv(m.BACKEND_ENV, "off")
    assert m.backend() == "off"
    monkeypatch.setenv(m.BACKEND_ENV, "quatsch")
    m._warned.clear()
    assert m.backend() == "fts5"
    monkeypatch.setenv(m.BACKEND_ENV, "  ")
    assert m.backend() == "fts5"


def test_memory_plugin_roots_and_store_kwargs(monkeypatch, tmp_path):
    m = _memory_mod
    plug = tmp_path / "plugins"
    plug.mkdir()
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    assert plug in m._plugin_roots()
    assert m._store_kwargs() == {"db_path": str(tmp_path / "fts5_memory" / "memory.db")}
    monkeypatch.delenv("HERMES_HOME")
    assert m._store_kwargs() == {}


def test_memory_drop_broken_module_and_load_errors(monkeypatch, tmp_path):
    m = _memory_mod
    broken = types.ModuleType("fts5_memory")
    sys.modules["fts5_memory"] = broken
    sys.modules.pop("fts5_memory.store", None)
    m._drop_broken_module()
    assert "fts5_memory" not in sys.modules
    # gesundes Paket bleibt
    good = types.ModuleType("fts5_memory")
    sys.modules["fts5_memory"] = good
    sys.modules["fts5_memory.store"] = types.ModuleType("fts5_memory.store")
    m._drop_broken_module()
    assert "fts5_memory" in sys.modules
    monkeypatch.delitem(sys.modules, "fts5_memory")
    monkeypatch.delitem(sys.modules, "fts5_memory.store")
    # Import scheitert, keine Plugin-Wurzel
    monkeypatch.setitem(sys.modules, "fts5_memory", None)
    monkeypatch.setattr(m, "_plugin_roots", lambda: [])
    with pytest.raises(ImportError):
        m._load_store_cls()
    monkeypatch.delitem(sys.modules, "fts5_memory")


def test_memory_open_close_available(monkeypatch):
    m = _memory_mod
    orig_open = m._open_store
    monkeypatch.setenv(m.BACKEND_ENV, "off")
    assert m._open_store() is None
    assert m.memory_available() is False
    monkeypatch.setenv(m.BACKEND_ENV, "fts5")
    monkeypatch.setattr(m, "_load_store_cls", lambda: (_ for _ in ()).throw(ImportError("weg")))
    m._warned.clear()
    assert m._open_store() is None
    monkeypatch.setattr(m, "_load_store_cls", lambda: _FakeStore)
    store = m._open_store(read_only=True)
    assert isinstance(store, _FakeStore) and store.kwargs.get("read_only") is True
    m._close_store(store)
    assert store.closed
    bad = _FakeStore()
    bad.close = lambda: (_ for _ in ()).throw(RuntimeError("x"))
    m._close_store(bad)
    # memory_available: stats raises -> False; ok -> True
    store2 = _FakeStore()
    store2.raise_on.add("stats")
    monkeypatch.setattr(m, "_open_store", lambda read_only=False: store2)
    assert m.memory_available() is False
    store3 = _FakeStore()
    monkeypatch.setattr(m, "_open_store", lambda read_only=False: store3)
    assert m.memory_available() is True and store3.closed
    # Store-Konstruktor wirft
    def boom(**kw):
        raise RuntimeError("gesperrt")
    monkeypatch.setattr(m, "_open_store", orig_open)
    monkeypatch.setattr(m, "_load_store_cls", lambda: boom)
    assert m._open_store() is None


def test_memory_persist_variants(monkeypatch):
    m = _memory_mod
    monkeypatch.setenv(m.BACKEND_ENV, "fts5")
    # off via store None
    monkeypatch.setattr(m, "_open_store", lambda read_only=False: None)
    assert m.persist("bughunt", {"session_id": "s"}) is False
    # eigener Store wird geschlossen, Erfolg
    st = _FakeStore()
    called = {}
    def fake_open():
        called["n"] = called.get("n", 0) + 1
        return st
    monkeypatch.setattr(m, "_open_store", lambda read_only=False: fake_open())
    assert m.persist("bughunt", {"session_id": "s", "x": 1}) is True
    assert st.closed
    # Fehler im Store -> False, Store geschlossen
    st2 = _FakeStore()
    st2.raise_on.add("replace")
    assert m.persist("bughunt", {"session_id": "s"}, store=st2) is False
    # Nicht serialisierbarer Payload -> False
    assert m.persist("bughunt", {"bad": object()}, store=_FakeStore()) is False
    # backend off
    monkeypatch.setenv(m.BACKEND_ENV, "off")
    assert m.persist("bughunt", {"a": 1}, store=_FakeStore()) is False
    assert m.search_memory("x") == []


def test_memory_search_variants(monkeypatch):
    m = _memory_mod
    monkeypatch.setenv(m.BACKEND_ENV, "fts5")
    st = _FakeStore()
    monkeypatch.setattr(m, "_open_store", lambda read_only=False: st)
    assert m.search_memory("cbn", scope="bughunt") == [{"content": "cbn", "scope": "bughunt"}]
    assert st.closed
    st2 = _FakeStore()
    st2.raise_on.add("search")
    monkeypatch.setattr(m, "_open_store", lambda read_only=False: st2)
    assert m.search_memory("x") == []
    monkeypatch.setattr(m, "_open_store", lambda read_only=False: None)
    assert m.search_memory("x") == []


def test_memory_session_key_and_outcome():
    m = _memory_mod
    assert m._session_key({"session_id": "abc"}) == "abc"
    assert m._session_key({"research_id": "r"}) == "r"
    assert m._session_key({"id": "i"}) == "i"
    assert len(m._session_key({})) >= 10
    assert m.persist_outcome({"bughunt": False}) == ""
    partial = m.persist_outcome({"bughunt": True})
    assert "1 Domains persistiert" in partial or "domain" in partial.lower() or "partial" in partial


def test_memory_bughunt_summary():
    m = _memory_mod
    assert m._bughunt_summary(None) is None
    class Obj:
        def to_dict(self):
            return {"session_id": "s1", "project": "p", "findings": [
                {"severity": "P2"}, {"severity": "P0"}, "kein-dict"]}
    s = m._bughunt_summary(Obj())
    assert s["findings_count"] == 3 and s["severity"] == "P0"
    assert s["status"] == "open"
    class Bad:
        def to_dict(self):
            raise RuntimeError("x")
    s2 = m._bughunt_summary(Bad())
    assert s2["findings_count"] == 0 and s2["severity"] == "unknown"


def test_memory_persist_bughunt_and_get_session(monkeypatch):
    m = _memory_mod
    class Sess:
        session_id = "s"
        def to_dict(self):
            return {"session_id": "s", "findings": [{"severity": "P1"}]}
    monkeypatch.setattr(m, "persist", lambda domain, payload, store=None: True)
    monkeypatch.setattr("code_intel.bughunt.bughunt_hooks._auto_deduce_patterns", lambda s: None)
    assert m.persist_bughunt(store=object(), session=Sess()) is True
    # kein Session-Objekt -> False
    orig_get = m._get_bughunt_session_obj
    monkeypatch.setattr(m, "_get_bughunt_session_obj", lambda: None)
    assert m.persist_bughunt() is False
    # _get_bughunt_session_obj mit Liste
    monkeypatch.setattr(m, "_get_bughunt_session_obj", orig_get)
    import code_intel.bughunt.bughunt_core as core
    monkeypatch.setattr(core, "list_sessions", lambda: [{"status": "closed"}, {"status": "open", "session_id": "s2"}])
    monkeypatch.setattr(core, "load_session", lambda sid: Sess() if sid == "s2" else None)
    assert isinstance(m._get_bughunt_session_obj(), Sess)


def test_memory_hooks_session_end(monkeypatch):
    m = _memory_mod
    monkeypatch.setenv(m.BACKEND_ENV, "off")
    m.on_post_tool_call(tool_name="bughunt")
    m.on_post_tool_call(tool_name="bug_hunt_scan")
    m.on_post_tool_call(tool_name="x")
    m.on_post_tool_call()
    m.on_session_end()
    monkeypatch.setenv(m.BACKEND_ENV, "fts5")
    st = _FakeStore()
    monkeypatch.setattr(m, "_open_store", lambda read_only=False: st)
    monkeypatch.setattr(m, "DOMAINS", ("bughunt",))
    monkeypatch.setattr(m, "persist_bughunt", lambda store=None: True)
    m._warned.clear()
    m.on_session_end()
    assert st.closed
    st2 = _FakeStore()
    monkeypatch.setattr(m, "_open_store", lambda read_only=False: st2)
    monkeypatch.setattr(m, "persist_bughunt", lambda store=None: (_ for _ in ()).throw(RuntimeError("x")))
    m.on_session_end()
    monkeypatch.setattr(m, "_open_store", lambda read_only=False: None)
    m.on_session_end()


# ─── tool_call ──────────────────────────────────────────────────────────


class _FakeReg:
    def __init__(self, handler):
        self.handler = handler
        self.calls = []

    def dispatch(self, name, args=None, **kwargs):
        self.calls.append((name, args))
        return self.handler(name, args or {}, kwargs)

    def get_entry(self, name):
        return object() if name == "vorhanden" else None


def test_run_tool_json_and_retry(monkeypatch):
    from code_intel.bughunt._compat import registry as reg_mod
    from code_intel.bughunt._compat import tool_alias as ta
    from code_intel.bughunt._compat import tool_call as tc
    monkeypatch.setattr(ta, "registry_is_available", lambda: False)
    monkeypatch.setattr(ta, "resolve_tool_call", lambda name, kw, avail: (name, dict(kw)))
    def handler(name, args, kw):
        if "format" in args:
            return "Error: unexpected keyword argument 'format'"
        if "_raw" in args:
            return json.dumps({"raw": True})
        return {"plain": True}
    monkeypatch.setattr(reg_mod, "registry", _FakeReg(handler))
    assert tc._run_tool("legacy", path=".") == {"raw": True}
    # beide Schalter unbekannt -> Originalfehler zurueck
    def handler2(name, args, kw):
        return "Error: unexpected keyword argument 'format'"
    monkeypatch.setattr(reg_mod, "registry", _FakeReg(handler2))
    assert "unexpected keyword" in tc._run_tool("legacy2", inject_format=True)
    # Retry wirft
    reg_bad = _FakeReg(lambda n, a, k: "Error: unexpected keyword argument 'format'")
    calls = {"n": 0}
    orig = reg_bad.dispatch
    def flaky(name, args=None, **kw):
        calls["n"] += 1
        if calls["n"] > 1:
            raise RuntimeError("retry kaputt")
        return orig(name, args, **kw)
    reg_bad.dispatch = flaky
    monkeypatch.setattr(reg_mod, "registry", reg_bad)
    assert "unexpected keyword" in tc._run_tool("legacy3")
    # Nicht-JSON-String und inject_format False
    monkeypatch.setattr(reg_mod, "registry", _FakeReg(lambda n, a, k: "Klartext"))
    assert tc._run_tool("x", inject_format=False) == "Klartext"
    monkeypatch.setattr(reg_mod, "registry", _FakeReg(lambda n, a, k: '{"ok": 1}'))
    assert tc._run_tool("x") == {"ok": 1}
    monkeypatch.setattr(reg_mod, "registry", _FakeReg(lambda n, a, k: 42))
    assert tc._run_tool("x") == 42


def test_call_tool_timeout_and_error(monkeypatch):
    from code_intel.bughunt._compat import tool_call as tc
    class Future:
        def __init__(self, exc=None, val=None):
            self.exc, self.val = exc, val
        def result(self, timeout=None):
            if self.exc:
                raise self.exc
            return self.val
    class Exec:
        def __init__(self, fut=None, exc=None):
            self.fut, self.exc = fut, exc
        def submit(self, *a, **kw):
            if self.exc:
                raise self.exc
            return self.fut
    monkeypatch.setattr(tc, "_timeout_executor", Exec(Future(TimeoutError("x") and FuturesTimeout())))
    out = tc._call_tool("tool")
    assert "timeout after" in out["error"]
    monkeypatch.setattr(tc, "_timeout_executor", Exec(Future(val={"ok": True})))
    assert tc._call_tool("tool") == {"ok": True}
    monkeypatch.setattr(tc, "_timeout_executor", Exec(exc=RuntimeError("kaputt")))
    assert "kaputt" in tc._call_tool("tool")["error"]
    tc._shutdown_executors()


def test_call_tool_direct(monkeypatch):
    from code_intel.bughunt._compat import registry as reg_mod
    from code_intel.bughunt._compat import tool_alias as ta
    from code_intel.bughunt._compat import tool_call as tc
    monkeypatch.setattr(ta, "registry_is_available", lambda: False)
    monkeypatch.setattr(ta, "resolve_tool_call", lambda name, kw, avail: (name, dict(kw)))
    monkeypatch.setattr(reg_mod, "registry", _FakeReg(lambda n, a, k: '{"ok": 1}'))
    assert tc._call_tool_direct("t") == {"ok": 1}
    monkeypatch.setattr(reg_mod, "registry", _FakeReg(lambda n, a, k: "kein json"))
    assert tc._call_tool_direct("t") == "kein json"
    def boom(n, a, k):
        raise RuntimeError("weg")
    monkeypatch.setattr(reg_mod, "registry", _FakeReg(boom))
    assert "weg" in tc._call_tool_direct("t")["error"]


# ─── registry ───────────────────────────────────────────────────────────


def test_registry_call_handler_forms_and_unknown_tool():
    from code_intel.bughunt._compat import registry as r
    assert r._is_unknown_tool("Unknown tool: x") is True
    assert r._is_unknown_tool("langer text " * 50) is False
    assert r._is_unknown_tool({"error": "x"}) is False
    assert r.call_handler(lambda args: args["a"], {"a": 1}) == 1
    assert r.call_handler(lambda **kw: kw["a"], {"a": 1}) == 1
    assert r.call_handler(lambda: "leer") == "leer"
    assert r.call_handler(len, [1, 2]) == 2


def test_registry_dispatch_local_alias_and_fallbacks(monkeypatch):
    from code_intel.bughunt._compat import registry as r
    reg = r.Registry()
    reg.register("lokal", lambda args: {"echt": args["x"]}, {"type": "object"})
    assert reg.dispatch("lokal", {"x": 1}) == {"echt": 1}
    assert reg.get_entry("lokal") is not None
    reg.deregister("lokal")
    assert "lokal" not in reg.get_all_tool_names()
    # Host-Dispatch und Unknown-tool Gegenrichtung
    host = types.SimpleNamespace(dispatch=lambda name, args, **kw: json.dumps({"tool": name, "args": args}))
    monkeypatch.setattr(r, "hermes_registry", lambda: host)
    assert json.loads(reg.dispatch("fremd", {"a": 1})) == {"tool": "fremd", "args": {"a": 1}}
    # Host wirft -> context-Fallback -> None
    badhost = types.SimpleNamespace(dispatch=lambda *a, **k: (_ for _ in ()).throw(RuntimeError("x")))
    monkeypatch.setattr(r, "hermes_registry", lambda: badhost)
    assert reg.dispatch("fremd2", {}) is None
    # Alias-Aufloesung
    host_unknown = types.SimpleNamespace(dispatch=lambda name, args, **kw: "Unknown tool: %s" % name if name == "code_symbols" else json.dumps({"via": name, "args": args}))
    monkeypatch.setattr(r, "hermes_registry", lambda: host_unknown)
    monkeypatch.setattr(r, "hermes_has_tool", lambda name: name in ("code_search", "code_symbols"))
    monkeypatch.setattr(r, "_ALIAS_CACHE", {"code_symbols": ("code_search", "symbols")}, raising=False)
    out = json.loads(reg.dispatch("code_symbols", {"path": "x"}))
    assert out["via"] == "code_search" and out["args"]["op"] == "symbols"
    # Aenderung an _ALIAS_CACHE wird von _tool_aliases gecacht -> setzen via attr
    reg2 = r.Registry()
    monkeypatch.setattr(r, "_tool_aliases", lambda: {"code_alt": ("code_search", "search")})
    monkeypatch.setattr(r, "hermes_has_tool", lambda name: name == "code_search")
    out2 = reg2.resolve_alias("code_alt", {"op": "search"})
    assert out2 == ("code_search", {"op": "search"})
    assert reg2.resolve_alias("code_alt", {"op": "andere"}) == ("code_alt", {"op": "andere"})
    assert reg2.force_alias("code_alt", {}) == ("code_search", {"op": "search"})
    assert reg2.force_alias("unbekannt", {}) == (None, {})
