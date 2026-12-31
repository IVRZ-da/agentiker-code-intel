"""Tests fuer die Hybridsuche (code_search op=find / tools/search_index.py)."""

from __future__ import annotations

import json
import sqlite3

import pytest

from code_intel.tools import search_index as si
from code_intel.tools.search_index import code_find_tool


@pytest.fixture(scope="module", autouse=True)
def _dispatcher_surface():
    """t2 (0.6.176): Default ist die Einzel-Tool-Flaeche; diese Tests pruefen die
    Dispatcher-Flaeche -> Namespace-Modus an, Katalog-Cache davor/danach leer."""
    import os as _os

    import code_intel.namespaces as _ns

    _prev = _os.environ.get("CODE_INTEL_NAMESPACES")
    _os.environ["CODE_INTEL_NAMESPACES"] = "1"
    _ns.reset_catalog()
    yield
    _ns.reset_catalog()
    if _prev is None:
        _os.environ.pop("CODE_INTEL_NAMESPACES", None)
    else:
        _os.environ["CODE_INTEL_NAMESPACES"] = _prev


AUTH_PY = (
    "def login(user):\n"
    '    """Check token and login."""\n'
    "    return user\n"
    "\n"
    "\n"
    "def rate_limit(request):\n"
    "    # token bucket for rate limit\n"
    "    return request\n"
)

README_MD = (
    "# Demo Project\n"
    "\n"
    "## Rate Limiting\n"
    "\n"
    "Rate limiting is implemented with a sliding window and retry budget.\n"
    "See docs for the quorum protocol.\n"
)


@pytest.fixture
def repo(tmp_path, monkeypatch):
    monkeypatch.setenv("CODE_INTEL_SEARCH_DIR", str(tmp_path / "idx"))
    root = tmp_path / "repo"
    root.mkdir()
    (root / "auth.py").write_text(AUTH_PY)
    (root / "app.py").write_text(
        "from auth import login\n\n\ndef main():\n    return login('u')\n"
    )
    (root / "README.md").write_text(README_MD)
    return root


def _load(out: str) -> dict:
    data = json.loads(out)
    assert data.get("status") in ("ok", "partial", "error"), data
    return data


def test_find_by_keyword(repo):
    data = _load(code_find_tool("rate limit token", path=str(repo)))
    assert data["status"] == "ok"
    hits = data["hits"]
    assert hits, data
    assert hits[0]["path"] == "auth.py"
    assert hits[0]["start_line"] >= 1 and hits[0]["end_line"] >= hits[0]["start_line"]
    assert "token bucket" in hits[0]["snippet"] or "rate_limit" in hits[0]["name"]
    assert data["index"]["files"] == 3
    assert data["index"]["chunks"] >= 4


def test_find_by_symbol_name(repo):
    data = _load(code_find_tool("login", path=str(repo)))
    names = {(h["path"], h["name"]) for h in data["hits"]}
    assert ("auth.py", "login") in names or any(
        h["path"] == "auth.py" and "login" in h["name"] for h in data["hits"]
    )


def test_index_is_incremental(repo):
    first = _load(code_find_tool("login", path=str(repo)))
    assert first["index"]["updated"] == 3
    second = _load(code_find_tool("login", path=str(repo)))
    assert second["index"]["updated"] == 0

    (repo / "auth.py").write_text(AUTH_PY + "\n\ndef refresh_session(cookie):\n    return cookie\n")
    third = _load(code_find_tool("refresh session cookie", path=str(repo)))
    assert third["index"]["updated"] == 1
    assert any("refresh_session" == h["name"] for h in third["hits"]), third["hits"]


def test_removed_file_loses_hits(repo):
    _load(code_find_tool("main", path=str(repo)))
    (repo / "app.py").unlink()
    data = _load(code_find_tool("main", path=str(repo)))
    assert all(h["path"] != "app.py" for h in data["hits"])
    assert data["index"]["removed"] == 1


def test_query_sanitization(repo):
    data = _load(code_find_tool('login "AND" (token) OR -x', path=str(repo)))
    assert data["status"] == "ok"
    assert isinstance(data["hits"], list)


def test_empty_query_is_error(repo):
    data = _load(code_find_tool("a an the of", path=str(repo)))
    assert data["status"] == "error"
    assert "query" in data["error"]


def test_missing_path_is_error(tmp_path, monkeypatch):
    monkeypatch.setenv("CODE_INTEL_SEARCH_DIR", str(tmp_path / "idx"))
    data = _load(code_find_tool("login", path=str(tmp_path / "nope")))
    assert data["status"] == "error"
    assert "Path not found" in data["error"]


def test_kind_and_language_filters(repo):
    doc = _load(code_find_tool("login", path=str(repo), kind="doc"))
    assert doc["hits"] == []
    code = _load(code_find_tool("login", path=str(repo), kind="code"))
    assert code["hits"]
    py = _load(code_find_tool("login", path=str(repo), language="python"))
    assert py["hits"]
    ts = _load(code_find_tool("login", path=str(repo), language="typescript"))
    assert ts["hits"] == []


def test_max_results_and_limit(repo):
    one = _load(code_find_tool("login token rate", path=str(repo), max_results=1))
    assert len(one["hits"]) == 1
    two = _load(code_find_tool("login token rate", path=str(repo), max_results=1, limit=2))
    assert len(two["hits"]) <= 2
    unlimited = _load(code_find_tool("login token rate", path=str(repo), max_results=0))
    assert len(unlimited["hits"]) >= 1


def test_index_db_registered_under_env_dir(repo, tmp_path):
    _load(code_find_tool("login", path=str(repo)))
    files = list((tmp_path / "idx").glob("search_*.db"))
    assert len(files) == 1


def test_file_outside_root_is_not_indexed(repo, tmp_path):
    outside = tmp_path / "outside.py"
    outside.write_text("def secretword_slayer():\n    return 1\n")
    data = _load(code_find_tool("secretword slayer", path=str(repo)))
    assert all("outside" not in h["path"] for h in data["hits"])


def test_truncated_scan_reports_partial(repo, monkeypatch):
    orig = si._scan_project
    monkeypatch.setattr(si, "_scan_project", lambda root: (orig(root)[0], True))
    data = _load(code_find_tool("login", path=str(repo)))
    assert data["status"] == "partial"
    assert "incomplete" in data.get("hint", "")


def test_index_error_is_reported(tmp_path, monkeypatch):
    monkeypatch.setenv("CODE_INTEL_SEARCH_DIR", str(tmp_path / "idx"))
    root = tmp_path / "repo"
    root.mkdir()
    (root / "a.py").write_text("def alpha():\n    return 1\n")

    def boom(_path):
        raise sqlite3.OperationalError("no such module: fts5")

    monkeypatch.setattr(si, "_connect", boom)
    out = code_find_tool("alpha", path=str(root))
    data = _load(out)
    assert data["status"] == "error"
    assert "search index failed" in data["error"] or "fts5" in data["error"]


def test_chunk_lines_splits_long_spans_and_marks_blocks():
    lines = [f"line {i}" for i in range(1, 141)]
    symbols = [{"line": 1, "end_line": 130, "kind": "function", "name": "big"}]
    chunks = si._chunk_lines("big.py", "python", lines, symbols)
    longs = [c for c in chunks if c["name"] == "big"]
    assert len(longs) >= 2
    assert all(c["end_line"] - c["start_line"] + 1 <= si._MAX_CHUNK_LINES for c in chunks)
    assert any(c["kind"] == "block" for c in chunks)
    assert chunks[0]["start_line"] == 1 and chunks[-1]["end_line"] == 140


def test_graph_scores_rrf_signals():
    edges = {"a.py": {"b.py"}, "b.py": {"a.py"}}
    scores = si._graph_scores(edges, {"a.py"}, ["a.py", "b.py", "other/c.py", "d.py"])
    assert scores["a.py"] == 1.0
    assert scores["b.py"] == 0.5
    assert scores["other/c.py"] == 0.0
    assert scores["d.py"] == 0.3  # gleiche Datei-Ebene wie der Anker


def test_doc_chunks_are_indexed(repo):
    data = _load(code_find_tool("sliding window retry budget", path=str(repo)))
    assert data["status"] == "ok"
    doc_hits = [h for h in data["hits"] if h["path"] == "README.md"]
    assert doc_hits, data["hits"]
    top = doc_hits[0]
    assert top["kind"] == "doc"
    assert top["name"] == "Rate Limiting"
    assert top["start_line"] == 3
    assert "sliding window" in top["snippet"]


def test_doc_kind_and_language_filters(repo):
    doc = _load(code_find_tool("sliding window", path=str(repo), kind="doc"))
    assert [h["path"] for h in doc["hits"]] == ["README.md"]
    code = _load(code_find_tool("sliding window", path=str(repo), kind="code"))
    assert all(h["path"] != "README.md" for h in code["hits"])
    md = _load(code_find_tool("sliding window", path=str(repo), language="markdown"))
    assert [h["path"] for h in md["hits"]] == ["README.md"]
    py = _load(code_find_tool("sliding window", path=str(repo), language="python"))
    assert all(h["path"] != "README.md" for h in py["hits"])


def test_doc_incremental_update(repo):
    _load(code_find_tool("quorum protocol", path=str(repo)))
    with open(repo / "README.md", "a", encoding="utf-8") as fh:
        fh.write("\n\n## Quorum\n\nQuorum voting uses xyzzylets.\n")
    data = _load(code_find_tool("xyzzylets", path=str(repo)))
    assert data["index"]["updated"] == 1
    assert any(h["path"] == "README.md" and h["name"] == "Quorum" for h in data["hits"])


def test_chunk_doc_splits_at_headings_and_respects_max_lines():
    lines = [
        "# Title", "text", "## Part A", "aaa", "## Part B", "bbb",
    ]
    chunks = si._chunk_doc("README.md", lines, "markdown")
    assert [c["name"] for c in chunks] == ["Title", "Part A", "Part B"]
    assert [c["start_line"] for c in chunks] == [1, 3, 5]
    assert all(c["kind"] == "doc" for c in chunks)

    long_lines = [f"paragraph line {i}" for i in range(1, 101)]
    long_chunks = si._chunk_doc("notes.txt", long_lines, "text")
    assert len(long_chunks) >= 3
    assert all(c["end_line"] - c["start_line"] + 1 <= si._DOC_MAX_LINES for c in long_chunks)

    rst = ["Heading", "=======", "body text"]
    rst_chunks = si._chunk_doc("doc.rst", rst, "rst")
    assert rst_chunks and rst_chunks[0]["name"] == "Heading"


def test_op_meta_and_namespace_registration(catalog):
    """op=find ist im code_search-Enum und die op_meta-Zeile passt zum Schema."""
    from code_intel import namespaces as ns
    from code_intel.tools import op_meta

    specs = {s["name"]: s for s in ns.build_tool_specs(catalog)}
    enum = specs["code_search"]["schema"]["parameters"]["properties"]["op"]["enum"]
    assert "find" in enum
    assert op_meta.validate_against(catalog) == []


def test_namespace_handler_dispatches_find(repo, catalog):
    from code_intel import namespaces as ns

    spec = {s["name"]: s for s in ns.build_tool_specs(catalog)}["code_search"]
    out = spec["handler"]({"op": "find", "query": "rate limit token", "path": str(repo)})
    data = json.loads(out)
    assert data["status"] == "ok", data
    assert data["hits"] and data["hits"][0]["path"] == "auth.py"


@pytest.fixture
def catalog():
    ns = pytest.importorskip("code_intel.namespaces")
    from code_intel.lsp_bridge import register_lsp_tools

    ns.reset_catalog()
    return ns.build_catalog(
        __import__("code_intel")._register_ast_tools, register_lsp_tools
    )
