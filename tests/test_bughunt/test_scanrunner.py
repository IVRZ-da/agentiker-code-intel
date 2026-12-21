"""Tests for bughunt_scanrunner — grep-basierte automatische Scans."""



# ═══════════════════════════════════════════════════════════════════════
# _parse_grep_line
# ═══════════════════════════════════════════════════════════════════════

class TestParseGrepLine:
    """_parse_grep_line — einzelne grep-Zeile parsen."""

    def test_normal_line(self):
        from code_intel.bughunt._compat.grep_batch import _parse_grep_line  # C15: eine Quelle
        result = _parse_grep_line("src/file.ts:42:const x = 1")
        assert result is not None
        assert result["file"] == "src/file.ts"
        assert result["line"] == 42
        assert result["match"] == "const x = 1"

    def test_line_with_colon_in_path(self):
        from code_intel.bughunt._compat.grep_batch import _parse_grep_line  # C15: eine Quelle
        # Windows-Pfad mit Doppelpunkt
        result = _parse_grep_line("C:\\\\src\\\\file.ts:10:hello world")
        assert result is not None
        assert result["file"] in ("C:\\\\src\\\\file.ts", "C:\\src\\file.ts")
        assert result["line"] == 10

    def test_empty_line(self):
        from code_intel.bughunt._compat.grep_batch import _parse_grep_line  # C15: eine Quelle
        assert _parse_grep_line("") is None

    def test_binary_file_warning(self):
        from code_intel.bughunt._compat.grep_batch import _parse_grep_line  # C15: eine Quelle
        assert _parse_grep_line("Binary file matches") is None

    def test_no_match_pattern(self):
        from code_intel.bughunt._compat.grep_batch import _parse_grep_line  # C15: eine Quelle
        assert _parse_grep_line("just some text without line number") is None

    def test_long_match_truncated(self):
        from code_intel.bughunt._compat.grep_batch import _parse_grep_line  # C15: eine Quelle
        long = "f.ts:1:" + "x" * 500
        result = _parse_grep_line(long)
        assert result is not None
        assert len(result["match"]) <= 300


# ═══════════════════════════════════════════════════════════════════════
# run_grep_scan
# ═══════════════════════════════════════════════════════════════════════

class TestRunGrepScan:
    """run_grep_scan — grep-Scans auf echten Dateien."""

    def test_finds_matches(self, tmp_path):
        from code_intel.bughunt.bughunt_scanrunner import run_grep_scan

        # Testdatei anlegen
        (tmp_path / "src").mkdir()
        (tmp_path / "src" / "app.ts").write_text(
            "const x = 1\nconst secret = 'abc'\nconst y = 2\n"
        )

        results = run_grep_scan("secret", "*.ts", str(tmp_path))
        assert len(results) == 1
        assert results[0]["file"].endswith("app.ts")
        assert results[0]["line"] == 2
        assert "secret" in results[0]["match"]

    def test_no_matches(self, tmp_path):
        from code_intel.bughunt.bughunt_scanrunner import run_grep_scan

        (tmp_path / "test.txt").write_text("hello world")
        results = run_grep_scan("nonexistent", "*.txt", str(tmp_path))
        assert results == []

    def test_invalid_path(self):
        from code_intel.bughunt.bughunt_scanrunner import run_grep_scan
        results = run_grep_scan("test", "*.py", "/nonexistent/path/xyz789")
        assert results == []  # Graceful degradation

    def test_multiple_files(self, tmp_path):
        from code_intel.bughunt.bughunt_scanrunner import run_grep_scan

        (tmp_path / "a.ts").write_text("const key = '123'\n")
        (tmp_path / "b.ts").write_text("const key = '456'\n")

        results = run_grep_scan("key", "*.ts", str(tmp_path))
        assert len(results) == 2

    def test_glob_with_braces(self, tmp_path):
        """Glob-Patterns wie **/*.{ts,tsx} werden korrekt aufgelöst."""
        from code_intel.bughunt.bughunt_scanrunner import run_grep_scan

        (tmp_path / "a.ts").write_text("const x = 1\n")
        (tmp_path / "a.tsx").write_text("const x = 2\n")

        results = run_grep_scan("const x", "**/*.{ts,tsx}", str(tmp_path))
        assert len(results) == 2

    def test_glob_simple(self, tmp_path):
        from code_intel.bughunt.bughunt_scanrunner import run_grep_scan

        (tmp_path / "data.py").write_text("import os\n")
        (tmp_path / "data.js").write_text("import os\n")

        results = run_grep_scan("import", "*.py", str(tmp_path))
        assert len(results) == 1


# ═══════════════════════════════════════════════════════════════════════
# get_scan_summary
# ═══════════════════════════════════════════════════════════════════════

class TestGetScanSummary:
    """get_scan_summary — menschenlesbare Zusammenfassung."""

    def test_auto_findings_summary(self):
        from code_intel.bughunt.bughunt_scanrunner import get_scan_summary
        result = get_scan_summary({
            "auto_findings": [
                {"severity": "P0", "file": "a.ts"},
                {"severity": "P0", "file": "b.ts"},
                {"severity": "P1", "file": "c.ts"},
            ],
            "manual_instructions": [],
            "auto_count": 3,
            "manual_count": 0,
        })
        assert isinstance(result, str)
        assert "3" in result
        assert "P0" in result
        assert "P1" in result

    def test_no_auto_findings(self):
        from code_intel.bughunt.bughunt_scanrunner import get_scan_summary
        result = get_scan_summary({
            "auto_findings": [],
            "manual_instructions": ["🔧 S001: Bitte manuell scannen"],
            "auto_count": 0,
            "manual_count": 1,
        })
        assert "Keine automatischen Treffer" in result
        assert "S001" in result

    def test_empty(self):
        from code_intel.bughunt.bughunt_scanrunner import get_scan_summary
        result = get_scan_summary({
            "auto_findings": [],
            "manual_instructions": [],
            "auto_count": 0,
            "manual_count": 0,
        })
        assert isinstance(result, str)
        assert len(result) > 0


# ═══════════════════════════════════════════════════════════════════════
# batch_grep_scans
# ═══════════════════════════════════════════════════════════════════════

class TestBatchGrepScans:
    """batch_grep_scans — mehrere Patterns parallel."""

    def test_mixed_patterns(self, tmp_path):
        from code_intel.bughunt.bughunt_scanrunner import batch_grep_scans

        (tmp_path / "app.ts").write_text(
            "const api_key = '12345';\nconsole.log('test');\n" * 3
        )

        patterns = [
            {"pattern_id": "S002", "name": "Secrets", "severity": "P0",
             "category": "security", "scan_type": "grep",
             "scan_query": "api_key", "scan_file_glob": "*.ts",
             "description": "Test", "fix_description": "Fix"},
            {"pattern_id": "S001", "name": "execSync", "severity": "P0",
             "category": "security", "scan_type": "code_search",
             "scan_query": "execSync", "scan_file_glob": "*.ts",
             "description": "Test", "fix_description": "Fix"},
        ]
        result = batch_grep_scans(patterns, str(tmp_path))
        assert result["auto_count"] > 0  # Secrets als Treffer
        # R9-34: Notizen (✅/ℹ️/⚠️) stehen in scan_notes, nicht bei den
        # Handlungsauftraegen.
        assert result["scan_note_count"] == 2
        assert len(result["scan_notes"]) == 2
        assert result["manual_count"] == 0

    def test_all_grep_patterns(self, tmp_path):
        from code_intel.bughunt.bughunt_scanrunner import batch_grep_scans

        (tmp_path / "test.py").write_text("eval('print(1)')\n")

        patterns = [
            {"pattern_id": "S009", "name": "Python eval", "severity": "P0",
             "category": "security", "scan_type": "grep",
             "scan_query": "eval(", "scan_file_glob": "*.py",
             "description": "Test", "fix_description": "Fix"},
        ]
        result = batch_grep_scans(patterns, str(tmp_path))
        assert result["auto_count"] == 1
        assert result["auto_findings"][0]["file"].endswith("test.py")
        assert result["auto_findings"][0]["pattern_id"] == "S009"

    def test_no_patterns(self, tmp_path):
        from code_intel.bughunt.bughunt_scanrunner import batch_grep_scans
        result = batch_grep_scans([], str(tmp_path))
        assert result["auto_count"] == 0
        assert result["manual_count"] == 0

    def test_unknown_scan_type(self, tmp_path):
        from code_intel.bughunt.bughunt_scanrunner import batch_grep_scans
        patterns = [{"pattern_id": "X001", "name": "Custom",
                     "scan_type": "invalid_type", "scan_query": ""}]
        result = batch_grep_scans(patterns, str(tmp_path))
        assert "Unbekannter Scan-Typ" in result["manual_instructions"][0]


# ═══════════════════════════════════════════════════════════════════════
# _run_code_intel_scan — code-intel basierte Scans
# ═══════════════════════════════════════════════════════════════════════

class TestRunCodeIntelScan:
    """_run_code_intel_scan — Dispatch für code_security_scan, search_by_error, todo_finder."""

    def test_graceful_degradation_when_tool_missing(self):
        """🔴 F2: Wenn Tool nicht registriert → graceful Fallback, kein Crash."""
        from code_intel.bughunt.bughunt_scanrunner import _run_code_intel_scan
        result = _run_code_intel_scan("code_security_scan", "/tmp")
        assert "findings" in result
        assert isinstance(result["findings"], list)
        assert "tool_status" in result

    def test_unknown_scan_type(self):
        """Unbekannter scan_type → leer + Status."""
        from code_intel.bughunt.bughunt_scanrunner import _run_code_intel_scan
        result = _run_code_intel_scan("nonexistent_scan", "/tmp")
        assert result["findings"] == []
        assert "unknown_scan_type" in result["tool_status"]

    def test_map_security_severity(self):
        """_map_security_severity mappt korrekt."""
        from code_intel.bughunt.bughunt_scanrunner import _map_security_severity
        assert _map_security_severity("CRITICAL") == "P0"
        assert _map_security_severity("HIGH") == "P1"
        assert _map_security_severity("MEDIUM") == "P2"
        assert _map_security_severity("LOW") == "P3"
        assert _map_security_severity("INFO") == "INFO"
        assert _map_security_severity("unknown") == "P2"


# ═══════════════════════════════════════════════════════════════════════
# batch_grep_scans — code-intel Scan-Typen Integration
# ═══════════════════════════════════════════════════════════════════════

class TestBatchScansWithCodeIntel:
    """batch_grep_scans — neue code-intel scan_types."""

    def test_code_security_scan_type_graceful(self, tmp_path):
        """code_security_scan ohne Registry → graceful degradation."""
        from code_intel.bughunt.bughunt_scanrunner import batch_grep_scans
        patterns = [{
            "pattern_id": "S020", "name": "Security Scan",
            "severity": "P0", "category": "security",
            "scan_type": "code_security_scan",
            "scan_query": "", "scan_file_glob": "",
            "description": "Test", "fix_description": "Fix",
        }]
        result = batch_grep_scans(patterns, str(tmp_path))
        # Kein Crash — entweder Findings oder Hinweis
        assert "auto_findings" in result
        assert "manual_instructions" in result
        # Wenn Tool nicht verfügbar → Hinweis in scan_notes (R9-34)
        if result["auto_count"] == 0:
            assert any("⚠️" in i or "ℹ️" in i for i in result["scan_notes"])

    def test_code_search_by_error_type_graceful(self, tmp_path):
        """code_search_by_error ist eine ausfuehrbare Instruction, kein Auto-Scan."""
        from code_intel.bughunt.bughunt_scanrunner import batch_grep_scans
        patterns = [{
            "pattern_id": "C020", "name": "Error Handler",
            "severity": "P2", "category": "code-quality",
            "scan_type": "code_search_by_error",
            "scan_query": "", "scan_file_glob": "",
            "description": "Test", "fix_description": "Fix",
        }]
        result = batch_grep_scans(patterns, str(tmp_path))
        assert result["auto_findings"] == []
        line = next(msg for msg in result["manual_instructions"] if "C020" in msg)
        # Die Zeile muss den Pflichtparameter nennen, sonst ist sie nicht ausfuehrbar.
        assert "op=search_by_error" in line and "error=<Fehlertext>" in line

    def test_todo_finder_type_graceful(self, tmp_path):
        """code_todo_finder ohne Registry → graceful degradation."""
        from code_intel.bughunt.bughunt_scanrunner import batch_grep_scans
        patterns = [{
            "pattern_id": "C021", "name": "Stale TODOs",
            "severity": "P3", "category": "code-quality",
            "scan_type": "code_todo_finder",
            "scan_query": "", "scan_file_glob": "",
            "description": "Test", "fix_description": "Fix",
        }]
        result = batch_grep_scans(patterns, str(tmp_path))
        assert "auto_findings" in result
        assert "manual_instructions" in result

    def test_mixed_grep_and_code_intel_patterns(self, tmp_path):
        """Grep + code_intel Patterns gemischt — kein Crash."""
        from code_intel.bughunt.bughunt_scanrunner import batch_grep_scans
        (tmp_path / "test.py").write_text("eval('print(1)')\n")
        patterns = [
            {"pattern_id": "S009", "name": "Python eval", "severity": "P0",
             "category": "security", "scan_type": "grep",
             "scan_query": "eval(", "scan_file_glob": "*.py",
             "description": "", "fix_description": ""},
            {"pattern_id": "S020", "name": "Security Scan", "severity": "P0",
             "category": "security", "scan_type": "code_security_scan",
             "scan_query": "", "scan_file_glob": "",
             "description": "", "fix_description": ""},
        ]
        result = batch_grep_scans(patterns, str(tmp_path))
        assert result["auto_count"] >= 0
        # 1 Treffer-Notiz (grep) + 1 Notiz/Handlungsauftrag (code_intel)
        assert len(result["scan_notes"]) + len(result["manual_instructions"]) == 2
        assert "auto_findings" in result


class TestCodeSearchPatternsAreDispatched:
    """Regex-Patterns laufen als grep — und heissen seit 0.6.12 auch so.

    Vorher trugen sie ``scan_type="code_search"``, obwohl ``scan_query`` ein
    Regex war (code_search ist ein AST-Tool). Der Sonderfall im Scanrunner
    kaschierte das. Der Umbau hat die 13 Eintraege auf ``grep`` umgestellt;
    diese Tests halten beide Seiten fest: grep laeuft, und das falsche Label
    kommt nicht zurueck.
    """

    def test_grep_patterns_run_as_grep(self, tmp_path):
        import json
        from pathlib import Path as _Path

        from code_intel.bughunt.bughunt_scanrunner import batch_grep_scans

        patterns_file = (
            _Path(__file__).resolve().parent.parent.parent
            / "bughunt" / "data" / "patterns_data.json"
        )
        data = json.loads(patterns_file.read_text(encoding="utf-8"))
        groups = data["patterns"] if isinstance(data["patterns"], dict) else {"_": data["patterns"]}
        candidates = [
            p for group in groups.values() for p in group
            if p.get("scan_type") in ("grep", "code_search") and p.get("scan_query")
        ]
        assert candidates, "keine grep-Patterns in der Bibliothek"

        (tmp_path / "app.ts").write_text("console.log('x');\nexecSync('ls');\n")
        result = batch_grep_scans(candidates[:3], str(tmp_path))

        # R9-34: die Lauf-Notizen stehen in scan_notes
        status = [
            m for m in result["scan_notes"]
            if "automatisch erfasst" in m or "Keine Treffer (grep)" in m
        ]
        assert len(status) == len(candidates[:3]), result["scan_notes"]

    def test_library_has_no_mislabelled_code_search(self):
        """Regex-Patterns tragen nicht mehr das AST-Label."""
        import json
        from pathlib import Path as _Path

        patterns_file = (
            _Path(__file__).resolve().parent.parent.parent
            / "bughunt" / "data" / "patterns_data.json"
        )
        data = json.loads(patterns_file.read_text(encoding="utf-8"))
        groups = data["patterns"] if isinstance(data["patterns"], dict) else {"_": data["patterns"]}
        mislabelled = [
            p.get("pattern_id") for group in groups.values() for p in group
            if p.get("scan_type") == "code_search"
        ]
        assert not mislabelled, f"noch als code_search deklariert: {mislabelled}"


class TestStructuralScansUseCodeIntel:
    """C021/C024 suchten vorher per grep nach dem Tool-Namen selbst."""

    def test_scan_map_has_structural_scans(self):
        from code_intel.bughunt.bughunt_scanrunner import _CODE_INTEL_SCAN_MAP as M

        assert M["code_duplicates"]["tool"] == "code_review"
        assert M["code_duplicates"]["op"] == "duplicates"
        assert M["code_unused_finder"]["tool"] == "code_review"
        assert M["code_unused_finder"]["op"] == "unused_finder"

    def test_duplicates_extractor(self):
        from code_intel.bughunt.bughunt_scanrunner import _CODE_INTEL_SCAN_MAP as M

        payload = {"duplicates": [{"size": 2, "functions": [
            {"name": "f", "file": "a.py", "line": 10},
            {"name": "f", "file": "b.py", "line": 20},
        ]}]}
        findings = M["code_duplicates"]["finding_extractor"](payload)
        assert len(findings) == 1
        assert findings[0]["file"] == "a.py"
        assert findings[0]["line"] == 10
        assert "f (a.py:10)" in findings[0]["evidence"]

    def test_unused_extractor(self):
        from code_intel.bughunt.bughunt_scanrunner import _CODE_INTEL_SCAN_MAP as M

        payload = {"files": [{"file": "x.py", "unused": [
            {"name": "os", "line": 1, "statement": "import os"},
        ]}]}
        findings = M["code_unused_finder"]["finding_extractor"](payload)
        assert len(findings) == 1
        assert findings[0]["file"] == "x.py"
        assert findings[0]["evidence"] == "import os"

    def test_extractors_survive_empty_payload(self):
        from code_intel.bughunt.bughunt_scanrunner import _CODE_INTEL_SCAN_MAP as M

        for scan_type in ("code_duplicates", "code_unused_finder"):
            assert M[scan_type]["finding_extractor"]({}) == []
            assert M[scan_type]["finding_extractor"](None) == []
