"""Befund 66223f0b: zwei Findings an derselben Stelle verschwanden still.

Der Duplikat-Schluessel war ``file + line + pattern_id`` — ohne Titel. Zwei
verschiedene Befunde an derselben Datei galten damit als derselbe Eintrag; der
zweite wurde nicht gespeichert, der Aufrufer bekam aber die id des ersten mit
``status: open`` zurueck. Ein ``total_findings``, das nicht steigt, war der
einzige Hinweis.
"""

from __future__ import annotations

from code_intel.bughunt.core.model import BugHuntSession, Finding


def _finding(title: str, file: str = "", line: int = 0, pattern_id: str = "") -> Finding:
    return Finding(title=title, severity="P2", file=file, line=line, pattern_id=pattern_id)


class TestSameLocationDifferentTitle:
    def test_both_findings_are_stored(self):
        s = BugHuntSession(project="p")
        a_id, a_new = s.add_finding_unique(
            _finding("code_graph direction-Enum fehlt", file="lsp/call_hierarchy.py", line=0)
        )
        b_id, b_new = s.add_finding_unique(
            _finding("Sammelbefund P2: Fallback-Methoden", file="lsp/call_hierarchy.py", line=0)
        )
        assert a_new is True and b_new is True
        assert a_id != b_id
        assert len(s.findings) == 2
        assert {f["title"] for f in s.findings} == {
            "code_graph direction-Enum fehlt",
            "Sammelbefund P2: Fallback-Methoden",
        }


class TestTrueDuplicate:
    def test_identical_finding_is_reported_not_hidden(self):
        s = BugHuntSession(project="p")
        f = _finding("Enum fehlt", file="a.py", line=7, pattern_id="R9C-01")
        first_id, first_new = s.add_finding_unique(f)
        second_id, second_new = s.add_finding_unique(
            _finding("  enum  FEHLT ", file="a.py", line=7, pattern_id="R9C-01")
        )
        assert first_new is True
        assert second_new is False, "Duplikat wurde als neu gemeldet"
        assert second_id == first_id
        assert len(s.findings) == 1

    def test_closed_finding_allows_a_new_one(self):
        s = BugHuntSession(project="p")
        s.add_finding_unique(_finding("Enum fehlt", file="a.py", line=7))
        for f in s.findings:
            f["status"] = "fixed"
        _id, created = s.add_finding_unique(_finding("Enum fehlt", file="a.py", line=7))
        assert created is True
        assert len(s.findings) == 2


class TestIdCollisionSafetyNet:
    def test_duplicate_id_is_regenerated(self):
        s = BugHuntSession(project="p")
        existing_id, _ = s.add_finding_unique(_finding("erst", file="a.py", line=1))

        clash = _finding("zweit", file="b.py", line=2)
        clash.id = existing_id  # uuid8-Kollision simulieren

        new_id, created = s.add_finding_unique(clash)
        assert created is True
        assert new_id != existing_id
        assert len(s.findings) == 2
        assert {f["title"] for f in s.findings} == {"erst", "zweit"}

    def test_ids_are_unique_by_construction(self):
        s = BugHuntSession(project="p")
        ids = {s.add_finding_unique(_finding(f"f{i}", file="x.py", line=i))[0]
               for i in range(50)}
        assert len(ids) == 50
        assert all(len(i) == 8 and int(i, 16) >= 0 for i in ids)
