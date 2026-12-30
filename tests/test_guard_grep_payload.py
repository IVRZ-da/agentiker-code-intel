"""t2: Ersatz-Payload fuer grep- und Shell-Read-Blocks (cd/Quote-Pfade, Cache).

Basis 30d: grep-Blocks 931, davon nur 41 mit Payload-Marker (4,4 %) — 653 mit
Regex-Muster (nicht ersetzbar), aber ~180 mit plainem Bezeichner, bei denen die
Pfadaufloesung scheiterte: ``cd /repo && grep …`` loeste relativ gegen die
Session-cwd statt gegen das cd-Ziel auf.
"""

from __future__ import annotations

import importlib
import sys
from pathlib import Path

import pytest

PLUGIN_DIR = Path(__file__).resolve().parent.parent
if str(PLUGIN_DIR.parent) not in sys.path:
    sys.path.insert(0, str(PLUGIN_DIR.parent))


@pytest.fixture(scope="module")
def hooks():
    return importlib.import_module("code_intel.hooks")


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch, hooks):
    for key in ("CODE_INTEL_GREP_GUARD", "CODE_INTEL_READ_FILE_GUARD", "CODE_INTEL_SEARCH_FILES_GUARD"):
        monkeypatch.delenv(key, raising=False)
    hooks._REPLACEMENT_CACHE.clear()


def _project(tmp_path: Path):
    (tmp_path / "mod.py").write_text(
        "def alpha(a):\n    return a\n\n\nclass Beta:\n    pass\n", encoding="utf-8"
    )
    pkg = tmp_path / "src"
    pkg.mkdir()
    (pkg / "app.ts").write_text("export const alpha = 1;\n", encoding="utf-8")
    return tmp_path


def test_grep_cd_prefix_resolves_path(hooks, tmp_path, monkeypatch):
    _project(tmp_path)
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    monkeypatch.chdir(elsewhere)  # weder Session- noch Prozess-cwd ist das Projekt

    out = hooks.on_grep_guard(
        tool_name="terminal",
        args={"command": f"cd {tmp_path} && grep -n alpha mod.py"},
    )

    assert out and out["action"] == "block"
    assert '--- code_search op="search"' in out["message"]
    assert "Ergebnis schon hier" in out["message"]
    assert 'query="alpha"' in out["message"]


def test_grep_cd_dir_scan_resolves_dir(hooks, tmp_path, monkeypatch):
    _project(tmp_path)
    monkeypatch.chdir(tmp_path.parent)

    out = hooks.on_grep_guard(
        tool_name="terminal",
        args={"command": f"cd {tmp_path} && grep -rn alpha ."},
    )

    assert out and '--- code_search op="search"' in out["message"]


def test_grep_quoted_path_gets_payload(hooks, tmp_path, monkeypatch):
    _project(tmp_path)
    monkeypatch.chdir(tmp_path)

    out = hooks.on_grep_guard(
        tool_name="terminal",
        args={"command": f"grep -n alpha '{tmp_path}/mod.py'"},
    )

    assert out and '--- code_search op="search"' in out["message"]


def test_grep_flag_with_value_after_pattern_skips_number(hooks, tmp_path, monkeypatch):
    _project(tmp_path)
    monkeypatch.chdir(tmp_path)

    payload = hooks._grep_hit_payload(
        f"grep -n alpha -A 80 {tmp_path}/mod.py", {}
    )

    assert '--- code_search op="search"' in payload
    assert "query=\"alpha\"" in payload


def test_read_block_payload_with_cd_and_quotes(hooks, tmp_path, monkeypatch):
    _project(tmp_path)
    monkeypatch.chdir(tmp_path.parent)

    out = hooks.on_grep_guard(
        tool_name="terminal",
        args={"command": f"cd {tmp_path} && cat 'mod.py'"},
    )

    assert out and out["action"] == "block"
    assert "code_search op=\"overview\"" in out["message"]
    assert "alpha" in out["message"]


def test_search_replacement_is_cached(hooks, tmp_path, monkeypatch):
    _project(tmp_path)
    file = tmp_path / "mod.py"
    st = file.stat()
    hooks._REPLACEMENT_CACHE[("search", str(file), "alpha")] = (
        (st.st_mtime_ns, st.st_size),
        "CACHED-TEXT",
    )
    assert hooks._search_replacement(str(file), "alpha") == "CACHED-TEXT"
    # Anderer Inhalt (mtime/size) -> kein Cache-Treffer; echter Lauf liefert Payload
    hooks._REPLACEMENT_CACHE[("search", str(file), "alpha")] = ((1, 1), "STALE")
    fresh = hooks._search_replacement(str(file), "alpha")
    assert fresh and fresh != "STALE"
    assert '--- code_search op="search"' in fresh


def test_guard_usage_records_served_payload(hooks, tmp_path, monkeypatch):
    _project(tmp_path)
    seen = []
    monkeypatch.setattr(
        hooks, "_record_guard_usage",
        lambda op, kw: seen.append((op, (kw or {}).get("session_id"))),
    )

    out = hooks.on_grep_guard(
        tool_name="terminal",
        args={"command": f"cd {tmp_path} && grep -n alpha mod.py"},
        session_id="t2-usage",
    )

    assert out and '--- code_search op="search"' in out["message"]
    assert ("search", "t2-usage") in seen, seen


def test_grep_cd_regex_pattern_gets_no_payload(hooks, tmp_path, monkeypatch):
    _project(tmp_path)
    monkeypatch.chdir(tmp_path.parent)

    assert hooks._grep_hit_payload(f"cd {tmp_path} && grep -n 'al.*a' mod.py", {}) == ""


def test_grep_cd_glob_path_gets_no_payload(hooks, tmp_path, monkeypatch):
    _project(tmp_path)
    monkeypatch.chdir(tmp_path.parent)

    assert hooks._grep_hit_payload(f"cd {tmp_path} && grep -n alpha src/*.py", {}) == ""


# ── Review t2 Runde 1 ──────────────────────────────────────────────────────


def test_flags_with_value_before_pattern_blocks_and_payloads(hooks, tmp_path, monkeypatch):
    # Nicht tmp_path: "pytest-of-…" matcht \bpytest\b in _ALLOWED
    import shutil
    import tempfile
    from pathlib import Path

    work = Path(tempfile.mkdtemp(prefix="ci_t2_"))
    try:
        _project(work)
        monkeypatch.chdir(work)
        file = work / "mod.py"

        assert hooks.classify_terminal_command(f"grep -A 80 alpha {file}") == "block"
        out = hooks.on_grep_guard(
            tool_name="terminal", args={"command": f"grep -A 80 alpha {file}"}
        )
        assert out and '--- code_search op="search"' in out["message"]
        assert 'query="alpha"' in out["message"]
    finally:
        shutil.rmtree(work, ignore_errors=True)


def test_chained_cd_resolves_final_dir(hooks, tmp_path, monkeypatch):
    root = tmp_path / "repo"
    (root / "src").mkdir(parents=True)
    (root / "src" / "app.ts").write_text("export const alpha = 1;\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)

    out = hooks.on_grep_guard(
        tool_name="terminal",
        args={"command": f"cd {root} && cd src && grep -n alpha app.ts"},
    )
    assert out and '--- code_search op="search"' in out["message"]
    assert str(root / "src" / "app.ts") in out["message"]


def test_cd_after_grep_does_not_change_base(hooks, tmp_path, monkeypatch):
    root = tmp_path / "repo"
    (root / "src").mkdir(parents=True)
    (root / "src" / "app.ts").write_text("export const alpha = 1;\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)

    out = hooks.on_grep_guard(
        tool_name="terminal",
        args={"command": f"cd {root} && grep -n alpha src/app.ts && cd /tmp"},
    )
    assert out and '--- code_search op="search"' in out["message"]


def test_cd_dash_dash_and_dash_p(hooks, tmp_path, monkeypatch):
    _project(tmp_path)
    monkeypatch.chdir(tmp_path.parent)

    for cmd in (
        f"cd -- {tmp_path} && grep -n alpha mod.py",
        f"cd -P {tmp_path} && grep -n alpha mod.py",
    ):
        out = hooks.on_grep_guard(tool_name="terminal", args={"command": cmd})
        assert out and '--- code_search op="search"' in out["message"], cmd


def test_range_ticket_guard_uses_cd_base(hooks, tmp_path, monkeypatch):
    _project(tmp_path)
    monkeypatch.chdir(tmp_path.parent)

    out = hooks.on_grep_guard(
        tool_name="terminal",
        args={"command": f"cd {tmp_path} && head -20 mod.py"},
        session_id="t2-range-cd",
    )
    assert out and out["action"] == "block"


def test_concrete_call_uses_absolute_path_after_cd(hooks, tmp_path, monkeypatch):
    _project(tmp_path)
    monkeypatch.chdir(tmp_path.parent)

    out = hooks.on_grep_guard(
        tool_name="terminal",
        args={"command": f"cd {tmp_path} && grep -n alpha mod.py"},
    )
    assert out
    assert f'path="{tmp_path}/mod.py"' in out["message"]
    assert 'path="mod.py"' not in out["message"]


def test_dir_with_source_only_in_subdir_gets_payload(hooks, tmp_path, monkeypatch):
    root = tmp_path / "frontend"
    (root / "src").mkdir(parents=True)
    (root / "src" / "app.ts").write_text("export const alpha = 1;\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)

    out = hooks.on_grep_guard(
        tool_name="terminal",
        args={"command": f"cd {root} && grep -rn alpha ."},
    )
    assert out and '--- code_search op="search"' in out["message"]


def test_quoted_css_path_blocks(hooks):
    assert hooks.classify_terminal_command('grep alpha "src/app.css"') == "block"


def test_replacement_payload_skips_build_artifacts(hooks, tmp_path, monkeypatch):
    nm = tmp_path / "node_modules" / "pkg"
    nm.mkdir(parents=True)
    (nm / "index.js").write_text("function alpha() { return 1; }\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)

    assert hooks._replacement_payload("cat node_modules/pkg/index.js", {}) == ""


def test_search_replacement_dir_cache_uses_time_window(hooks, tmp_path, monkeypatch):
    import time

    _project(tmp_path)
    bucket = int(time.time() // 30)
    key = ("search", str(tmp_path), "alpha")
    hooks._REPLACEMENT_CACHE[key] = ((0, bucket), "DIR-CACHED")
    assert hooks._search_replacement(str(tmp_path), "alpha") == "DIR-CACHED"
    hooks._REPLACEMENT_CACHE[key] = ((0, bucket - 1), "DIR-STALE")
    fresh = hooks._search_replacement(str(tmp_path), "alpha")
    assert fresh != "DIR-STALE" and '--- code_search op="search"' in fresh


# ── Review t2 Runde 2 ──────────────────────────────────────────────────────


def test_unquoted_css_path_blocks(hooks):
    assert hooks.classify_terminal_command("grep -n alpha src/app.css") == "block"


def test_concrete_call_cd_after_grep_keeps_first_dir(hooks, tmp_path, monkeypatch):
    a = tmp_path / "a"
    b = tmp_path / "b"
    a.mkdir()
    b.mkdir()
    (a / "mod.py").write_text("def alpha():\n    pass\n", encoding="utf-8")
    (b / "mod.py").write_text("def beta():\n    pass\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path.parent)

    out = hooks.on_grep_guard(
        tool_name="terminal",
        args={"command": f"cd {a} && grep -n alpha mod.py && cd {b}"},
    )
    assert out
    assert f'path="{a}/mod.py"' in out["message"]
    assert f'path="{b}/mod.py"' not in out["message"]


def test_subshell_cd_resolves_payload(hooks, tmp_path, monkeypatch):
    import shutil
    import tempfile
    from pathlib import Path

    work = Path(tempfile.mkdtemp(prefix="ci_t2_sub_"))
    try:
        _project(work)
        monkeypatch.chdir(tmp_path.parent)

        out = hooks.on_grep_guard(
            tool_name="terminal",
            args={"command": f"(cd {work} && grep -n alpha mod.py)"},
        )
        assert out and '--- code_search op="search"' in out["message"]
    finally:
        shutil.rmtree(work, ignore_errors=True)


def test_quoted_cd_in_echo_is_no_base(hooks, tmp_path, monkeypatch):
    _project(tmp_path)
    monkeypatch.chdir(tmp_path.parent)
    body = tmp_path / "mod.py"

    out = hooks.on_grep_guard(
        tool_name="terminal",
        args={"command": f'echo "x && cd /tmp" && cd {tmp_path} && grep -n alpha mod.py'},
    )
    assert out and f'path="{tmp_path}/mod.py"' in out["message"]
    assert body.exists()
