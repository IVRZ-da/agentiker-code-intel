"""Post-Edit-Begleiter (t2): Diagnostics + unused_finder-Anhang am Edit-Ergebnis.

Geprueft wird der transform_tool_result-Hook mit gemockten code_intel-Tools:
format, Grenzen (degraded/ast, clean, Timeout, Lange), Reihenfolge, Output-Modus.
"""

from __future__ import annotations

import json
import time

import pytest

from conftest import PLUGIN_ROOT  # noqa: F401 — legt das Plugin auf sys.path

import code_intel.hooks as hooks  # noqa: E402

RESULT = '{"status": "ok"}'
SRC = "/repo/src/app.py"


def _diag_payload(**overrides):
    base = {
        "path": SRC,
        "method": "lsp",
        "lsp_server": "pylsp",
        "diagnostic_count": 2,
        "errors": 2,
        "warnings": 1,
        "diagnostics": [
            {"severity": 1, "line": 5, "message": "undefined name 'foo'"},
            {"severity": 2, "line": 9, "message": "unused variable 'bar'"},
        ],
    }
    base.update(overrides)
    return base


def _unused_payload(names=("os", "sys")):
    return {
        "status": "ok",
        "total_unused": len(names),
        "files": [
            {"file": SRC, "unused": [{"name": n, "line": i + 1} for i, n in enumerate(names)]},
        ],
    }


def _install(monkeypatch, diag=None, unused=None, diag_exc=None, unused_exc=None):
    """Patcht lsp_bridge.code_diagnostics_tool und tools.unused.code_unused_finder_tool."""
    import code_intel.lsp_bridge as lsp_bridge
    import code_intel.tools.unused as unused_mod

    calls: dict = {"diag": 0, "unused": 0}

    def fake_diag(path, _raw=False, **kwargs):
        calls["diag"] += 1
        if diag_exc is not None:
            raise diag_exc
        return json.dumps(diag if diag is not None else _diag_payload())

    def fake_unused(path, kinds=None, **kwargs):
        calls["unused"] += 1
        if unused_exc is not None:
            raise unused_exc
        payload = unused if unused is not None else _unused_payload()
        return json.dumps(payload) if not isinstance(payload, str) else payload

    monkeypatch.setattr(lsp_bridge, "code_diagnostics_tool", fake_diag)
    monkeypatch.setattr(unused_mod, "code_unused_finder_tool", fake_unused)
    return calls


def _call(result=RESULT, path=SRC, tool="patch"):
    return hooks.on_transform_tool_result(
        tool_name=tool, args={"path": path, "old_string": "a", "new_string": "b"},
        result=result,
    )


class TestDiagnosticsAnhang:
    def test_diagnostics_line_appended(self, monkeypatch):
        _install(monkeypatch, unused=_unused_payload(names=()))
        out = _call()
        assert out.startswith(RESULT + "\n")
        assert "code_intel auto-diagnostics: /repo/src/app.py: 2 errors, 1 warnings" in out
        assert "first: L5 undefined name 'foo'" in out

    def test_only_unused_when_clean_diagnostics(self, monkeypatch):
        _install(monkeypatch, diag=_diag_payload(errors=0, warnings=0, diagnostic_count=0,
                                                 diagnostics=[]))
        out = _call()
        assert "auto-diagnostics" not in out
        assert "code_intel unused: os, sys" in out

    def test_clean_file_keeps_result_unchanged(self, monkeypatch):
        _install(monkeypatch, diag=_diag_payload(errors=0, warnings=0, diagnostic_count=0,
                                                 diagnostics=[]),
                 unused=_unused_payload(names=()))
        assert _call() == RESULT

    @pytest.mark.parametrize("method", ["ast_heuristic"])
    def test_ast_heuristic_not_attached(self, monkeypatch, method):
        _install(monkeypatch, diag=_diag_payload(method=method),
                 unused=_unused_payload(names=()))
        assert _call() == RESULT

    def test_degraded_not_attached(self, monkeypatch):
        _install(monkeypatch, diag=_diag_payload(degraded=True, hint="AST only"),
                 unused=_unused_payload(names=()))
        assert _call() == RESULT


class TestUnusedAnhang:
    def test_unused_line_format(self, monkeypatch):
        _install(monkeypatch, diag=_diag_payload(errors=0, warnings=0, diagnostic_count=0,
                                                 diagnostics=[]),
                 unused=_unused_payload(names=("os", "sys", "json")))
        out = _call()
        assert out == (
            RESULT + "\n"
            "code_intel unused: os, sys, json — code_review op=unused_finder path=/repo/src/app.py"
        )

    def test_both_lines_in_order(self, monkeypatch):
        _install(monkeypatch)
        lines = _call().split("\n")
        assert lines[0] == RESULT
        assert lines[1].startswith("code_intel auto-diagnostics:")
        assert lines[2].startswith("code_intel unused:")

    def test_unused_exception_is_swallowed(self, monkeypatch):
        _install(monkeypatch, diag=_diag_payload(errors=0, warnings=0, diagnostic_count=0,
                                                 diagnostics=[]),
                 unused_exc=RuntimeError("kaputt"))
        assert _call() == RESULT

    def test_diag_exception_is_swallowed(self, monkeypatch):
        _install(monkeypatch, diag_exc=RuntimeError("kaputt"), unused=_unused_payload(names=()))
        assert _call() == RESULT

    def test_non_dict_diag_entries_are_skipped(self, monkeypatch):
        _install(monkeypatch,
                 diag=_diag_payload(errors=1, warnings=0, diagnostic_count=2,
                                    diagnostics=["junk", {"severity": 1, "line": 7,
                                                          "message": "boom"}]),
                 unused=_unused_payload(names=()))
        out = _call()
        assert "first: L7 boom" in out

    def test_unused_names_capped_at_four(self, monkeypatch):
        _install(monkeypatch,
                 diag=_diag_payload(errors=0, warnings=0, diagnostic_count=0, diagnostics=[]),
                 unused={"status": "ok", "total_unused": 6, "files": [
                     "junk",
                     {"file": SRC, "unused": [{"name": f"n{i}"} for i in range(6)]},
                 ]})
        out = _call()
        assert "code_intel unused: n0, n1, n2, n3 —" in out
        assert "n4" not in out

    def test_output_mode_is_restored(self, monkeypatch):
        import sys

        # Der Hook holt _fmt zur Laufzeit aus sys.modules (``from ._fmt import …``).
        # ``from code_intel import _fmt`` liefert dagegen das Attribut am Paket, das
        # nach einem sys.modules-Tausch (conftest-Mock vs. echtes Modul, andere
        # Testdatei im selben Worker) auf ein anderes Modul zeigen kann -> 'panel'
        # statt 'json' im Vollauf. Deshalb beide Seiten aus EINER Quelle.
        _fmt = sys.modules.get("code_intel._fmt")
        if _fmt is None:  # pragma: no cover — conftest installiert den Mock
            from code_intel import _fmt  # type: ignore[no-redef]

        # Zeitbudget pinnen: der Test prueft die Modus-Wiederherstellung, nicht das
        # Zeitbudget — unter Volllast (Coverage-Lauf) kann der kurze Thread-Timeout
        # den gepatchten Fake abschneiden.
        monkeypatch.setattr(hooks, "_AUTO_DIAG_TIMEOUT_S", 30.0)
        monkeypatch.setattr(hooks, "_AUTO_UNUSED_TIMEOUT_S", 30.0)

        seen: list[str] = []

        def fake_diag(path, _raw=False, **kwargs):
            return json.dumps(_diag_payload(errors=0, warnings=0, diagnostic_count=0,
                                            diagnostics=[]))

        def fake_unused(path, kinds=None, **kwargs):
            seen.append(_fmt.output_mode())
            return json.dumps(_unused_payload(names=("os",)))

        import code_intel.lsp_bridge as lsp_bridge
        import code_intel.tools.unused as unused_mod

        monkeypatch.setattr(lsp_bridge, "code_diagnostics_tool", fake_diag)
        monkeypatch.setattr(unused_mod, "code_unused_finder_tool", fake_unused)
        token = _fmt.set_output_mode("panel")
        try:
            _call()
            assert seen == ["json"]
            assert _fmt.output_mode() == "panel"
        finally:
            _fmt.reset_output_mode(token)


class TestGrenzen:
    def test_slow_diagnostics_do_not_hang(self, monkeypatch):
        def slow(path, _raw=False, **kwargs):
            time.sleep(0.5)
            return json.dumps(_diag_payload())

        import code_intel.lsp_bridge as lsp_bridge
        import code_intel.tools.unused as unused_mod

        monkeypatch.setattr(lsp_bridge, "code_diagnostics_tool", slow)
        monkeypatch.setattr(unused_mod, "code_unused_finder_tool",
                            lambda path, kinds=None, **kw: json.dumps(_unused_payload(names=())))
        monkeypatch.setattr(hooks, "_AUTO_DIAG_TIMEOUT_S", 0.05)
        start = time.monotonic()
        out = _call()
        assert time.monotonic() - start < 0.4
        assert out == RESULT

    def test_long_message_is_capped(self, monkeypatch):
        long_msg = "x" * 600
        _install(monkeypatch,
                 diag=_diag_payload(errors=1, warnings=0, diagnostic_count=1,
                                    diagnostics=[{"severity": 1, "line": 3, "message": long_msg}]),
                 unused=_unused_payload(names=()))
        out = _call()
        suffix = out[len(RESULT) + 1:]
        assert suffix.startswith("code_intel auto-diagnostics:")
        assert len(suffix) <= hooks._AUTO_APPEND_MAX
        assert long_msg not in out

    def test_non_source_path_triggers_nothing(self, monkeypatch):
        calls = _install(monkeypatch)
        assert _call(path="/repo/README.md") is None
        assert calls == {"diag": 0, "unused": 0}
