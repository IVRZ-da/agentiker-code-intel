"""CLI-Upgrade-Check fuer dynamische Sprachen (ast-grep 0.51.4).

Prueft, dass die installierte ast-grep-CLI mindestens 0.51.4 ist und dass sie
die Rattle-Konfiguration (data/ast_grep/sgconfig.yml) mit dem Trust-Flag
``--custom-languages allow`` akzeptiert. Vor dem Upgrade liegt /usr/bin/ast-grep
0.44.0 in PATH und die Versionspruefung schlaegt fehl.
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

FIXTURE = Path(__file__).parent / "fixtures" / "rattle_sample.rt"
REPO_ROOT = Path(__file__).resolve().parents[1]
MIN_VERSION = (0, 51, 4)


def _rattle_config() -> Path:
    from code_intel.tools.ast_grep_languages import get_pack

    spec = get_pack("rattle")
    if spec is None:
        pytest.skip("rattle language pack nicht installiert")
    return spec.config_path


def _cli() -> str:
    from code_intel.tools.batch import _find_ast_grep

    exe = _find_ast_grep()
    assert exe, "keine ast-grep-CLI in PATH gefunden"
    return exe


def test_cli_version_at_least_0514() -> None:
    from code_intel.tools import ast_grep_dynamic as agd

    exe = _cli()
    out = subprocess.run([exe, "--version"], capture_output=True, text=True, timeout=5)
    version = agd.parse_cli_version(f"{out.stdout or ''}{out.stderr or ''}")
    assert version is not None, f"CLI-Banner nicht lesbar: {out.stdout!r} {out.stderr!r}"
    assert version >= MIN_VERSION, f"ast-grep {version} < {MIN_VERSION} ({exe})"


def test_cli_accepts_rattle_config_and_trust_flag() -> None:
    exe = _cli()
    config = _rattle_config()
    assert config.is_file(), f"sgconfig fehlt: {config}"
    result = subprocess.run(
        [
            exe, "run",
            "--pattern", "let $V = $E;",
            "--lang", "rattle",
            "--globs", "*.rt",
            "-c", str(config),
            "--custom-languages", "allow",
            "--json=compact",
            str(FIXTURE),
        ],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 0, result.stderr[:300]
    matches = json.loads(result.stdout or "[]")
    assert len(matches) == 1, f"erwartet 1 Treffer, erhalten {len(matches)}"
    assert matches[0]["language"] == "rattle"


def test_cli_scan_with_rattle_config_is_accepted() -> None:
    exe = _cli()
    result = subprocess.run(
        [
            exe, "scan",
            "-c", str(_rattle_config()),
            "--custom-languages", "allow",
            "--json=compact",
            str(FIXTURE),
        ],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 0, result.stderr[:300]
    assert isinstance(json.loads(result.stdout or "[]"), list)
