"""Tests für die Scan-Pfad-Ausschlüsse und den Python-Regex-Scanner.

Hintergrund: der Pattern-Scan lief über die gesamte Projektwurzel, inklusive
``node_modules``. Beim Bug-Hunt in einem Node-Projekt kamen 41 von 41 Treffern
aus ``node_modules/@types/node`` — Fremdcode als Rauschen im Report. Die 19
Security-Patterns mit ``scan_type=code_security_scan`` lieferten gleichzeitig
gar nichts, weil sie auf ein code_intel-Tool zeigten, dessen Ausgabe ein
Rich-Panel ist. Beides ist hier abgesichert.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from code_intel.bughunt._compat.regex_scan import compile_flags, regex_batch
from code_intel.bughunt._compat.scan_paths import (
    build_exclude_flags,
    file_patterns,
    is_excluded_dir,
    is_excluded_file,
    iter_source_files,
)

# ═══════════════════════════════════════════════════════════════════════
# scan_paths
# ═══════════════════════════════════════════════════════════════════════

class TestExcludes:
    def test_node_modules_ist_ausgeschlossen(self):
        assert is_excluded_dir("node_modules")
        assert is_excluded_dir("dist")
        assert is_excluded_dir(".git")
        assert is_excluded_dir(".venv")

    def test_quellverzeichnisse_bleiben_drin(self):
        # docs/ und examples/ enthalten echten Code und dürfen nicht verschwinden.
        assert not is_excluded_dir("src")
        assert not is_excluded_dir("docs")
        assert not is_excluded_dir("examples")

    def test_lockfiles_und_minifiziertes_ausgeschlossen(self):
        assert is_excluded_file("package-lock.json")
        assert is_excluded_file("app.min.js")
        assert not is_excluded_file("app.js")

    def test_grep_flags_enthalten_exclude_dir(self):
        flags = build_exclude_flags()
        assert "--exclude-dir" in flags
        assert "node_modules" in flags
        # Jedes Verzeichnis braucht sein eigenes Flag.
        assert flags.count("--exclude-dir") >= 10

    def test_env_var_erweitert_die_liste(self, monkeypatch):
        monkeypatch.setenv("SCOUT_SCAN_EXCLUDES", "generated, fixtures")
        assert is_excluded_dir("generated")
        assert is_excluded_dir("fixtures")
        assert "generated" in build_exclude_flags()

    def test_file_patterns_loest_braces_auf(self):
        assert file_patterns("**/*.{ts,tsx}") == ("*.ts", "*.tsx")
        assert file_patterns("**/*.py") == ("*.py",)
        assert file_patterns("") == ()


class TestIterSourceFiles:
    def test_fremdcode_wird_uebersprungen(self, tmp_path: Path):
        (tmp_path / "src").mkdir()
        (tmp_path / "src" / "app.py").write_text("x = 1\n")
        (tmp_path / "node_modules" / "pkg").mkdir(parents=True)
        (tmp_path / "node_modules" / "pkg" / "index.js").write_text("var x = 1\n")
        (tmp_path / "dist").mkdir()
        (tmp_path / "dist" / "bundle.js").write_text("x\n")

        gefunden = [p.relative_to(tmp_path).as_posix() for p in iter_source_files(tmp_path)]
        assert gefunden == ["src/app.py"]

    def test_glob_filtert_endungen(self, tmp_path: Path):
        (tmp_path / "a.py").write_text("x\n")
        (tmp_path / "b.ts").write_text("x\n")
        gefunden = sorted(p.name for p in iter_source_files(tmp_path, "**/*.ts"))
        assert gefunden == ["b.ts"]


# ═══════════════════════════════════════════════════════════════════════
# regex_scan
# ═══════════════════════════════════════════════════════════════════════

class TestRegexScan:
    def test_findet_treffer_mit_zeile(self, tmp_path: Path):
        (tmp_path / "app.py").write_text("import os\nos.system('ls')\n")
        result = regex_batch(
            [{"pattern_id": "P1", "scan_query": r"os\.system\(", "scan_file_glob": "**/*.py"}],
            str(tmp_path),
        )
        assert len(result["P1"]) == 1
        assert result["P1"][0]["line"] == 2
        assert "os.system" in result["P1"][0]["match"]

    def test_flags_steuern_gross_klein(self, tmp_path: Path):
        (tmp_path / "a.py").write_text("HASHLIB.MD5(x)\n")
        ohne = regex_batch([{"pattern_id": "P", "scan_query": r"hashlib\.md5", "scan_file_glob": "**/*.py"}], str(tmp_path))
        mit = regex_batch([{"pattern_id": "P", "scan_query": r"hashlib\.md5", "scan_file_glob": "**/*.py", "scan_flags": "i"}], str(tmp_path))
        assert ohne["P"] == []
        assert len(mit["P"]) == 1

    def test_node_modules_wird_nicht_gescannt(self, tmp_path: Path):
        (tmp_path / "node_modules" / "x").mkdir(parents=True)
        (tmp_path / "node_modules" / "x" / "i.js").write_text("secret = 'abcdef123'\n")
        result = regex_batch(
            [{"pattern_id": "S", "scan_query": r"secret\s*=", "scan_file_glob": "**/*.js"}],
            str(tmp_path),
        )
        assert result["S"] == []

    def test_kaputtes_muster_reisst_andere_nicht_mit(self, tmp_path: Path):
        (tmp_path / "a.py").write_text("eval(x)\n")
        result = regex_batch(
            [
                {"pattern_id": "BAD", "scan_query": "([", "scan_file_glob": "**/*.py"},
                {"pattern_id": "GOOD", "scan_query": r"eval\(", "scan_file_glob": "**/*.py"},
            ],
            str(tmp_path),
        )
        assert result["BAD"] == []
        assert len(result["GOOD"]) == 1

    def test_kaputtes_muster_meldet_invalid_pattern(self, tmp_path: Path):
        """R5-45: ein Muster, das ``re`` nicht kompiliert, lief nie.

        Frueher blieb der Status leer und die leere Liste las sich als
        "keine Treffer" — der Scanergebnis-Leser konnte das nicht trennen.
        """
        (tmp_path / "a.py").write_text("eval(x)\n")
        status: dict[str, str] = {}
        result = regex_batch(
            [{"pattern_id": "BAD", "scan_query": "([", "scan_file_glob": "**/*.py"}],
            str(tmp_path), status=status,
        )
        assert result["BAD"] == []
        assert status.get("BAD") == "invalid_pattern"

    def test_binaerdatei_wird_uebersprungen(self, tmp_path: Path):
        (tmp_path / "blob.py").write_bytes(b"\x00\x01eval(x)\x00")
        result = regex_batch([{"pattern_id": "E", "scan_query": r"eval\(", "scan_file_glob": "**/*.py"}], str(tmp_path))
        assert result["E"] == []

    def test_obergrenze_pro_pattern(self, tmp_path: Path):
        (tmp_path / "a.py").write_text("eval(x)\n" * 50)
        result = regex_batch([{"pattern_id": "E", "scan_query": r"eval\(", "scan_file_glob": "**/*.py"}], str(tmp_path), max_matches=10)
        assert len(result["E"]) == 10

    def test_compile_flags(self):
        assert compile_flags("i") & 2  # re.IGNORECASE
        assert compile_flags(None)
        assert compile_flags("xs") & 16  # re.DOTALL


# ═══════════════════════════════════════════════════════════════════════
# Pattern-Bibliothek: die Security-Patterns müssen laufen, ohne code_intel
# ═══════════════════════════════════════════════════════════════════════

VULN_FIXTURES = {
    "app.py": (
        'API_KEY = "Kq7mZp2wXr9tVb4nLc8sYh3j"\n'
        "import os, hashlib, sqlite3\n"
        "from flask import request\n"
        "def q(n):\n"
        "    c = sqlite3.connect('x').cursor()\n"
        "    c.execute(f\"SELECT * FROM t WHERE n = '{n}'\")\n"
        "    open(os.path.join('/d', request.args['f'])).read()\n"
        "    os.system('convert ' + n)\n"
        "    return hashlib.md5(n.encode()).hexdigest()\n"
    ),
    "App.java": (
        "class A {\n"
        '  String password = "geheim123";\n'
        "  void h(Request request) {\n"
        '    log.info("x" + request.getParameter("u"));\n'
        "    stmt.executeQuery(\"SELECT * FROM t WHERE n = '\" + n + \"'\");\n"
        "    ObjectInputStream in = new ObjectInputStream(request.getInputStream());\n"
        "  }\n"
        "}\n"
    ),
    "crash.c": (
        "#include <string.h>\n"
        "void f(char *e) {\n"
        "  char p[8];\n"
        "  strcpy(p, e);\n"
        "  printf(e);\n"
        "  char *q = malloc(n * 4);\n"
        "  free(q);\n"
        "  q->x = 1;\n"
        "}\n"
    ),
    "users.rb": (
        "class C\n"
        "  def create\n"
        "    User.new(params[:user])\n"
        '    system("x #{params[:f]}")\n'
        "    User.where(\"n = '#{params[:n]}'\")\n"
        "  end\n"
        "end\n"
    ),
}


@pytest.fixture(scope="module")
def scan_engine():
    """Pattern-Bibliothek laden und über die Fixtures laufen lassen."""
    from code_intel.bughunt.bughunt_scanrunner import batch_grep_scans
    from code_intel.bughunt.core.patterns import init_patterns, list_all_patterns

    init_patterns()
    return batch_grep_scans, list_all_patterns()


@pytest.fixture(scope="module")
def fixture_root(tmp_path_factory):
    root = tmp_path_factory.mktemp("vuln")
    for name, content in VULN_FIXTURES.items():
        (root / name).write_text(content)
    return root


class TestSecurityPatternsOhneCodeIntel:
    def test_keine_uebersprungenen_security_patterns_mehr(self):
        from code_intel.bughunt.core.patterns import init_patterns, list_all_patterns

        init_patterns()
        patterns = list_all_patterns()
        # code_security_scan ist raus: seine Ausgabe ist ein Rich-Panel und damit
        # nicht automatisch auswertbar — die Regeln laufen jetzt als scan_type=regex.
        assert not [p for p in patterns if p.get("scan_type") == "code_security_scan"]
        # Und jedes Security-Pattern muss einen ausführbaren Ausdruck mitbringen,
        # sonst landet es wieder als "manueller Scan" im Report.
        ohne_query = [
            p["pattern_id"] for p in patterns
            if p.get("category") == "security" and not p.get("scan_query")
        ]
        assert ohne_query == []

    def test_jedes_security_pattern_findet_sein_fixture(self, scan_engine, fixture_root):
        batch_grep_scans, patterns = scan_engine
        erwartet = [
            "S020", "S021", "S022", "S023", "S024",
            "J001", "J003", "J004", "J005",
            "CPP001", "CPP002", "CPP003", "CPP004", "CPP005",
            "RB001", "RB002", "RB003",
        ]
        result = batch_grep_scans(patterns, str(fixture_root))
        getroffen = {f["pattern_id"] for f in result["auto_findings"]}
        fehlend = [pid for pid in erwartet if pid not in getroffen]
        assert fehlend == [], f"ohne Treffer: {fehlend}"

    def test_treffer_tragen_datei_und_zeile(self, scan_engine, fixture_root):
        batch_grep_scans, patterns = scan_engine
        result = batch_grep_scans(patterns, str(fixture_root))
        for finding in result["auto_findings"]:
            assert finding["file"], finding
            assert finding["line"] >= 1, finding

    def test_regeln_sind_kompilierbar(self):
        from code_intel.bughunt.core.patterns import init_patterns, list_all_patterns

        init_patterns()
        kaputt = []
        for pattern in list_all_patterns():
            if pattern.get("scan_type") != "regex":
                continue
            try:
                __import__("re").compile(pattern["scan_query"], compile_flags(pattern.get("scan_flags")))
            except Exception as exc:  # noqa: BLE001
                kaputt.append((pattern["pattern_id"], str(exc)))
        assert kaputt == []


# ═══════════════════════════════════════════════════════════════════════
# code_intel-Dispatch: Namespace-first, Legacy-Fallback
# ═══════════════════════════════════════════════════════════════════════

class _FakeEntry:
    def __init__(self, result: object):
        self.handler = lambda args=None, **kw: result


class _FakeRegistry:
    def __init__(self, entries: dict[str, object]):
        self.entries = {name: _FakeEntry(result) for name, result in entries.items()}
        self.seen: list[str] = []

    def get_entry(self, name: str):
        self.seen.append(name)
        return self.entries.get(name)

    def dispatch(self, name: str, args=None, **kwargs):
        entry = self.entries.get(name)
        if entry is None:
            raise LookupError(name)
        return entry.handler(args, **kwargs)


def _with_registry(monkeypatch, registry):
    import sys
    import types

    module = types.ModuleType("code_intel.bughunt._compat.registry")
    module.registry = registry  # type: ignore[attr-defined]
    # Die echte Registry bietet diese Funktion; ohne sie kann der Scan-Runner
    # die Host-Verfuegbarkeit nicht pruefen (genau der Runde-1-Befund).
    module.hermes_has_tool = lambda name: registry.get_entry(name) is not None  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "code_intel.bughunt._compat.registry", module)


class TestCodeIntelDispatch:
    def test_mapping_zeigt_auf_namespace(self):
        from code_intel.bughunt.bughunt_scanrunner import _CODE_INTEL_SCAN_MAP

        cfg = _CODE_INTEL_SCAN_MAP["code_security_scan"]
        assert cfg["tool"] == "code_review"
        assert cfg["op"] == "security_scan"
        assert cfg["legacy"] == "code_security_scan"

    def test_namespace_wird_bevorzugt(self, monkeypatch):
        from code_intel.bughunt.bughunt_scanrunner import _run_code_intel_scan

        registry = _FakeRegistry({
            "code_review": json.dumps({"findings": [], "summary": {"total": 0}}),
            "code_security_scan": json.dumps({"findings": [], "summary": {"total": 0}}),
        })
        _with_registry(monkeypatch, registry)
        _run_code_intel_scan("code_security_scan", "/tmp")
        assert registry.seen[0] == "code_review"

    def test_legacy_fallback_wenn_namespace_fehlt(self, monkeypatch):
        from code_intel.bughunt.bughunt_scanrunner import _run_code_intel_scan

        registry = _FakeRegistry({"code_security_scan": json.dumps({"findings": []})})
        _with_registry(monkeypatch, registry)
        result = _run_code_intel_scan("code_security_scan", "/tmp")
        assert result["tool_status"] == "ok"
        assert registry.seen == ["code_review", "code_security_scan"]

    def test_hinweis_nennt_namespace_aufruf(self, monkeypatch):
        from code_intel.bughunt.bughunt_scanrunner import _run_code_intel_scan

        _with_registry(monkeypatch, _FakeRegistry({}))
        result = _run_code_intel_scan("code_security_scan", "/tmp")
        assert "code_review" in result["tool_status"]
        assert "security_scan" in result["tool_status"]

    def test_rich_ausgabe_ohne_funde_gilt_als_sauber(self, monkeypatch):
        from code_intel.bughunt.bughunt_scanrunner import _run_code_intel_scan

        panel = "\x1b[32m╭─ ✅ Security Scan — No Vulnerabilities Found ─╮\x1b[0m"
        _with_registry(monkeypatch, _FakeRegistry({"code_review": panel}))
        result = _run_code_intel_scan("code_security_scan", "/tmp")
        assert result["tool_status"] == "ok"
        assert result["findings"] == []

    def test_dispatch_none_gilt_nicht_als_sauber(self, monkeypatch):
        from code_intel.bughunt.bughunt_scanrunner import _run_code_intel_scan

        _with_registry(monkeypatch, _FakeRegistry({"code_review": None}))
        result = _run_code_intel_scan("code_security_scan", "/tmp")
        assert result["tool_status"] != "ok"
        assert "keine Antwort" in result["tool_status"]

    def test_dispatch_error_gilt_nicht_als_sauber(self, monkeypatch):
        from code_intel.bughunt.bughunt_scanrunner import _run_code_intel_scan

        _with_registry(monkeypatch, _FakeRegistry({"code_review": {"error": "op unbekannt"}}))
        result = _run_code_intel_scan("code_security_scan", "/tmp")
        assert result["tool_status"] != "ok"
        assert "op unbekannt" in result["tool_status"]

    def test_legacy_retry_wenn_namespace_fehler(self, monkeypatch):
        """Antwortet der Namespace mit Fehler, muss der Legacy-Name versucht werden."""
        from code_intel.bughunt.bughunt_scanrunner import _run_code_intel_scan

        registry = _FakeRegistry({
            "code_review": {"error": "op unbekannt"},
            "code_security_scan": json.dumps({"findings": [
                {"file": "a.py", "line": 1, "evidence": "x", "severity": "HIGH"}]}),
        })
        _with_registry(monkeypatch, registry)
        result = _run_code_intel_scan("code_security_scan", "/tmp")
        assert result["tool_status"] == "ok"
        assert len(result["findings"]) == 1

    def test_has_tool_exception_kippt_scan_nicht(self, monkeypatch):
        """hermes_has_tool liegt im try — eine Host-Exception darf nicht durchschlagen."""
        import sys
        import types

        from code_intel.bughunt.bughunt_scanrunner import _run_code_intel_scan

        module = types.ModuleType("code_intel.bughunt._compat.registry")

        def boom(name):
            raise RuntimeError("host weg")

        module.hermes_has_tool = boom  # type: ignore[attr-defined]
        module.registry = object()  # type: ignore[attr-defined]
        monkeypatch.setitem(sys.modules, "code_intel.bughunt._compat.registry", module)

        result = _run_code_intel_scan("code_security_scan", "/tmp")
        assert "nicht verfügbar" in result["tool_status"]

def test_diagnostics_is_an_instruction_not_an_auto_scan():
    """C2: code_lsp op=diagnostics braucht eine Datei, nicht den Projektordner.

    Vorher lief es automatisch mit dem Ordner, antwortete "Is a directory" und
    meldete "sauber" — der P0-Pattern T001 war blind.
    """
    from code_intel.bughunt.bughunt_scanrunner import _CODE_INTEL_SCAN_MAP

    assert "code_diagnostics" not in _CODE_INTEL_SCAN_MAP
    assert "code_search_by_error" not in _CODE_INTEL_SCAN_MAP


def test_todo_finder_extracts_the_real_response_shape():
    """C3: code_search op=todo_finder liefert findings[].text (nicht matches)."""
    from code_intel.bughunt.bughunt_scanrunner import _CODE_INTEL_SCAN_MAP

    extractor = _CODE_INTEL_SCAN_MAP["code_todo_finder"]["finding_extractor"]
    findings = extractor({"findings": [
        {"file": "a.py", "line": 1, "text": "# TODO: pruefen", "marker": "TODO"},
    ]})
    assert findings == [{"file": "a.py", "line": 1,
                         "evidence": "# TODO: pruefen", "severity": "P3"}]

def test_regex_honours_directory_glob(tmp_path):
    """C7: '**/admin/**/*.tsx' muss gegen den relativen Pfad matchen."""
    from code_intel.bughunt._compat.regex_scan import regex_batch

    admin = tmp_path / "app" / "admin"
    admin.mkdir(parents=True)
    (admin / "page.tsx").write_text("const x = 1;\n", encoding="utf-8")
    (tmp_path / "other.tsx").write_text("const y = 2;\n", encoding="utf-8")

    result = regex_batch(
        [{"pattern_id": "DIR", "scan_query": r"const\s", "scan_file_glob": "**/admin/**/*.tsx"}],
        str(tmp_path))

    assert len(result["DIR"]) == 1, result
    assert result["DIR"][0]["file"].endswith("admin/page.tsx")


def test_regex_reports_timeout(tmp_path):
    """C8: Zeitbudget — ein abgebrochener Lauf ist kein 'nichts gefunden'."""
    from code_intel.bughunt._compat.regex_scan import regex_batch

    (tmp_path / "a.py").write_text("x = 1\n", encoding="utf-8")
    status: dict[str, str] = {}
    regex_batch([{"pattern_id": "TO", "scan_query": r"x\s*="}],
                str(tmp_path), timeout=0.0, status=status)
    assert status.get("TO") == "timeout"


def test_regex_reports_missing_path(tmp_path):
    from code_intel.bughunt._compat.regex_scan import regex_batch

    status: dict[str, str] = {}
    regex_batch([{"pattern_id": "MP", "scan_query": r"x"}],
                str(tmp_path / "nicht-da"), status=status)
    assert status.get("MP") == "missing_path"


# ─── C8: Hartbudget (Kanarie, Zeilenkappung, Deadline im Datei-Loop) ─────

def test_slow_pattern_is_skipped_not_silently_empty(tmp_path, monkeypatch):
    """Ein Muster, das die Kanarie reisst, wird als slow_pattern gemeldet —
    sonst waere 'uebersprungen' von 'nichts gefunden' nicht zu unterscheiden."""
    import code_intel.bughunt._compat.regex_scan as rs

    monkeypatch.setattr(rs, "CANARY_BUDGET", 0.0)
    (tmp_path / "a.py").write_text("print(1)\n", encoding="utf-8")
    status: dict[str, str] = {}
    result = rs.regex_batch(
        [{"pattern_id": "SLOW", "scan_query": r"print", "scan_file_glob": "**/*.py"}],
        str(tmp_path), status=status)
    assert result["SLOW"] == []
    assert status["SLOW"] == "slow_pattern"


def test_long_line_is_capped_and_reported(tmp_path):
    """Auf einer 30-KB-Zeile bekam ein Muster mit {0,400} 30.000 Anlaeufe."""
    from code_intel.bughunt._compat.regex_scan import MAX_LINE_CHARS, regex_batch

    assert MAX_LINE_CHARS < 30_000
    (tmp_path / "big.py").write_text("a" * 30_000 + "ZZZ\n", encoding="utf-8")
    status: dict[str, str] = {}
    result = regex_batch(
        [{"pattern_id": "TAIL", "scan_query": "ZZZ", "scan_file_glob": "**/*.py"}],
        str(tmp_path), status=status)
    assert result["TAIL"] == [], "der gekappte Rest darf nicht mehr geprueft werden"
    assert status["TAIL"] == "line_truncated"


def test_short_lines_are_untouched(tmp_path):
    from code_intel.bughunt._compat.regex_scan import regex_batch

    (tmp_path / "ok.py").write_text("a" * 100 + "ZZZ\n", encoding="utf-8")
    status: dict[str, str] = {}
    result = regex_batch(
        [{"pattern_id": "TAIL", "scan_query": "ZZZ", "scan_file_glob": "**/*.py"}],
        str(tmp_path), status=status)
    assert len(result["TAIL"]) == 1
    assert "TAIL" not in status


def test_regex_engine_reports_no_glob_status(tmp_path):
    """Ohne Vorfilter gibt es keinen Beweis fuer einen verschluckten Treffer:
    ein Glob, auf den keine Datei passt, ist eine Tatsache ueber das Repo.
    Ein Status hier flutete jeden monolingualen Lauf (12 Patterns im
    Python-Repo meldeten Dauerwarnungen)."""
    from code_intel.bughunt._compat.regex_scan import regex_batch

    (tmp_path / "src" / "sub").mkdir(parents=True)
    (tmp_path / "src" / "sub" / "a.py").write_text("x = 1\n", encoding="utf-8")
    status: dict[str, str] = {}
    out = regex_batch(
        [{"pattern_id": "R", "scan_query": r"x = ", "scan_file_glob": "src/*.py"}],
        str(tmp_path), status=status,
    )
    assert out["R"] == []
    assert status == {}
