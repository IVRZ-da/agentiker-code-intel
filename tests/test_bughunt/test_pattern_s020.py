"""S020 (Hardcoded Secrets): Platzhalter raus, Mindestkomplexitaet rein."""

from __future__ import annotations

import json
import re
from pathlib import Path

PLUGIN_ROOT = Path(__file__).resolve().parents[2]


def _s020() -> dict:
    data = json.loads((PLUGIN_ROOT / "bughunt/data/patterns_data.json").read_text(encoding="utf-8"))
    for group in data["patterns"].values():
        for p in group:
            if p.get("pattern_id") == "S020":
                return p
    raise AssertionError("S020 fehlt")


def _matcher():
    from code_intel.bughunt._compat.regex_scan import compile_flags

    pat = _s020()
    flags = compile_flags(pat.get("scan_flags"))
    return re.compile(pat["scan_query"], flags)


def test_placeholder_assignments_do_not_match():
    """Die 48 historisch gemessenen S020-Evidence-Varianten (742 Funde, 100 % FP)."""
    rx = _matcher()
    samples = [
        "PASSWORD = 'richtig-langes-passwort'",
        "secret: 'test-secret-mindestens-32-zeichen-lang-abc'",
        'API_KEY = "sk-1234567890abcdef"',
        "TOKEN: 'test-graph-token'",
        "PASSWORD: 'geheim-und-lang'",
        "password: 'richtig-langes-passwort'",
        "secret = 'client-secret'",
        "secret = 'supersecret'",
        "secret = 'abcdef123'",
        "api_key = 'abcdefghijklmnop1234'",
        "API_KEY = \"sk-live-9f8e7d6c5b4a3210\"",
        "api_key = \"sk-toml-key-12345\"",
        "TOKEN = \"ghp_1234567890abcdef\"",
        "PASSWORD: 'scrypt:32768:8:1:AAAA:'",
        "Token = 'rt-naechster'",
        "password = 'wird-ersetzt'",
    ]
    for line in samples:
        assert rx.search(line) is None, line


def test_realistic_secret_assignments_still_match():
    rx = _matcher()
    positives = [
        'API_KEY = "Kq7mZp2wXr9tVb4nLc8sYh3j"',
        'password = "Xk9mN2pQ7vB4wZ8c"',
        'secret: "aB3dE5fG7hJ9kL1m"',
        'api_key = "Xb8nRq3vZm6yKp2sLd9fJh4w"',
        "TOKEN = 'Zx8Qw2Er5Ty7Ui9Op1As3'",
    ]
    for line in positives:
        assert rx.search(line), line


def test_short_or_low_entropy_values_do_not_match():
    rx = _matcher()
    for line in ['api_key = "abc123"', 'password = "lowercaseonly"',
                 'token = "12345678901234567890"', 'secret = "aaaaaaaaaaaaaaaa"']:
        assert rx.search(line) is None, line


def test_pattern_notes_are_present():
    pat = _s020()
    assert len((pat.get("false_positive_notes") or "").strip()) >= 20
    assert "0.6.66" in pat["false_positive_notes"]
