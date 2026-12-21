"""R16-01/02/03/13: Gegenprobe und Severity werden einmal berechnet.

* S010 (subprocess shell=True) laeuft durch dieselbe Gegenprobe wie S023
* ein Kommentar, der shell=True nur erwaehnt, ist kein P0 mehr
* ``n // 2`` in Python ist eine Division, kein Kommentar
* in JS/TS ist ``#`` kein Kommentar und ein RegExp-Literal wird uebersprungen
* ``severity_reason`` ueberlebt den Speicherpfad (Antwort == Session)
"""
from __future__ import annotations

import json

from code_intel.bughunt import bughunt_core as core
from code_intel.bughunt.bughunt_hooks import (
    _language_for,
    _strip_code_comment,
    _verify_command_injection,
)
from code_intel.bughunt.tools.scan import (
    _finalize_candidates,
    _looks_like_command_injection,
    bug_hunt_scan,
)


def _write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return str(path)


# ── R16-01: S010 zaehlt als Command-Injection-Muster ────────────────────


def test_s010_is_treated_as_command_injection():
    assert _looks_like_command_injection({"pattern_id": "S010"})
    assert _looks_like_command_injection(
        {"title": "Python subprocess(shell=True) ohne Validierung"})
    assert not _looks_like_command_injection({"pattern_id": "C011", "title": "assert"})


def test_comment_only_shell_true_is_not_kept(tmp_path):
    f = _write(tmp_path / "comment.py",
               "def note():\n"
               "    # subprocess.run(cmd, shell=True) waere gefaehrlich\n"
               "    return 1\n")
    finding = {"pattern_id": "S010", "file": f, "line": 2, "title": "subprocess shell=True"}
    assert _verify_command_injection(finding) is False


def test_real_shell_true_stays(tmp_path):
    f = _write(tmp_path / "app.py",
               "import subprocess\n"
               "subprocess.run(cmd, shell=True)\n")
    finding = {"pattern_id": "S010", "file": f, "line": 2, "title": "subprocess shell=True"}
    assert _verify_command_injection(finding) is True


# ── R16-03: Sprachabhaengige Kommentarzeichen ──────────────────────────


def test_python_floor_division_is_not_a_comment():
    line = "    return subprocess.run([cmd], timeout=n // 2, shell=True)\n"
    assert _strip_code_comment(line, "py") == line


def test_js_floor_division_still_comment():
    line = "run(cmd, {shell: true}); // n // 2\n"
    assert _strip_code_comment(line, "ts") == "run(cmd, {shell: true}); "


def test_js_hash_is_not_a_comment():
    line = "class A { #secret = 1; exec(cmd, {shell: true}); }\n"
    assert _strip_code_comment(line, "ts") == line


def test_js_regexp_literal_is_skipped():
    line = r"const re = /a\/\/b/; exec(cmd, {shell: true});" + "\n"
    assert _strip_code_comment(line, "js") == line


def test_backtick_escape_is_respected():
    line = r"const s = `a\`b`; exec(cmd, {shell: true});" + "\n"
    assert _strip_code_comment(line, "ts") == line


def test_language_for():
    assert _language_for("/x/app.TSX") == "tsx"
    assert _language_for("Makefile") == ""
    assert _language_for("a/b/c.py") == "py"


def test_floor_division_finding_stays_p0(tmp_path):
    """e2e: der P0 darf durch ``//`` nicht zu P3 werden."""
    f = _write(tmp_path / "floor.py",
               "import subprocess\n"
               "def run(cmd, n):\n"
               "    return subprocess.run([cmd], timeout=n // 2, shell=True)\n")
    finding = {"pattern_id": "S023", "file": f, "line": 3, "title": "Command Injection"}
    assert _verify_command_injection(finding) is True


# ── R16-02: Severity einmal, Grund bleibt ──────────────────────────────


def test_finalize_keeps_reason():
    scan_result = {"auto_findings": [
        {"title": "t", "severity": "P0", "file": "/x/tests/test_a.py", "line": 1,
         "pattern_id": "C011", "description": "assert"},
    ]}
    assert _finalize_candidates(scan_result) == 1
    c = scan_result["auto_findings"][0]
    assert (c["severity"], c["severity_reason"]) == ("P3", "fixture")
    assert c["severity_raw"] == "P0"
    assert "Fixture-Pfad: Severity P0 -> P3" in c["description"]
    # zweiter Aufruf darf den Grund nicht verlieren
    _finalize_candidates(scan_result)
    assert c["severity_reason"] == "fixture"


def test_answer_and_session_agree(tmp_path, monkeypatch):
    monkeypatch.setenv("SCOUT_DATA_DIR", str(tmp_path / "data"))
    project = tmp_path / "proj"
    _write(project / "src" / "app.py", "import subprocess\nsubprocess.run(c, shell=True)\n")
    _write(project / "tests" / "test_x.py", "import subprocess\nsubprocess.run(c, shell=True)\n")

    session = core.BugHuntSession(project=str(project))
    sid = core.save_session(session)
    out = json.loads(bug_hunt_scan({
        "session_id": sid, "path": str(project), "patterns": ["S010"],
        "auto_add_findings": True,
    }))
    stored = core.load_session(sid).findings
    by_key = {(f.get("file"), f.get("line")): f for f in stored}
    assert out.get("status") == "ok", out
    for cand in out.get("auto_findings") or []:
        key = (cand.get("file"), cand.get("line"))
        if key not in by_key:
            continue
        assert cand["severity"] == by_key[key]["severity"]
        # R16-02: der Grund steht in Antwort UND Session
        note = {"fixture": "Fixture-Pfad", "gegenprobe": "Gegenprobe"}.get(
            cand.get("severity_reason") or "")
        if note:
            assert note in by_key[key].get("description", "")
