"""R18: der Status einer Antwort darf ihrem Payload nicht widersprechen.

Befund R18-01: ``overview`` lieferte fuer eine Datei mit nicht unterstuetzter
Sprache ``fmt_ok({"error": "Unsupported language. …"})`` — ``status: ok`` mit
gesetztem ``error``-Feld. Clients, die auf ``status`` verzweigen, hielten die
Datei fuer analysiert; Clients, die auf ``error`` verzweigen, fuer kaputt.

``_ensure_status`` kann diese Klasse nicht abfangen: ein bereits gesetzter
``status`` bleibt stehen (``test_existing_status_wins``). Deshalb prueft der
Metatest hier jeden Op gegen eine Eingabe, die scheitern muss, und verlangt:
``status == "ok"`` ohne ``error``.
"""

from __future__ import annotations

import json
import sys

import pytest
from pathlib import Path

#: Eingaben, bei denen kein Op erfolgreich sein kann: eine Datei ohne
#: unterstuetzte Sprache und ein Pfad, den es nicht gibt.
BAD_PATHS = ("/etc/hostname", "/tmp/gibt-es-nicht-r18.py")

#: Ops, die auf einem Repo Sekunden bis Minuten brauchen. Sie laufen in
#: eigenen Tests (Zeitbudget, R18-Untersuchung), nicht in diesem Metatest.
SLOW_OPS = {
    ("code_review", "duplicates"),
    ("code_review", "review"),
    ("code_review", "diff"),
    ("code_review", "pr_review"),
    ("code_meta", "export"),
    ("code_graph", "hot_paths"),
    ("code_lsp", "workspace_diagnostics"),
}


@pytest.fixture(scope="module")
def specs():
    """Die sieben Dispatcher mit Handler und Schema, wie der Agent sie sieht."""
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))  # Werkstatt, nicht Live (R23-10)
    import code_intel
    from code_intel import namespaces as ns
    from code_intel.lsp_bridge import register_lsp_tools

    catalog = ns.build_catalog(code_intel._register_ast_tools, register_lsp_tools)
    return {spec["name"]: spec for spec in ns.build_tool_specs(catalog)}


def _payload(out: str) -> dict:
    data = json.loads(out)
    assert isinstance(data, dict), "JSON-Antwort muss ein Objekt sein"
    return data


def _ops(spec) -> list[str]:
    props = ((spec.get("schema") or {}).get("parameters") or {}).get("properties") or {}
    return list((props.get("op") or {}).get("enum") or [])


BASE = {
    "symbol": "x", "query": "x", "line": 1, "ref": "HEAD", "pattern": "x",
    "name": "x", "code": "def x():\n    return 1\n", "new_name": "y",
    "source": "def x():\n    return 1\n",
}


class TestStatusNeverContradictsPayload:
    def test_no_op_reports_ok_with_error_field(self, specs):
        offenders = []
        for tool, spec in sorted(specs.items()):
            for op in _ops(spec):
                if op in {"help", "batch"} or (tool, op) in SLOW_OPS:
                    continue
                for bad in BAD_PATHS:
                    args = dict(BASE, op=op, path=bad)
                    data = _payload(spec["handler"](args))
                    if data.get("status") == "ok" and data.get("error"):
                        offenders.append(
                            (tool, op, bad, str(data["error"])[:70])
                        )
        assert not offenders, (
            "status=ok zusammen mit error-Feld: "
            f"{offenders[:5]} ({len(offenders)} Faelle)"
        )


class TestOverviewUnsupportedLanguage:
    """R18-01 konkret: nicht unterstuetzte Sprache ist ein Fehler, kein Erfolg."""

    def test_unsupported_language_is_error(self, specs, tmp_path):
        target = tmp_path / "daten.bin"
        target.write_bytes(b"\x00\x01\x02")
        data = _payload(
            specs["code_search"]["handler"]({"op": "overview", "path": str(target)})
        )
        assert data["status"] == "error"
        assert "Unsupported language" in data.get("error", "")

    def test_supported_file_stays_ok(self, specs, tmp_path):
        """Kontrolle: der Fix darf die Erfolgsantwort nicht mit umdrehen."""
        target = tmp_path / "modul.py"
        target.write_text("def gamma():\n    return 3\n", encoding="utf-8")
        data = _payload(
            specs["code_search"]["handler"]({"op": "overview", "path": str(target)})
        )
        assert data["status"] == "ok"
        assert "error" not in data


class TestHostMetadataIsNotUserInput:
    """R18-02: der Host mischt Metadaten in die Argumente — sie sind keine
    Nutzereingabe und gehoeren nicht in die Fehlerdiagnose."""

    def test_missing_path_does_not_name_session_ids(self, specs):
        args = {
            "op": "overview",
            "conversation_id": "local-abc",
            "session_id": "local-abc",
            "task_id": "local-abc",
            "user_task": "irgendwas",
        }
        data = _payload(specs["code_search"]["handler"](args))
        assert data["status"] == "error"
        text = f"{data.get('error', '')} {data.get('message', '')}"
        assert "requires path" in text
        for key in ("conversation_id", "session_id", "task_id", "user_task"):
            assert key not in text, f"Host-Metadatum {key} taucht in der Diagnose auf"
