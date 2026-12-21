"""capsule mit ``symbol`` statt ``line`` (0.6.152, Adoption B3).

Gemessen 30 Tage: ``code_search op=capsule`` scheiterte mit
„op 'capsule' requires line (got: …, symbol, …)" und bei geratenem Symbol mit
„nicht aufgeloest (… not found in … — pass line=)" ohne Kandidaten. Diese
Tests halten fest: das Schema verlangt nur ``path``, ``symbol`` loest auf,
Mehrdeutigkeit und Nicht-Fund nennen Kandidaten.
"""

from __future__ import annotations

import json

from code_intel.tools.capsule import CODE_CAPSULE_SCHEMA, code_capsule_tool

FIXTURE = '''def helper_one():
    pass


def helper_one(x):
    return x


class Widget:
    def run(self):
        return helper_one()
'''


def _as_dict(result) -> dict:
    if isinstance(result, dict):
        return result
    return json.loads(result)


def test_schema_verlangt_nur_path():
    params = CODE_CAPSULE_SCHEMA["parameters"]
    assert params["required"] == ["path"]
    assert "symbol" in params["properties"]
    assert "line" in params["properties"]


def test_symbol_ohne_line_loest_auf(tmp_path):
    f = tmp_path / "m.py"
    f.write_text(FIXTURE)

    res = _as_dict(code_capsule_tool(str(f), symbol="Widget"))

    assert "error" not in res, res
    assert res["symbol"] == "Widget"
    assert res["line"] == 9
    assert res["kind"] == "class"


def test_mehrdeutiges_symbol_nennt_kandidaten(tmp_path):
    f = tmp_path / "m.py"
    f.write_text(FIXTURE)

    res = _as_dict(code_capsule_tool(str(f), symbol="helper_one"))

    assert res.get("status") == "error", res
    err = res.get("error") or res.get("message") or ""
    assert "helper_one" in err
    assert "ambiguous" in err or "line" in err


def test_unbekanntes_symbol_nennt_kandidaten(tmp_path):
    f = tmp_path / "m.py"
    f.write_text(FIXTURE)

    res = _as_dict(code_capsule_tool(str(f), symbol="helper"))

    assert res.get("status") == "error", res
    err = res.get("error") or res.get("message") or ""
    assert "nicht aufgeloest" in err
    assert "Meinten Sie" in err, err
    assert "helper_one" in err


def test_ohne_line_und_symbol_bleibt_fehler(tmp_path):
    f = tmp_path / "m.py"
    f.write_text(FIXTURE)

    res = _as_dict(code_capsule_tool(str(f)))

    assert res.get("status") == "error", res
    assert "symbol" in json.dumps(res)
