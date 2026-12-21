"""Runde-1-Befunde an der Scan-Pipeline: Fixtures, ERE, Glob, Host-Registry.

Jeder hier geprueften Klasse lag derselbe Fehler zugrunde: ein Muster, das
strukturell nicht treffen kann, meldet trotzdem "Keine Treffer". Die Fixtures
sind die Gegenprobe — findet ein Pattern sein eigenes Beispiel nicht, ist es
kaputt.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from code_intel.bughunt._compat.grep_batch import _glob_match, build_include_flags, grep_batch
from code_intel.bughunt._compat.regex_scan import regex_batch

DATA = Path(__file__).resolve().parents[2] / "bughunt" / "data" / "patterns_data.json"


def _patterns() -> dict[str, dict]:
    raw = json.loads(DATA.read_text(encoding="utf-8"))
    return {p["pattern_id"]: p for group in raw["patterns"].values() for p in group}


#: (pattern_id, Datei relativ zur Projektwurzel, Inhalt) — je ein Positivbeispiel.
SAMPLES: list[tuple[str, str, str]] = [
    ("S002", "app.py", 'api_key = "abcdefghijklmnop1234"\n'),
    ("S004", "db.ts", "db.execute(`SELECT ${x}`)\n"),
    ("S006", "auth.ts", 'jwt_secret = "supersecret"\n'),
    ("S007", "src/app/api/foo/route.ts", "const r = MedusaRequest\n"),
    ("S008", "src/app/api/foo/errors.ts", "console.error(err.message); res.status(500)\n"),
    ("C001", "ui/a.tsx", "try { x() } catch { }\n"),
    ("C002", "ui/b.tsx", "console.log('x')\n"),
    ("C009", "worker.py", "try:\n    x()\nexcept:\n    pass\n"),
    ("T002", "svc.ts", "const handler = (x: number): void => {\n"),
    ("R001", "components/C.tsx", "useEffect(() => {\n"),
    ("A001", "src/admin/D.tsx", "const p = Promise.resolve(1)\n"),
    ("A004", "src/admin/E.tsx", "Prompt.ActionButton disabled\n"),
    ("A005", "src/admin/F.tsx", "try { x() } catch () {\n"),
    ("S009", "s9.py", "eval(user_input)\n"),
    ("S010", "s10.py", "subprocess.run(cmd, shell=True)\n"),
    ("S011", "s11.py", "data = pickle.loads(blob)\n"),
    ("S012", "s12.py", "conf = yaml.load(stream)\n"),
    ("C003", "c3.ts", "for (const it of items) { await load(it) }\n"),
    ("C007", "c7.py", "print('debug')\n"),
    ("C008", "c8.py", "def f(items=[]):\n    pass\n"),
    ("C010", "c10.py", "r = requests.get(url)\n"),
    ("C011", "c11.py", "assert x == 1\n"),
    ("C022", "merge.txt", "<<<<<<< HEAD\n"),
    ("T003", "t3.ts", "const x: any = 1\n"),
    ("R002", "r2.tsx", "items.map((x) => x)\n"),
    ("A002", "src/admin/G.tsx", "<input value={x} />\n"),
    ("A003", "src/admin/H.tsx", "const p = <input value=\"\" />\n"),
    ("G001", "main.go", 'exec.Command("sh", "$x")\n'),
    ("RST001", "lib.rs", "unsafe {\n"),
]


def test_every_fixture_is_found(tmp_path):
    for _pid, rel, text in SAMPLES:
        path = tmp_path / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    patterns = _patterns()
    selected = [patterns[pid] for pid, _rel, _text in SAMPLES]
    # C14: die Bibliothek mischt Engines — grep zeilenbasiert, regex fuer
    # mehrzeilige Muster (C009). Jedes Pattern laeuft durch seine Engine.
    result = grep_batch([p for p in selected if p.get("scan_type") != "regex"],
                        str(tmp_path))
    result.update(regex_batch([p for p in selected if p.get("scan_type") == "regex"],
                              str(tmp_path)))

    missing = [pid for pid, _rel, _text in SAMPLES if not result.get(pid)]
    assert missing == [], f"Pattern(s) finden ihr eigenes Beispiel nicht: {missing}"


MIGRATED_IDS = {"A001", "A004", "A005", "C001", "C002", "R001", "R002",
                "R003", "S002", "S004", "S006", "S008", "T002"}


def test_migrated_queries_are_not_double_escaped():
    """Die 13 Eintraege der Regex-zu-grep-Migration trugen zwei Backslashes.

    Gezielt auf die bekannten IDs: ein kuenftiges Pattern darf fuer Windows-
    Pfade oder Literal-Backslashes sehr wohl zwei Backslashes enthalten.
    """
    pats = _patterns()
    broken = [pid for pid in sorted(MIGRATED_IDS)
              if "\\\\" in (pats[pid].get("scan_query") or "")]
    assert broken == [], f"doppelt escaped: {broken}"


def test_c003_does_not_match_payload():
    """ERE hat C003 aktiviert — ohne \\b traf 'load' in 'payload'."""
    import re

    query = _patterns()["C003"]["scan_query"]
    assert re.search(query, "for (const a of b) { await load(x) }")
    assert not re.search(query, "for (const a of b) { await handler(payload) }")


def test_ere_semantics_are_active():
    """C003 nutzt Gruppen/Quantoren — in BRE traf das nie."""
    query = _patterns()["C003"]["scan_query"]
    assert "(" in query and "|" in query, query


def test_multiline_patterns_use_the_regex_engine():
    """C14: 'except:' und 'pass' stehen in zwei Zeilen — grep sieht nur eine."""
    c009 = _patterns()["C009"]
    assert c009["scan_type"] == "regex"
    assert "(?s)" in c009["scan_query"]


def test_anchored_patterns_do_not_require_column_zero():
    """C14: '^print(' traf nur Spalte 0 — eingerueckter Code blieb unsichtbar."""
    import re

    assert re.search(_patterns()["C007"]["scan_query"], '    print("x")')
    assert re.search(_patterns()["C011"]["scan_query"], "    assert x == 1")
    t003 = _patterns()["T003"]["scan_query"]
    assert re.search(t003, "const v = props as any")


def test_directory_glob_becomes_basename_include():
    assert build_include_flags("**/admin/**/*.tsx") == ("--include", "*.tsx")
    assert build_include_flags("**/api/**/route.ts") == ("--include", "route.ts")


@pytest.mark.parametrize("rel,glob,expected", [
    ("src/admin/page.tsx", "**/admin/**/*.tsx", True),
    ("src/admin/deep/x/page.tsx", "**/admin/**/*.tsx", True),
    ("src/app/page.tsx", "**/admin/**/*.tsx", False),
    ("src/app/api/foo/route.ts", "**/api/**/route.ts", True),
    # "**/" darf auch null Verzeichnisse matchen
    ("src/app/api/route.ts", "**/api/**/route.ts", True),
    ("lib/a.ts", "**/*.{ts,tsx}", True),
    ("lib/a.py", "**/*.{ts,tsx}", False),
])
def test_glob_match(rel, glob, expected):
    assert _glob_match(f"/root/{rel}", "/root", glob) is expected


def test_content_match_ignores_filename(tmp_path):
    """Ein Pattern, das nur im Dateinamen steht, ist kein Treffer."""
    (tmp_path / "needle.py").write_text("harmlos\n", encoding="utf-8")
    result = grep_batch([{"pattern_id": "X", "scan_query": "needle"}], str(tmp_path))
    assert result["X"] == []


def test_code_intel_scan_uses_host_registry(monkeypatch):
    """Nicht get_entry (lokale Registry), sondern hermes_has_tool + dispatch."""
    from code_intel.bughunt import bughunt_scanrunner as runner

    calls: list[tuple[str, object]] = []

    class FakeRegistry:
        def dispatch(self, name, args, **kwargs):
            calls.append((name, args.get("op")))
            return {"status": "ok", "findings": []}

    monkeypatch.setattr("code_intel.bughunt._compat.registry.hermes_has_tool",
                        lambda name: name in ("code_review", "code_search"))
    monkeypatch.setattr("code_intel.bughunt._compat.registry.registry", FakeRegistry())

    out = runner._run_code_intel_scan("code_security_scan", "/tmp")
    assert out["tool_status"] == "ok"
    assert calls == [("code_review", "security_scan")]


def test_code_intel_scan_reports_missing_tool(monkeypatch):
    from code_intel.bughunt import bughunt_scanrunner as runner

    monkeypatch.setattr("code_intel.bughunt._compat.registry.hermes_has_tool", lambda name: False)
    out = runner._run_code_intel_scan("code_todo_finder", "/tmp")
    assert "nicht verfügbar" in out["tool_status"]
    assert out["findings"] == []
