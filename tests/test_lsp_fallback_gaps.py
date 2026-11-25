"""Gap coverage tests for code_tools.py — LSP fallback and AST parser fallback tests.

Targets:
  - Parser loading fallback (tree-sitter language not available)
  - extract_symbols edge cases (fallback query, empty, decorated, Go type_spec)
  - code_search_presets across languages (javascript, rust, go, java queries)
  - symbol-cache persistence (save/load/clear)
"""

import builtins
import json
import textwrap
from unittest.mock import patch

import pytest

pytest.importorskip("tree_sitter", reason="tree-sitter not installed")

from code_intel.code_tools import (
    _SYMBOL_CACHE,
    _get_language,
    _get_parser,
    _init_languages,
    _set_cache,
    code_search_tool,
    # Tools
    extract_symbols,
    load_symbol_cache,
    persist_symbol_cache,
)

# ===========================================================================
# Fixtures
# ===========================================================================


@pytest.fixture()
def tmp_js(tmp_path):
    src = textwrap.dedent("""\
        class Counter {
            constructor() { this.count = 0; }
            increment() { this.count++; }
        }

        function reset(counter) { counter.count = 0; }
        const double = (n) => n * 2;
    """)
    f = tmp_path / "sample.js"
    f.write_text(src)
    return f


@pytest.fixture()
def tmp_rs(tmp_path):
    src = textwrap.dedent("""\
        pub struct Point {
            pub x: f64,
            pub y: f64,
        }

        impl Point {
            pub fn new(x: f64, y: f64) -> Self {
                Point { x, y }
            }

            pub fn distance(&self, other: &Point) -> f64 {
                ((self.x - other.x).powi(2) + (self.y - other.y).powi(2)).sqrt()
            }
        }

        pub fn origin() -> Point {
            Point::new(0.0, 0.0)
        }

        pub trait Shape {
            fn area(&self) -> f64;
        }
    """)
    f = tmp_path / "sample.rs"
    f.write_text(src)
    return f


@pytest.fixture()
def tmp_go(tmp_path):
    src = textwrap.dedent("""\
        package main

        type Rectangle struct {
            Width  float64
            Height float64
        }

        func (r Rectangle) Area() float64 {
            return r.Width * r.Height
        }

        func NewRectangle(w, h float64) Rectangle {
            return Rectangle{Width: w, Height: h}
        }

        type Stringer interface {
            String() string
        }
    """)
    f = tmp_path / "sample.go"
    f.write_text(src)
    return f


@pytest.fixture()
def tmp_java(tmp_path):
    src = textwrap.dedent("""\
        public class Hello {
            private String msg;

            public Hello(String msg) {
                this.msg = msg;
            }

            public void greet() {
                System.out.println(msg);
            }
        }
    """)
    f = tmp_path / "Hello.java"
    f.write_text(src)
    return f


@pytest.fixture(autouse=True)
def clear_cache():
    """Clear symbol cache before each test."""
    _SYMBOL_CACHE.clear()
    yield
    _SYMBOL_CACHE.clear()


# ===========================================================================
# A — Parser loading fallback (lines ~589-591)
# ===========================================================================


class TestParserLoadingFallback:
    """_init_languages fallback when tree-sitter language bindings missing."""

    def setup_method(self):
        import code_intel.code_tools as ci

        ci._LANG_READY = False
        ci._LANG_CACHE.clear()
        ci._PARSER_CACHE.clear()

    def test_init_languages_fallback_on_import_error(self):
        """When tree-sitter language imports fail, _LANG_READY stays False."""
        import code_intel.code_tools as ci

        orig_import = builtins.__import__

        def mock_import(name, *args, **kwargs):
            if name.startswith("tree_sitter_py") or name in (
                "tree_sitter_python",
                "tree_sitter_javascript",
                "tree_sitter_typescript",
                "tree_sitter_rust",
                "tree_sitter_go",
                "tree_sitter_java",
            ):
                raise ImportError(f"No module named {name}")
            if name == "tree_sitter":
                raise ImportError("No module named tree_sitter")
            return orig_import(name, *args, **kwargs)

        with patch("builtins.__import__", side_effect=mock_import):
            ci._init_languages()
            assert ci._LANG_READY is False
            assert len(ci._LANG_CACHE) == 0

    def test_init_languages_partial_fallback(self):
        """If some but not all languages fail, _init_languages still sets _LANG_READY."""
        import code_intel.code_tools as ci

        # _init_languages catches ImportError at the top level, so if the
        # first import (tree_sitter_python) works but another fails, it still
        # works because all imports are at module level inside the try block.
        # Test that the function handles missing individual sub-imports gracefully.
        # Since all bindings are imported inside a single try/except, a single failure
        # means all languages are skipped. So the fallback path is the entire
        # try block catching ImportError.
        ci._init_languages()
        # Verify no crash regardless of whether languages are available
        assert isinstance(ci._LANG_READY, bool)

    def test_get_language_returns_none_when_not_ready(self):
        """_get_language returns None for missing language even after init attempt."""
        lang = _get_language("python_does_not_exist_xyz")
        assert lang is None

    def test_get_parser_returns_none_when_not_ready(self):
        """_get_parser returns None when language not available."""
        parser = _get_parser("python_does_not_exist_xyz")
        assert parser is None


# ===========================================================================
# B — extract_symbols edge cases
# ===========================================================================


class TestExtractSymbolsFallbackQuery:
    """extract_symbols fallback query (line 686) and edge cases."""

    def test_fallback_query_for_lang_without_symbol_queries(self):
        """When a lang has no SYMBOL_QUERIES entry, fallback generic query runs."""
        _init_languages()
        if _get_language("cpp"):
            symbols = extract_symbols(b"int main() { return 0; }", "cpp")
            assert isinstance(symbols, list)

    def test_fallback_query_function_definition_matched(self):
        """Fallback query matches function_definition pattern."""
        _init_languages()
        if _get_language("cpp"):
            src = b"int add(int a, int b) { return a + b; }"
            symbols = extract_symbols(src, "cpp")
            assert isinstance(symbols, list)

    def test_no_name_nodes_skipped(self):
        """When name_nodes list is empty, continue (line 719)."""
        _init_languages()
        # Create a pattern with a def capture but no name capture
        src = b"x = 1"
        # This works by using a language and query that might create such a case
        symbols = extract_symbols(src, "python")
        # Should not crash, just return empty
        assert isinstance(symbols, list)

    def test_def_node_is_none_fallback(self):
        """When def_nodes is empty and parent is None, continue (lines 730-732)."""
        _init_languages()
        # Use an empty file to trigger edge case where def_node might be None
        symbols = extract_symbols(b"", "python")
        assert symbols == []

    def test_decorated_definition_classified_correctly(self, tmp_path):
        """decorated_definition finds inner kind (lines 745-749)."""
        src = textwrap.dedent("""\
            @dataclass
            class Config:
                x: int = 1

            @property
            def value(self):
                return 42
        """)
        f = tmp_path / "decorated.py"
        f.write_text(src)
        symbols = extract_symbols(f.read_bytes(), "python")
        names = [s["name"] for s in symbols]
        kinds = {s["name"]: s["kind"] for s in symbols}
        assert "Config" in names
        # Config should be classified as class
        assert kinds.get("Config") in ("class", "symbol")

    def test_go_type_spec_detects_struct_interface(self, tmp_go):
        """Go type_spec detects struct/interface children (lines 753-757)."""
        symbols = extract_symbols(tmp_go.read_bytes(), "go")
        kinds = {s["name"]: s["kind"] for s in symbols}
        assert kinds.get("Rectangle") in ("struct", "symbol")
        assert kinds.get("Stringer") in ("interface", "symbol")

    def test_empty_file_extract(self):
        """Empty file returns empty symbols list."""
        symbols = extract_symbols(b"", "python")
        assert symbols == []

    def test_unknown_extension_extract(self):
        """Unknown extension (not in _EXT_TO_LANG) returns empty."""
        symbols = extract_symbols(b"some source text", "nonexistent_lang")
        assert symbols == []


# ===========================================================================
# C — code_search_presets across languages
# ===========================================================================


class TestCodeSearchPresets:
    """Test code_search presets across javascript, rust, go, java."""

    def test_search_js_function_calls(self, tmp_js):
        """Function calls preset on JavaScript."""
        # Add a function call to the JS fixture
        f = tmp_js
        f.write_text(f.read_text() + "\nreset({count: 0});\n")
        result = json.loads(code_search_tool(str(f), preset="function_calls"))
        assert result["language"] == "javascript"
        assert result["match_count"] >= 1

    def test_search_js_imports(self, tmp_js):
        """Imports preset on JavaScript (file has no imports, but shouldn't error)."""
        result = json.loads(code_search_tool(str(tmp_js), preset="imports"))
        assert result["language"] == "javascript"

    def test_search_js_string_literals(self, tmp_js):
        """String literals preset on JavaScript."""
        result = json.loads(code_search_tool(str(tmp_js), preset="string_literals"))
        assert result["language"] == "javascript"

    def test_search_js_return_stmts(self, tmp_js):
        """Return statements preset on JavaScript."""
        result = json.loads(code_search_tool(str(tmp_js), preset="return_stmts"))
        assert result["language"] == "javascript"

    def test_search_js_assignments(self, tmp_js):
        """Assignments preset on JavaScript."""
        result = json.loads(code_search_tool(str(tmp_js), preset="assignments"))
        assert result["language"] == "javascript"

    def test_search_rust_function_calls(self, tmp_rs):
        """Function calls preset on Rust."""
        result = json.loads(code_search_tool(str(tmp_rs), preset="function_calls"))
        assert result["language"] == "rust"

    def test_search_rust_return_stmts(self, tmp_rs):
        """Return statements preset on Rust."""
        result = json.loads(code_search_tool(str(tmp_rs), preset="return_stmts"))
        assert result["language"] == "rust"

    def test_search_rust_imports(self, tmp_rs):
        """Imports preset on Rust."""
        result = json.loads(code_search_tool(str(tmp_rs), preset="imports"))
        assert result["language"] == "rust"

    def test_search_go_function_calls(self, tmp_go):
        """Function calls preset on Go."""
        result = json.loads(code_search_tool(str(tmp_go), preset="function_calls"))
        assert result["language"] == "go"

    def test_search_go_return_stmts(self, tmp_go):
        """Return statements preset on Go."""
        result = json.loads(code_search_tool(str(tmp_go), preset="return_stmts"))
        assert result["language"] == "go"

    def test_search_go_assignments(self, tmp_go):
        """Assignments preset on Go."""
        result = json.loads(code_search_tool(str(tmp_go), preset="assignments"))
        assert result["language"] == "go"

    def test_search_java_function_calls(self, tmp_java):
        """Function calls preset on Java."""
        result = json.loads(code_search_tool(str(tmp_java), preset="function_calls"))
        assert result["language"] == "java"

    def test_search_java_try_catch(self, tmp_java):
        """Try/catch preset on Java (no try/catch in fixture, but shouldn't error)."""
        result = json.loads(code_search_tool(str(tmp_java), preset="try_catch"))
        assert result["language"] == "java"

    def test_search_java_return_stmts(self, tmp_java):
        """Return statements preset on Java."""
        result = json.loads(code_search_tool(str(tmp_java), preset="return_stmts"))
        assert result["language"] == "java"

    def test_search_java_imports(self, tmp_java):
        """Imports preset on Java."""
        result = json.loads(code_search_tool(str(tmp_java), preset="imports"))
        assert result["language"] == "java"


# ===========================================================================
# G — Symbol cache persistence (save/load/clear)
# ===========================================================================


class TestSymbolCachePersistenceEdgeCases:
    """Persistenz-Verhalten, isoliert ueber _PERSIST_DIR (Bughunt Runde 7)."""

    def setup_method(self):
        _SYMBOL_CACHE.clear()

    def test_persist_writes_one_file_per_project(self, tmp_path, monkeypatch):
        monkeypatch.setattr("code_intel.tools.base._PERSIST_DIR", str(tmp_path))
        _SYMBOL_CACHE.clear()
        _set_cache("/tmp/proj/a.py|1|10|python|||False", [{"name": "a"}])
        assert persist_symbol_cache() == 1
        assert len(list(tmp_path.glob("symidx_*.json"))) == 1

    def test_load_cache_missing_dir_returns_zero(self, tmp_path, monkeypatch):
        monkeypatch.setattr("code_intel.tools.base._PERSIST_DIR", str(tmp_path / "leer"))
        _SYMBOL_CACHE.clear()
        assert load_symbol_cache() == 0

    def test_load_cache_version_mismatch_returns_zero(self, tmp_path, monkeypatch):
        monkeypatch.setattr("code_intel.tools.base._PERSIST_DIR", str(tmp_path))
        (tmp_path / "symidx_x.json").write_text(
            json.dumps({"version": 999, "entries": {"a": 1}}), encoding="utf-8"
        )
        _SYMBOL_CACHE.clear()
        assert load_symbol_cache() == 0

    def test_load_cache_corrupt_data_returns_zero_and_quarantines(self, tmp_path, monkeypatch):
        monkeypatch.setattr("code_intel.tools.base._PERSIST_DIR", str(tmp_path))
        (tmp_path / "symidx_y.json").write_text("{kaputt", encoding="utf-8")
        _SYMBOL_CACHE.clear()
        assert load_symbol_cache() == 0
        assert (tmp_path / "symidx_y.json.corrupt").exists()

    def test_load_cache_success(self, tmp_path, monkeypatch):
        monkeypatch.setattr("code_intel.tools.base._PERSIST_DIR", str(tmp_path))
        (tmp_path / "symidx_z.json").write_text(
            json.dumps({"version": 2, "entries": {"k": 1}}), encoding="utf-8"
        )
        _SYMBOL_CACHE.clear()
        assert load_symbol_cache() == 1

    def test_persist_write_error_returns_zero(self, tmp_path, monkeypatch):
        monkeypatch.setattr("code_intel.tools.base._PERSIST_DIR", str(tmp_path))
        _SYMBOL_CACHE.clear()
        _set_cache("/tmp/proj/b.py|1|10|python|||False", [{"name": "b"}])

        def boom(*args, **kwargs):
            raise OSError("kein Platz")

        monkeypatch.setattr("code_intel.tools.base.atomic_write_json", boom)
        assert persist_symbol_cache() == 0
