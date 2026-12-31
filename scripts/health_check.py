#!/usr/bin/env python3
"""
code_intel health check — tests tools, LSP bridge, and registry.

Produces a concise health report. Silently exits 0 when healthy.
Only outputs to stdout when issues are found.

Exit 0: all healthy
Exit 1: critical failures
"""

import json
import os
import re
import signal
import subprocess
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

# ── Config ──────────────────────────────────────────────
# R56-02: Pfad per Env ueberschreibbar — der Test kann damit die Repo-Kopie
# pruefen statt der Live-Installation (die bis zum Deploy noch alt ist).
PLUGIN_DIR = Path(
    os.environ.get("CODE_INTEL_PLUGIN_DIR") or os.path.expanduser("~/.hermes/plugins/code_intel")
)
CODE_INTEL_PY = PLUGIN_DIR / "code_tools.py"
LSP_BRIDGE_PY = PLUGIN_DIR / "lsp_bridge.py"
HERMES_AGENT = Path(os.path.expanduser("~/.hermes/hermes-agent"))

# Auto-discover TypeScript file for LSP testing
TS_TARGET = None
_ts_env = os.environ.get("CODE_INTEL_TEST_PROJECT")
_ts_candidates = []
if _ts_env and Path(_ts_env).is_dir():
    _ts_candidates.append(Path(_ts_env))
_ts_candidates.append(Path.cwd())
for root in _ts_candidates:
    for pattern in ["src/**/*.ts", "app/**/*.ts", "*.ts"]:
        hits = sorted(root.rglob(pattern), key=lambda p: p.stat().st_size)
        for h in hits:
            if h.stat().st_size < 500_000 and "test" not in h.name.lower() and "spec" not in h.name.lower() and "node_modules" not in str(h):
                TS_TARGET = h
                break
        if TS_TARGET:
            break
    if TS_TARGET:
        break

# Plugin-relative path for subprocess LSP tests (used inside f-strings)
_PLUGIN_DIR_STR = str(PLUGIN_DIR)

LOG_FILE = Path(os.path.expanduser("~/.hermes/logs/errors.log"))
CUTOFF = datetime.now() - timedelta(hours=6)
LSP_TIMEOUT = 15


def _resolve_venv_python() -> Path:
    """Interpreter, in dem die AST-Pakete tatsaechlich liegen.

    Fest auf ``hermes-agent/venv`` zu zeigen war falsch: Der Agent laeuft in
    ``~/.hermes/installs/<id>/environments/<id>/venv``. Ein Check gegen die
    falsche venv war gruen, waehrend im Agenten alle AST-Pakete fehlten, und
    umgekehrt (Bughunt Runde 11, R11-02). Geprueft werden deshalb alle
    plausible Kandidaten; der erste mit ``tree_sitter`` gewinnt.
    """
    candidates: list[Path] = []
    for raw in (sys.executable, None, str(HERMES_AGENT / "venv" / "bin" / "python3")):
        if raw is None:
            try:
                sys.path.insert(0, str(PLUGIN_DIR.parent))
                from code_intel._dep_hint import active_venv

                venv = active_venv()
                raw = str(Path(venv) / "bin" / "python3") if venv else None
            except Exception:
                raw = None
        if not raw:
            continue
        candidate = Path(raw)
        if candidate in candidates or not candidate.exists():
            continue
        candidates.append(candidate)

    for candidate in candidates:
        try:
            probe = subprocess.run(
                [str(candidate), "-c", "import tree_sitter"],
                capture_output=True, text=True, timeout=10,
            )
        except (OSError, subprocess.SubprocessError):
            continue
        if probe.returncode == 0:
            return candidate
        issue(
            "warning",
            "venv",
            f"{candidate} hat keine AST-Pakete (tree_sitter fehlt)",
        )

    fallback = candidates[0] if candidates else Path(sys.executable)
    issue(
        "critical",
        "venv",
        "Kein Interpreter mit tree_sitter gefunden - AST-Tools liefern im "
        f"Agenten nichts. Reparatur: hermes pm repair (geprueft: {len(candidates)} Kandidaten)",
    )
    return fallback


# ── Results ──────────────────────────────────────────────
_issues = []
_ok = []

def issue(severity: str, component: str, detail: str):
    _issues.append({"severity": severity, "component": component, "detail": detail})

def ok(component: str, detail: str = ""):
    _ok.append({"component": component, "detail": detail})


# Erst nach ``issue()`` aufloesen: die Ermittlung meldet fehlende Pakete.
VENV_PYTHON = _resolve_venv_python()


def timed(label: str, fn):
    t0 = time.perf_counter()
    result = fn()
    elapsed = (time.perf_counter() - t0) * 1000
    return result, elapsed


# ── Checks ──────────────────────────────────────────────

def check_file_integrity():
    for path, label in [(CODE_INTEL_PY, "code_tools.py"), (LSP_BRIDGE_PY, "lsp_bridge.py")]:
        if not path.exists():
            issue("critical", "files", f"{label} missing at {path}")
        else:
            size = path.stat().st_size
            if size < 1000:
                issue("critical", "files", f"{label} suspiciously small ({size} bytes)")
            else:
                ok("files", f"{label} OK ({size:,} bytes)")


def check_fast_tools():
    """Run tree-sitter tools (no LSP). Always completes in <1s."""
    os.chdir(str(PLUGIN_DIR))
    sys.path.insert(0, str(PLUGIN_DIR.parent))

    from code_intel.code_tools import code_refactor_tool, code_search_tool, code_symbols_tool

    # Seit 0.6.42 ist der Default-Ausgabemodus "panel" (Rich-Box). Dieses Skript
    # hat die Antwort per json.loads gelesen und ist daran gescheitert, bevor
    # der erste Check lief (Bughunt Runde 9, R9-05).
    from code_intel._fmt import set_output_mode

    set_output_mode("json")

    # code_symbols on Python
    # Fixture mit echten Funktionen: code_tools.py ist ein Re-Export-Hub, alle
    # 19 Symbole dort sind kind=variable. Der Filter kind="function" muss dort
    # 0 liefern und wurde als "critical FAILED" gewertet (Runde 11, R11-04).
    SYMBOLS_FIXTURE = PLUGIN_DIR / "namespaces.py"
    r, ms = timed("code_symbols(py)",
        lambda: json.loads(code_symbols_tool(str(SYMBOLS_FIXTURE), kind="function")))
    if isinstance(r, dict) and "error" not in r and r.get("symbol_count", 0) > 0:
        ok("code_symbols", f"{r['symbol_count']} symbols in {ms:.0f}ms (Python)")
    else:
        issue("critical", "code_symbols", f"FAILED: {r.get('error', str(r)[:120])} ({ms:.0f}ms)")

    # code_symbols on TypeScript
    if TS_TARGET and TS_TARGET.exists():
        r, ms = timed("code_symbols(ts)",
            lambda: json.loads(code_symbols_tool(str(TS_TARGET), kind="class")))
        if isinstance(r, dict) and "error" not in r:
            ok("code_symbols", f"{r.get('symbol_count', 0)} classes in {ms:.0f}ms (TypeScript)")
        else:
            issue("warning", "code_symbols", f"TS scan issue: {r.get('error', str(r)[:120])} ({ms:.0f}ms)")

    # code_search
    r, ms = timed("code_search(py)",
        lambda: json.loads(code_search_tool(str(CODE_INTEL_PY), preset="function_calls", pattern="json")))
    if isinstance(r, dict) and "error" not in r:
        ok("code_search", f"AST search OK in {ms:.0f}ms (Python)")
    else:
        issue("critical", "code_search", f"FAILED: {r.get('error', str(r)[:120])} ({ms:.0f}ms)")

    # code_search on TS
    if TS_TARGET and TS_TARGET.exists():
        r, ms = timed("code_search(ts)",
            lambda: json.loads(code_search_tool(str(TS_TARGET), preset="imports")))
        if isinstance(r, dict) and "error" not in r:
            ok("code_search", f"TS import search OK in {ms:.0f}ms")
        else:
            issue("warning", "code_search", f"TS search issue: {r.get('error', str(r)[:120])} ({ms:.0f}ms)")

    # code_refactor dry-run
    r, ms = timed("code_refactor(dry)",
        lambda: json.loads(code_refactor_tool(str(CODE_INTEL_PY), pattern="json.dumps", rewrite="json.dumps")))
    if isinstance(r, dict) and "error" not in r:
        ok("code_refactor", f"dry-run OK in {ms:.0f}ms")
    else:
        issue("critical", "code_refactor", f"FAILED: {r.get('error', str(r)[:120])} ({ms:.0f}ms)")


def _kill_process_group(proc: subprocess.Popen) -> None:
    """Beendet nur die Prozessgruppe des eigenen Kindes (R40-01).

    Voraussetzung: der Kindprozess wurde mit ``start_new_session=True``
    gestartet und hat damit eine eigene Gruppe. Ein Fehlschlag ist unkritisch —
    dann bleibt es beim Kill des direkten Kindes.
    """
    try:
        os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
    except (ProcessLookupError, PermissionError, OSError):
        try:
            proc.kill()
        except OSError:
            pass
    try:
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        pass


def _run_isolated(cmd: list[str], timeout: int) -> subprocess.CompletedProcess:
    """Fuehrt ein LSP-Probescript isoliert aus und raeumt nur die EIGENE
    Prozessgruppe auf (R40-01).

    Hier stand bis 0.6.104 ein globales ``pkill -f "[p]ylsp"``. Das beendete
    jeden Language-Server im System: im xdist-Testlauf die Server fremder
    Worker (die Suite kippte auf ``rc=-15`` rot), im Betrieb die Bridges
    anderer Sessions. Aufgeraeumt wird jetzt ausschliesslich die Gruppe des
    eigenen Kindes.
    """
    proc = subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        cwd=str(PLUGIN_DIR),
        start_new_session=True,
    )
    try:
        out, err = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        _kill_process_group(proc)
        raise
    return subprocess.CompletedProcess(cmd, proc.returncode, out, err)


def _lsp_standalone_test(target_file: str, target_line: int, target_col: int = 16) -> dict:
    """Run LSP goto-definition in a clean isolated subprocess.

    Uses venv python with a self-contained script to avoid import
    side effects from this process (stale module cache, open FDs, etc.).
    """
    # R40-01: hier stand ein globales ``pkill -f "[p]ylsp"``. Es beendete jeden
    # Language-Server im System — im xdist-Testlauf die Server fremder Worker
    # (Suite rot mit rc=-15), im Betrieb die Bridges anderer Sessions. Der
    # isolierte Subprozess startet seine eigene Bridge; aufgeraeumt wird nur
    # noch die eigene Prozessgruppe (_run_isolated).

    script = '''
import sys, os, json, time

target_file = sys.argv[1]
target_line = int(sys.argv[2])
target_col = int(sys.argv[3])
PD = sys.argv[4]
os.chdir(PD)
sys.path.insert(0, os.path.dirname(PD))

from code_intel.lsp_bridge import LSPBridge, _find_workspace_root, _resolve_command

t0 = time.time()
root = _find_workspace_root(target_file)
# Prefer pyright-langserver, fallback to pylsp
_lsp_cmd = _resolve_command('pyright-langserver')
_lsp_args = ['--stdio'] if _lsp_cmd else []
_lsp_cmd = _lsp_cmd or 'pylsp'
bridge = LSPBridge(command=_lsp_cmd, args=_lsp_args, root_uri=root, language_id='python')

result = {}
if bridge.ensure_initialized():
    locs = bridge.goto_definition(target_file, target_line - 1, target_col)  # 0-based
    elapsed = (time.time() - t0) * 1000
    result = {
        "ok": True,
        "definition_count": len(locs or []),
        "elapsed_ms": int(elapsed),
    }
else:
    result = {"ok": False, "error": "LSP init failed"}

bridge.shutdown()
print(json.dumps(result))
'''

    try:
        proc = _run_isolated(
            [str(VENV_PYTHON), "-c", script, str(target_file), str(target_line), str(target_col), str(_PLUGIN_DIR_STR)],
            LSP_TIMEOUT,
        )
        if proc.returncode == 0 and proc.stdout.strip():
            return json.loads(proc.stdout.strip())
        return {"ok": False, "error": f"No output (rc={proc.returncode})", "stderr": proc.stderr[:200]}
    except subprocess.TimeoutExpired:
        # R40-01: der Gruppen-Kill passiert in _run_isolated.
        return {"ok": False, "error": "TimeoutExpired", "elapsed_ms": LSP_TIMEOUT * 1000}
    except Exception as e:
        return {"ok": False, "error": str(e)[:200]}


def _lsp_fixture_position() -> tuple[str, int, int]:
    """Aufrufstelle einer im selben Modul definierten Funktion.

    Rueckgabe: (Datei, Zeile 1-basiert, Spalte 0-basiert) — LSP erwartet die
    Spalte 0-basiert.

    R17-16: Die Position war hart auf ``code_tools.py`` Zeile 889 verdrahtet.
    Die Datei hat 548 Zeilen und ist ein Re-Export-Hub ohne eigene Aufrufe —
    goto-definition und references konnten dort nie etwas finden, und der
    Befund wurde als "expected in subprocess isolation" auf info abgebildet.
    Beide LSP-Checks waren damit dauerhaft gruen.
    """
    import ast

    candidates = (PLUGIN_DIR / "namespaces.py", PLUGIN_DIR / "tools" / "base.py",
                  PLUGIN_DIR / "tools" / "git.py")
    for target in candidates:
        try:
            tree = ast.parse(target.read_text(encoding="utf-8"))
        except (OSError, SyntaxError, UnicodeError):
            continue
        defined = {
            node.name for node in ast.walk(tree)
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        }
        calls = [
            node for node in ast.walk(tree)
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
            and node.func.id in defined
        ]
        if calls:
            node = min(calls, key=lambda n: n.lineno)
            # R17-16b: LSP-Spalten sind 0-basiert (bridge.goto_definition und
            # find_references reichen den Wert unveraendert weiter). Vorher
            # stand hier col_offset + 1 — der Zeiger sass ein Zeichen rechts.
            return str(target), node.lineno, node.func.col_offset
    return str(CODE_INTEL_PY), 1, 0


def check_lsp():
    """Test LSP bridge via isolated standalone subprocess."""
    fixture_file, fixture_line, fixture_col = _lsp_fixture_position()
    r = _lsp_standalone_test(fixture_file, fixture_line, fixture_col)
    elapsed = r.get("elapsed_ms", 0)
    if r.get("ok") and r.get("definition_count", 0) > 0:
        ok("code_definition", f"LSP goto-def OK ({r['definition_count']} defs) in {elapsed}ms")
    elif r.get("ok"):
        issue(
            "warning",
            "code_definition",
            f"LSP fand 0 Definitionen fuer {fixture_file}:{fixture_line} — "
            f"Bridge antwortet, Position oder Sprache nicht aufloesbar ({elapsed}ms)",
        )
    elif "TimeoutExpired" in r.get("error", ""):
        issue("critical", "code_definition", f"LSP-Init Timeout nach {LSP_TIMEOUT}s")
    else:
        issue("critical", "code_definition", f"LSP failure: {r.get('error', '?')} ({elapsed}ms)")

    # code_references
    refs_script = f'''
import sys, os, json, time
PD = '{_PLUGIN_DIR_STR}'
os.chdir(PD)
sys.path.insert(0, os.path.dirname(PD))

from code_intel.lsp_bridge import LSPBridge, _find_workspace_root, _resolve_command

target = '{fixture_file}'
line = {fixture_line}
col = {fixture_col}

t0 = time.time()
root = _find_workspace_root(target)
_prefer_cmd = _resolve_command('pyright-langserver')
_prefer_args = ['--stdio'] if _prefer_cmd else []
_prefer_cmd = _prefer_cmd or 'pylsp'
bridge = LSPBridge(command=_prefer_cmd, args=_prefer_args, root_uri=root, language_id='python')

result = {{}}
if bridge.ensure_initialized():
    locs = bridge.find_references(target, line - 1, col, True)
    elapsed = (time.time() - t0) * 1000
    result = {{
        "ok": True,
        "reference_count": len(locs or []),
        "elapsed_ms": int(elapsed),
    }}
else:
    result = {{"ok": False, "error": "LSP init failed"}}

bridge.shutdown()
print(json.dumps(result))
'''

    try:
        proc = _run_isolated([str(VENV_PYTHON), "-c", refs_script], LSP_TIMEOUT + 10)
        if proc.returncode == 0 and proc.stdout.strip():
            r = json.loads(proc.stdout.strip())
            elapsed = r.get("elapsed_ms", 0)
            ref_count = r.get("reference_count", 0)
            if r.get("ok") and ref_count > 0:
                ok("code_references", f"LSP refs OK ({ref_count} refs) in {elapsed}ms")
            elif r.get("ok"):
                issue(
                    "warning",
                    "code_references",
                    f"LSP fand 0 Referenzen fuer {fixture_file}:{fixture_line} ({elapsed}ms)",
                )
            else:
                issue("critical", "code_references", f"LSP refs failure: {r.get('error', '?')}")
        else:
            issue("warning", "code_references", f"Subprocess failed (rc={proc.returncode})")
    except subprocess.TimeoutExpired:
        # R40-01: der Gruppen-Kill passiert in _run_isolated.
        issue("warning", "code_references", f"Timed out after {LSP_TIMEOUT + 10}s")
    except Exception as e:
        issue("warning", "code_references", str(e)[:150])


def check_registry():
    """Verify code_intel tools are in the tool registry.

    Gemessen wird die LIVE-Registry (``get_all_tool_names``), nicht
    ``get_tool_definitions``: seit die Plugin-Tools als Tier-1-deferred hinter
    ``tool_search`` liegen, liefert letzteres fuer das Plugin-Toolset nur noch
    ``tool_search``/``tool_describe``/``tool_call``. Der Check meldete damit
    "0/7 aktiv" plus ``critical: MISSING TOOLS`` bei voellig gesundem Plugin.
    """
    os.chdir(str(HERMES_AGENT))
    sys.path.insert(0, str(HERMES_AGENT))

    try:
        from model_tools import get_all_tool_names

        names = set(get_all_tool_names())
    except Exception as e:
        issue("warning", "registry", f"Cannot query registry: {e}")
        return

    # Seit der Namespace-Fusion registriert das Plugin sieben Dispatcher statt
    # der fuenf Einzeltools. Die alten Namen zu erwarten meldete dauerhaft
    # "MISSING TOOLS" bei voellig gesundem Plugin (Bughunt Runde 11, R11-02).
    # R56-02: Seit 0.6.176 ist der Default die Einzeltool-Flaeche (79 Tools,
    # 4 eager); die Dispatcher gibt es nur mit CODE_INTEL_NAMESPACES=1. Die
    # feste Dispatcher-Erwartung meldete in der Default-Flaeche DEGRADED.
    dispatchers = {
        "code_search", "code_lsp", "code_graph", "code_edit",
        "code_review", "code_git", "code_meta",
    }
    ns_raw = os.environ.get("CODE_INTEL_NAMESPACES", "").strip().lower()
    if ns_raw in {"1", "true", "yes", "on", "dispatcher", "namespaces"}:
        expected = dispatchers
        surface = "Dispatcher"
    else:
        expected = {"code_search", "code_symbols", "code_overview", "code_diagnostics"}
        surface = "eager Einzeltools"
    present = expected & names
    missing = expected - names

    ok("registry", f"{len(present)}/{len(expected)} {surface} aktiv: {', '.join(sorted(present))}")
    # R17-01: Wenn die Definitions-Abfrage die erwarteten Tools nicht enthaelt,
    # sind sie deferred (hinter tool_search) — das ist kein Fehler, aber sichtbar
    # soll es sein, damit "0/N in get_tool_definitions" niemanden verunsichert.
    try:
        import model_tools

        direct = {
            t["function"]["name"]
            for t in model_tools.get_tool_definitions(enabled_toolsets=["agentiker_code_intel"])
        }
        deferred = (expected & names) - direct
        if deferred:
            issue(
                "info",
                "registry",
                f"{len(deferred)} {surface} deferred hinter tool_search: "
                f"{', '.join(sorted(deferred))}",
            )
    except Exception as exc:
        issue("info", "registry", f"Definitions-Abfrage nicht moeglich: {exc}")
    if missing:
        issue("critical", "registry", f"MISSING TOOLS: {', '.join(sorted(missing))}")
    if len(present) < len(expected):
        issue(
            "warning",
            "registry",
            f"Erwartet {len(expected)} {surface}, gefunden {len(present)}",
        )


ERROR_PATTERNS = [
    (re.compile(r"LSPBridge.*has no attribute (\w+)", re.I), "attribute_error", "LSPBridge missing method"),
    (re.compile(r"code_\w+ dispatch error: (.+)", re.I), "tool_dispatch", "Tool dispatch crash"),
    (re.compile(r"Failed to persist symbol cache: (.+)", re.I), "cache_persist", "Symbol cache persist failure"),
    (re.compile(r"\[ERROR\].*lsp_bridge: (.+)", re.I), "lsp_error", "LSP bridge error"),
    (re.compile(r"\[WARNING\].*code_intel: (.+)", re.I), "code_intel_warn", "code_intel warning"),
    (re.compile(r"textDocument/diagnostic not supported", re.I), "pull_diag_unsupported", "Pull diagnostics unsupported"),
    (re.compile(r"No LSP bridge available for language=(\w+)", re.I), "no_lsp_lang", "No LSP for language"),
    (re.compile(r"tree.sitter.*Impossible pattern", re.I), "ts_query", "Impossible tree-sitter query"),
    (re.compile(r"SgNode.*Error|ast.grep.*error", re.I), "ast_grep", "ast-grep error"),
    (re.compile(r"TypeError.*tree_sitter", re.I), "ts_type_error", "tree-sitter type mismatch"),
    (re.compile(r"code_\w+.*timeout|timed out", re.I), "timeout", "Tool timeout"),
]


def scan_logs():
    if not LOG_FILE.exists():
        return
    try:
        mtime = datetime.fromtimestamp(LOG_FILE.stat().st_mtime)
        if mtime < CUTOFF:
            return
    except OSError:
        return
    try:
        lines = LOG_FILE.read_text(errors="replace").splitlines()
    except OSError:
        return

    findings = []
    for line in lines[-3000:]:
        for pattern, tag, desc in ERROR_PATTERNS:
            m = pattern.search(line)
            if m:
                detail = m.group(1) if m.lastindex else ""
                findings.append({"tag": tag, "desc": desc, "detail": detail[:100]})

    seen = set()
    unique = []
    for f in findings:
        key = (f["tag"], f["detail"][:80])
        if key not in seen:
            seen.add(key)
            unique.append(f)

    if unique:
        non_expected = [f for f in unique if f["tag"] != "pull_diag_unsupported"]
        if non_expected:
            issue("warning", "log_scan", f"{len(non_expected)} recent errors")
            for f in non_expected:
                detail = f" ({f['detail']})" if f["detail"] else ""
                issue("warning", f"log:{f['tag']}", f"{f['desc']}{detail}")


# ── Main ────────────────────────────────────────────────
ICONS = {"critical": "🔴", "warning": "🟡", "info": "ℹ️ "}


def render_report(quiet: bool = False) -> str:
    """Baut den Report als Text.

    Bis 0.6.54 wurden die Zeilen berechnet und weggeworfen (`icon = …`), der
    Report erschien nie — der Check endete stumm mit Exit 0 (R9-05).
    """
    n_critical = sum(1 for i in _issues if i["severity"] == "critical")
    n_warning = sum(1 for i in _issues if i["severity"] == "warning")
    if quiet and n_critical == 0:
        return ""

    header = f"🔬 code_intel health check — {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}"
    if n_critical:
        header += f"\n🔴 DEGRADED — {n_critical} critical, {n_warning} warnings"
    elif n_warning:
        header += f"\n🟡 ATTENTION — {n_warning} warnings"
    else:
        header += f"\n✅ gesund — {len(_ok)} checks"

    lines = [header]
    for item in _issues:
        icon = ICONS.get(item["severity"], "  ")
        lines.append(f"{icon} {item['component']}: {item['detail']}")
    if not quiet:
        for item in _ok:
            detail = f" — {item['detail']}" if item["detail"] else ""
            lines.append(f"✅ {item['component']}{detail}")
    return "\n".join(lines)


def main(quiet: bool = False) -> int:
    t0 = time.perf_counter()

    check_file_integrity()
    check_fast_tools()
    check_lsp()
    check_registry()
    scan_logs()

    elapsed_ms = (time.perf_counter() - t0) * 1000
    report = render_report(quiet=quiet)
    if report:
        print(report)
        print(f"⏱  {elapsed_ms:.0f} ms")

    n_critical = sum(1 for i in _issues if i["severity"] == "critical")
    return 1 if n_critical > 0 else 0


if __name__ == "__main__":
    sys.exit(main(quiet="--quiet" in sys.argv))
