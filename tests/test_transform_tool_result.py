"""transform_tool_result-Hook (Auto-Begleiter t1): Trigger + Fail-open.

Hermes ruft den Hook mit ``tool_name``, ``args``, ``result``; der erste
String-Rueckgabewert ersetzt das Ergebnis. t1 ist der Hook-Punkt: patch/
write_file auf Source liefern das Ergebnis unveraendert zurueck (t2 haengt
Diagnostics an).
"""

from __future__ import annotations

import pytest

from conftest import PLUGIN_ROOT  # noqa: F401 — legt das Plugin auf sys.path

from code_intel.hooks import on_transform_tool_result  # noqa: E402

RESULT = '{"status": "ok", "path": "src/app.py"}'


class TestTrigger:
    def test_patch_on_python_source_returns_result(self):
        out = on_transform_tool_result(
            tool_name="patch",
            args={"path": "/repo/src/app.py", "old_string": "a", "new_string": "b"},
            result=RESULT,
        )
        assert out == RESULT

    def test_write_file_on_typescript_source_returns_result(self):
        out = on_transform_tool_result(
            tool_name="write_file",
            args={"path": "web/ui.tsx", "content": "export const x = 1"},
            result=RESULT,
        )
        assert out == RESULT


class TestNotTriggered:
    @pytest.mark.parametrize("path", [
        "README.md",
        "config.yaml",
        "package.json",
        "notes.txt",
    ])
    def test_non_source_paths_return_none(self, path):
        out = on_transform_tool_result(
            tool_name="patch", args={"path": path}, result=RESULT,
        )
        assert out is None

    @pytest.mark.parametrize("tool_name", ["read_file", "search_files", "terminal", "code_search"])
    def test_other_tools_return_none(self, tool_name):
        out = on_transform_tool_result(
            tool_name=tool_name, args={"path": "/repo/src/app.py"}, result=RESULT,
        )
        assert out is None

    def test_build_artifact_is_not_source(self):
        out = on_transform_tool_result(
            tool_name="patch",
            args={"path": "/repo/node_modules/lib/util.js"},
            result=RESULT,
        )
        assert out is None

    def test_non_string_result_returns_none(self):
        assert on_transform_tool_result(
            tool_name="patch", args={"path": "/repo/src/app.py"}, result={"ok": True},
        ) is None


class TestFailOpen:
    def test_setting_off_returns_none(self, monkeypatch):
        monkeypatch.setenv("CODE_INTEL_TRANSFORM", "0")
        out = on_transform_tool_result(
            tool_name="patch", args={"path": "/repo/src/app.py"}, result=RESULT,
        )
        assert out is None

    @pytest.mark.parametrize("args", [None, {}, {"path": None}, {"path": 42}])
    def test_bad_args_never_raise(self, args):
        assert on_transform_tool_result(
            tool_name="patch", args=args, result=RESULT,
        ) is None

    def test_missing_kwargs_never_raise(self):
        assert on_transform_tool_result() is None

    def test_internal_error_is_swallowed(self, monkeypatch):
        import code_intel._settings as settings_mod

        def boom(key):
            raise RuntimeError("kaputt")

        monkeypatch.setattr(settings_mod, "get_setting", boom)
        assert on_transform_tool_result(
            tool_name="patch", args={"path": "/repo/src/app.py"}, result=RESULT,
        ) is None
