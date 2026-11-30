"""Regressionstests fuer Bughunt-Runde 7, Welle 3 (R7-21 … R7-27)."""

import errno
import os

import pytest

from code_intel._write_guard import guard_write, reject_symlink_target
from code_intel.tools.ast_edit_tools._backup import create_backup
from code_intel.tools.ast_edit_tools.insert import code_insert_before_tool


# ── R7-21: Symlink als Zielpfad ───────────────────────────────────────
def test_reject_symlink_target_flags_link_and_passes_plain_file(tmp_path):
    outside = tmp_path / "outside" / "real.py"
    outside.parent.mkdir()
    outside.write_text("def other():\n    return 1\n", encoding="utf-8")

    project = tmp_path / "project"
    project.mkdir()
    link = project / "mod.py"
    link.symlink_to(outside)

    message = reject_symlink_target(str(link))
    assert message and "symlink" in message
    assert str(outside.resolve()) in message, "realpath muss in der Meldung stehen"

    plain = project / "echt.py"
    plain.write_text("def f():\n    return 1\n", encoding="utf-8")
    assert reject_symlink_target(str(plain)) is None


def test_insert_before_via_symlink_does_not_touch_target(tmp_path):
    outside = tmp_path / "outside" / "real.py"
    outside.parent.mkdir()
    original = "def other():\n    return 1\n"
    outside.write_text(original, encoding="utf-8")

    project = tmp_path / "project"
    project.mkdir()
    link = project / "mod.py"
    link.symlink_to(outside)

    result = code_insert_before_tool(
        path=str(link), symbol="other", code="# INJECTED-VIA-SYMLINK", dry_run=False
    )

    assert "denied" in str(result).lower(), f"kein Verbot gemeldet: {result}"
    assert outside.read_text(encoding="utf-8") == original, "Ziel wurde veraendert"


# ── R7-22: LSP-stderr-Log folgt keinem Symlink ───────────────────────
def test_open_stderr_log_refuses_symlink(tmp_path):
    from code_intel.lsp.bridge.server import open_stderr_log

    victim = tmp_path / "victim.txt"
    victim.write_text("original", encoding="utf-8")
    link = tmp_path / "code_intel_lsp_python_proj_deadbeef.stderr.log"
    link.symlink_to(victim)

    with pytest.raises(OSError) as excinfo:
        open_stderr_log(str(link))
    assert excinfo.value.errno in (errno.ELOOP, errno.EMLINK)
    assert victim.read_text(encoding="utf-8") == "original"


def test_open_stderr_log_appends_to_regular_file(tmp_path):
    from code_intel.lsp.bridge.server import open_stderr_log

    log = tmp_path / "lsp.stderr.log"
    with open_stderr_log(str(log)) as handle:
        handle.write(b"erste Zeile\n")
    with open_stderr_log(str(log)) as handle:
        handle.write(b"zweite Zeile\n")

    assert log.read_text(encoding="utf-8").count("\n") == 2, "Append-Modus erwartet"


# ── R7-23: ungueltige Argumenttypen liefern fmt_err statt Traceback ──
def test_migration_rejects_absolute_file_glob(tmp_path):
    from code_intel.tools.migration import code_migration_tool

    (tmp_path / "m.py").write_text("x = 1\n", encoding="utf-8")
    result = code_migration_tool(
        path=str(tmp_path),
        rules=[{"pattern": "x", "rewrite": "y", "file_glob": "/tmp/*.txt"}],
        dry_run=True,
    )

    text = str(result)
    assert "file_glob" in text, f"Fehlertext erwartet: {text[:200]}"
    assert "NotImplementedError" not in text


def test_todo_finder_rejects_non_string_patterns(tmp_path):
    from code_intel.tools.git import code_todo_finder_tool

    (tmp_path / "m.py").write_text("# TODO: hier\n", encoding="utf-8")
    result = code_todo_finder_tool(path=str(tmp_path), include_patterns=[1])

    text = str(result)
    assert "include_patterns" in text, f"Fehlertext erwartet: {text[:200]}"
    assert "TypeError" not in text


# ── R7-24: guard_write ist ohne Host kein No-op ──────────────────────
def test_guard_write_falls_back_to_denylist_without_host(monkeypatch):
    monkeypatch.setattr("code_intel._write_guard._host_guard", lambda: None)

    assert guard_write("/etc/passwd")
    assert guard_write(os.path.expanduser("~/.ssh/authorized_keys"))
    assert guard_write(os.path.expanduser("~/.aws/credentials"))
    assert guard_write("/home/jo/projekt/normal.py") is None


# ── R7-25: LSP-Response-Cache-Key traegt den Datei-Stempel ───────────
def test_lsp_cache_key_changes_when_file_changes(tmp_path):
    from code_intel.lsp.bridge.server import LSPBridge

    target = tmp_path / "m.py"
    target.write_text("def a():\n    return 1\n", encoding="utf-8")

    bridge = LSPBridge.__new__(LSPBridge)  # nur die Key-Logik, kein Serverstart
    key_before = LSPBridge._cache_key(bridge, "references", str(target), 1, 5)

    stat = target.stat()
    target.write_text("def ab():\n    return 22\n", encoding="utf-8")
    os.utime(target, ns=(stat.st_atime_ns, stat.st_mtime_ns))

    key_after = LSPBridge._cache_key(bridge, "references", str(target), 1, 5)
    assert key_before != key_after, "gleiche mtime, andere Groesse muss den Key aendern"


# ── R7-26: pre_llm-Cache wird bei Dateiänderung verworfen ───────────
def test_pre_llm_cache_invalidates_on_file_change(tmp_path, monkeypatch):
    from code_intel import hooks

    target = tmp_path / "m.py"
    target.write_text("def alt():\n    return 1\n", encoding="utf-8")

    calls = []

    def fake_fetch(abs_path, fref):
        calls.append(abs_path)
        return f"kontext-{len(calls)}"

    monkeypatch.setattr(hooks, "_fetch_symbol_context", fake_fetch)
    monkeypatch.setattr(hooks, "_resolve_file_path", lambda fref: str(target))
    hooks._pre_llm_call_cache.clear()

    first = hooks._process_file_ref(str(target))
    second = hooks._process_file_ref(str(target))
    assert first == second == "kontext-1", "zweiter Aufruf muss aus dem Cache kommen"
    assert len(calls) == 1

    # Andere Groesse statt nur anderem Inhalt: auf Dateisystemen mit 1-s-mtime
    # bleibt st_mtime_ns sonst gleich und der Stempel aendert sich nicht.
    target.write_text("def neu():\n    return 22222\n", encoding="utf-8")

    third = hooks._process_file_ref(str(target))
    assert third == "kontext-2", "nach der Aenderung muss neu gelesen werden"
    assert len(calls) == 2
    hooks._pre_llm_call_cache.clear()


def test_pre_llm_cache_pop_survives_concurrent_expiry(tmp_path, monkeypatch):
    from code_intel import hooks

    target = tmp_path / "m.py"
    target.write_text("def f():\n    return 1\n", encoding="utf-8")

    monkeypatch.setattr(hooks, "_resolve_file_path", lambda fref: str(target))
    monkeypatch.setattr(hooks, "_fetch_symbol_context", lambda a, f: "ctx")
    hooks._pre_llm_call_cache.clear()
    # Abgelaufener Eintrag mit falschem Stempel — der pop darf nicht werfen.
    hooks._pre_llm_call_cache[str(target)] = ("alt", 0.0, (0, 0))

    assert hooks._process_file_ref(str(target)) == "ctx"
    hooks._pre_llm_call_cache.clear()


# ── R7-27: Backup schreibt nicht durch einen Symlink ────────────────
def test_backup_refuses_symlink_created_after_check(tmp_path):
    target = tmp_path / "m.py"
    target.write_text("def f():\n    return 1\n", encoding="utf-8")

    victim = tmp_path / "victim.txt"
    victim.write_text("BITTE-NICHT-ANFASSEN", encoding="utf-8")

    backup = target.with_suffix(target.suffix + ".bak")
    backup.symlink_to(victim)

    error = create_backup(target, b"def f():\n    return 2\n")

    assert error and "symlink" in error.lower()
    assert victim.read_text(encoding="utf-8") == "BITTE-NICHT-ANFASSEN"


def test_backup_writes_regular_file(tmp_path):
    target = tmp_path / "m.py"
    target.write_text("def f():\n    return 1\n", encoding="utf-8")

    assert create_backup(target, b"inhalt") is None
    backup = target.with_suffix(target.suffix + ".bak")
    assert backup.read_bytes() == b"inhalt"
    assert not backup.is_symlink()
