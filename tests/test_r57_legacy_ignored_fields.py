"""R57-12: Legacy-Flaeche meldet unbekannte Argumente als ``ignored_fields``.

Der Namespace-Dispatcher machte das schon (R8-40); die Einzeltool-Flaeche
schwieg und der Agent glaubte, ``foo=1`` habe gewirkt.
"""

from __future__ import annotations

import json

from code_intel._legacy_facade import legacy_facade

SCHEMA = {
    "name": "code_probe",
    "parameters": {
        "type": "object",
        "properties": {"pattern": {"type": "string"}},
        "required": [],
    },
}


def _handler(args, **kw):
    return json.dumps({"status": "ok", "pattern": args.get("pattern"), "n": 1})


def test_unbekanntes_argument_wird_gemeldet():
    out = legacy_facade(SCHEMA, _handler)({"pattern": "x", "foo": 1})
    data = json.loads(out)
    assert data["ignored_fields"] == ["foo"], data
    assert "this op does not read: foo" in data.get("hint", ""), data


def test_mehrere_unbekannte_argumente_sortiert():
    out = legacy_facade(SCHEMA, _handler)({"pattern": "x", "zeta": 1, "alpha": 2})
    data = json.loads(out)
    assert data["ignored_fields"] == ["alpha", "zeta"], data


def test_bekannte_argumente_ohne_meldung():
    out = legacy_facade(SCHEMA, _handler)({"pattern": "x"})
    data = json.loads(out)
    assert "ignored_fields" not in data, data


def test_kontext_und_interna_felder_zaehlen_nicht():
    out = legacy_facade(SCHEMA, _handler)(
        {"pattern": "x"}, session_id="s1", conversation_id="c1", _raw=True,
    )
    data = json.loads(out)
    assert "ignored_fields" not in data, data
