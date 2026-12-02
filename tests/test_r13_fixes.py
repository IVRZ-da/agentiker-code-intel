"""Regressionstests Bughunt Runde 13 (0.6.67).

R12-08: ``code_git op=git_blame`` behandelte negative Werte als "ganze Datei".
        ``line=-3`` fiel in den else-Zweig, ``limit=-1`` schnitt nur das letzte
        Element ab — beides ohne Hinweis an den Aufrufer.
R12-09: ``persist_symbol_cache()`` schrieb die Cache-Datei auch bei identischem
        Inhalt neu. Der ``on_session_end``-Hook feuert pro Turn, die Datei bekam
        also pro Turn eine neue mtime, obwohl sich nichts geaendert hatte.
"""

from __future__ import annotations

import json
import time

from code_intel.tools import base as base_mod
from code_intel.tools.base import _has_same_payload, persist_symbol_cache
from code_intel.tools.blame import code_git_blame_tool


def _payload(result: str) -> dict:
    return json.loads(result)


class TestBlameNegativeArguments:
    def test_negative_line_is_rejected(self, tmp_path):
        f = tmp_path / "a.py"
        f.write_text("x = 1\n")
        err = str(_payload(code_git_blame_tool(str(f), line=-3, limit=50)).get("error") or "")
        assert "line must be >= 0" in err, err

    def test_negative_limit_is_rejected(self, tmp_path):
        f = tmp_path / "a.py"
        f.write_text("x = 1\n")
        err = str(_payload(code_git_blame_tool(str(f), line=0, limit=-1)).get("error") or "")
        assert "limit must be >= 0" in err, err

    def test_zero_stays_valid(self, tmp_path):
        """line=0 und limit=0 sind gueltig — nur negative Werte sind es nicht."""
        f = tmp_path / "a.py"
        f.write_text("x = 1\n")
        err = str(_payload(code_git_blame_tool(str(f), line=0, limit=0)).get("error") or "")
        assert "must be >=" not in err, err


class TestPersistDoesNotRewriteIdenticalPayload:
    def _fill_cache(self, *keys):
        base_mod._SYMBOL_CACHE.clear()
        for k in keys:
            base_mod._SYMBOL_CACHE[k] = {"symbols": [{"name": "f", "line": 1}]}

    def _one_file(self, directory):
        files = list(directory.glob("symidx_*.json"))
        assert files, "keine Cache-Datei geschrieben"
        return files[0]

    def test_identical_payload_keeps_mtime(self, tmp_path, monkeypatch):
        monkeypatch.setattr(base_mod, "_PERSIST_DIR", str(tmp_path))
        self._fill_cache("/proj/a.py|python")
        persist_symbol_cache()
        cache_file = self._one_file(tmp_path)
        before = cache_file.stat().st_mtime_ns

        time.sleep(0.02)
        saved = persist_symbol_cache()

        assert saved == 1, "die Eintraege muessen weiter als gespeichert gelten"
        assert cache_file.stat().st_mtime_ns == before, (
            "identische Nutzlast wurde neu geschrieben (mtime-Bump pro Turn)"
        )

    def test_changed_payload_is_rewritten(self, tmp_path, monkeypatch):
        monkeypatch.setattr(base_mod, "_PERSIST_DIR", str(tmp_path))
        self._fill_cache("/proj/a.py|python")
        persist_symbol_cache()
        cache_file = self._one_file(tmp_path)
        before = cache_file.stat().st_mtime_ns

        time.sleep(0.02)
        base_mod._SYMBOL_CACHE["/proj/b.py|python"] = {"symbols": []}
        persist_symbol_cache()

        assert cache_file.stat().st_mtime_ns > before

    def test_broken_file_counts_as_changed(self, tmp_path):
        broken = tmp_path / "brocken.json"
        broken.write_text("{kaputt", encoding="utf-8")
        assert _has_same_payload(str(broken), {"version": 1}) is False

    def test_missing_file_counts_as_changed(self, tmp_path):
        assert _has_same_payload(str(tmp_path / "fehlt.json"), {"version": 1}) is False
