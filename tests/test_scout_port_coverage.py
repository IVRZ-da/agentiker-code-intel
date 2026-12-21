"""Coverage fuer die aus Scout portierten Module (framework_detect + ui_gap).

Deckt die Pfade ab, die der Happy-Path-Test (test_scout_port_ops.py) nicht
erreicht: generische Dependency-Parser (package.json, requirements.txt, go.mod,
Cargo.toml), .env/Docker-Erkennung, Medusa/Go/Vite-Layer, Route-Parser und die
YAML-Regel-Validierung.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

PLUGIN_ROOT = Path(__file__).resolve().parent.parent


# ─── GenericDependencyDetector ───────────────────────────────────────────────


def test_generic_detector_parses_all_manifests(tmp_path):
    from code_intel.tools.framework_detect.generic import GenericDependencyDetector

    (tmp_path / "package.json").write_text(json.dumps({
        "dependencies": {"react": "^19.0.0", "left-pad": "1.0.0"},
        "devDependencies": {"vitest": "^2.0.0"},
        "peerDependencies": {"react-dom": "^19.0.0"},
    }), encoding="utf-8")
    (tmp_path / "requirements.txt").write_text(
        "# comment\n\nfastapi==0.115.0\nunknownpkg>=2.0\n-e ./local\n", encoding="utf-8")
    (tmp_path / "go.mod").write_text(
        "module example.com/x\n\nrequire (\n"
        "\tgithub.com/gin-gonic/gin v1.9.0\n\tfoo/bar v1.0.0\n)\n"
        "require github.com/stretchr/testify v1.8.0\n", encoding="utf-8")
    (tmp_path / "Cargo.toml").write_text(
        "[package]\nname = \"x\"\nversion = \"0.1.0\"\n\n"
        "[dependencies]\nserde = \"1.0\"\n"
        "actix-web = { version = \"4.0\", features = [\"macros\"] }\n\n"
        "[dev-dependencies]\ntokio = \"1.0\"\n\n"
        "[build-dependencies]\ncc = \"1.0\"\n", encoding="utf-8")

    det = GenericDependencyDetector()
    results = det.detect(tmp_path)
    names = {fw.name for fw in results}
    assert {"react", "left-pad", "vitest", "fastapi", "unknownpkg",
            "github.com/gin-gonic/gin", "foo/bar", "github.com/stretchr/testify",
            "serde", "actix-web", "tokio", "cc"} <= names
    cats = {fw.name: fw.category for fw in results}
    assert cats["left-pad"] == "other"
    assert cats["unknownpkg"] == "other"
    assert cats["foo/bar"] == "other"
    # Versionen werden von Operatoren befreit
    assert any(fw.name == "fastapi" and fw.version == "0.115.0" for fw in results)


def test_generic_detector_reports_bad_package_json(tmp_path):
    from code_intel.tools.framework_detect.generic import GenericDependencyDetector

    (tmp_path / "package.json").write_text("{ kein json", encoding="utf-8")
    (tmp_path / "package.json").write_text("[1, 2, 3]", encoding="utf-8")
    det = GenericDependencyDetector()
    assert det.detect(tmp_path) == []
    assert det.errors, "unlesbares Manifest muss in errors landen"


# ─── .env / Docker / Compose ────────────────────────────────────────────────


def test_env_and_docker_images_are_detected(tmp_path):
    from code_intel.tools.framework_detect import detect_frameworks

    (tmp_path / ".env").write_text(
        "# comment\n"
        "DATABASE_URL=postgres://localhost:5432/db\n"
        "REDIS_URL=redis://localhost:6379\n"
        "SENTRY_DSN=https://x\n"
        "NEXT_PUBLIC_SITE=foo\n"
        "OHNE_GLEICHHEITSZEICHEN\n"
        "=leer\n", encoding="utf-8")
    (tmp_path / "docker-compose.yml").write_text(
        "services:\n"
        "  db:\n    image: postgres:16\n"
        "  cache:\n    image: \"redis:7\"\n"
        "  unknown:\n    image: ghcr.io/foo/bar:1\n"
        "  empty:\n    image: \n", encoding="utf-8")
    (tmp_path / "Dockerfile").write_text(
        "FROM node:20 AS build\nRUN npm ci\nFROM python:3.13-slim\n", encoding="utf-8")

    profile = detect_frameworks(str(tmp_path))
    fws = {fw["name"] for entries in profile["frameworks"].values() for fw in entries}
    assert {"postgresql", "redis", "node", "python", "sentry", "nextjs"} <= fws


# ─── UI-Layer-Discovery (Medusa, Go, Vite) ──────────────────────────────────


def test_medusa_admin_api_modules(tmp_path):
    from code_intel.tools.ui_discovery import discover_uis, summarize_ui_layers
    from code_intel.tools.ui_mapping import build_coverage_matrix

    (tmp_path / "src" / "modules" / "orders").mkdir(parents=True)
    (tmp_path / "src" / "modules" / "orders" / "index.ts").write_text("export const x=1", encoding="utf-8")
    (tmp_path / "src" / "admin" / "routes" / "orders").mkdir(parents=True)
    (tmp_path / "src" / "admin" / "routes" / "orders" / "page.tsx").write_text("export default function P(){return null}", encoding="utf-8")
    (tmp_path / "src" / "api" / "admin" / "orders").mkdir(parents=True)
    (tmp_path / "src" / "api" / "admin" / "orders" / "route.ts").write_text("export async function GET(){}", encoding="utf-8")
    (tmp_path / "src" / "api" / "store" / "cart" / "[id]").mkdir(parents=True)
    (tmp_path / "src" / "api" / "store" / "cart" / "[id]" / "route.ts").write_text("export async function POST(){}", encoding="utf-8")

    layers = discover_uis(str(tmp_path))
    types = {layer.ui_type for layer in layers}
    assert {"medusa-admin", "medusa-api"} <= types
    summary = summarize_ui_layers(layers)
    assert "medusa" in summary

    matrix = build_coverage_matrix(str(tmp_path))
    cov = matrix["_coverage"]
    assert cov["total_modules"] == 1
    assert cov["with_admin"] == 1
    assert isinstance(matrix["_gaps"], list)


def test_go_handler_layer_and_routes(tmp_path):
    from code_intel.tools.ui_discovery import discover_uis, summarize_ui_layers

    (tmp_path / "go.mod").write_text("module example.com/app\n\ngo 1.22\n", encoding="utf-8")
    (tmp_path / "internal" / "core" / "orders").mkdir(parents=True)
    (tmp_path / "internal" / "core" / "orders" / "main.go").write_text("package orders", encoding="utf-8")
    (tmp_path / "internal" / "api").mkdir(parents=True)
    (tmp_path / "internal" / "api" / "router.go").write_text(
        'package api\nfunc Setup(r *mux.Router) {\n'
        '  router.GET("/api/v1/items/{id}", h)\n'
        '  mux.HandleFunc(`/health`, h)\n'
        '  // Route: /internal/status\n'
        '}\n', encoding="utf-8")

    layers = discover_uis(str(tmp_path))
    go_layers = [layer for layer in layers if layer.ui_type == "go-handler"]
    assert go_layers, "Go-Handler-Layer fehlt"
    paths = {r["path"] for r in go_layers[0].routes}
    assert "/api/v1/items/{id}" in paths
    assert "/health" in paths
    assert "/internal/status" in paths
    assert "go" in summarize_ui_layers(layers).lower() or "handler" in summarize_ui_layers(layers).lower()


def test_vite_layers_in_apps_and_packages(tmp_path):
    from code_intel.tools.ui_discovery import discover_uis

    (tmp_path / "apps" / "storefront").mkdir(parents=True)
    (tmp_path / "apps" / "storefront" / "vite.config.ts").write_text("export default {}", encoding="utf-8")
    (tmp_path / "packages" / "shop-ui").mkdir(parents=True)
    (tmp_path / "packages" / "shop-ui" / "vite.config.js").write_text("module.exports={}", encoding="utf-8")

    layers = discover_uis(str(tmp_path))
    vite_layers = {(layer.ui_type, layer.name) for layer in layers if layer.ui_type == "vite"}
    assert ("vite", "storefront") in vite_layers
    assert ("vite", "shop-ui") in vite_layers


def test_known_ui_subdirs_and_bad_root(tmp_path):
    from code_intel.tools.ui_discovery import discover_uis

    sub = tmp_path / "storefront"
    sub.mkdir()
    (sub / "vite.config.ts").write_text("export default {}", encoding="utf-8")
    layers = discover_uis(str(tmp_path))
    assert any(layer.ui_type == "vite" and layer.name == "storefront" for layer in layers)

    assert discover_uis(str(tmp_path / "gibt-es-nicht")) == []


# ─── Route-Parser + Summary ─────────────────────────────────────────────────


def test_route_parsers_and_summary():
    from code_intel.tools.ui_discovery import (
        _parse_api_route,
        _parse_medusa_admin_route,
        _parse_nextjs_route,
        summarize_ui_layers,
    )

    r = _parse_nextjs_route("app/(store)/products/[handle]/page.tsx")
    assert "store" in r["groups"]
    assert "handle" in r["params"]
    assert r["route_type"] == "detail"

    protected = _parse_nextjs_route("app/(protected)/dashboard/page.tsx")
    assert protected["auth_status"] == "protected"
    guest = _parse_nextjs_route("app/(guest)/login/page.tsx")
    assert guest["auth_status"] == "guest"

    admin = _parse_medusa_admin_route("routes/orders/page.tsx")
    assert admin["path"] == "/orders"

    api = _parse_api_route("api/store/cart/[id]/route.ts")
    assert api["params"] == ["id"]
    assert api["route_type"] == "api"

    assert summarize_ui_layers([]) == "Keine UI-Layer gefunden."


# ─── YAML-Regel-Loader ──────────────────────────────────────────────────────


def test_yaml_rule_loader_loads_shipped_rules():
    from code_intel.tools.framework_detect.yaml_rule_loader import (
        YamlRuleLoader,
        VALID_CATEGORIES,
    )
    from code_intel.tools.framework_detect.base import DEFAULT_YAML_RULES_DIR

    loader = YamlRuleLoader()
    rules = loader.load_all(DEFAULT_YAML_RULES_DIR)
    assert len(rules) >= 9
    assert all(rule.category in VALID_CATEGORIES for rule in rules)
    detector = loader.to_detector(rules[0])
    assert detector is not None


def test_yaml_rule_loader_rejects_invalid_entries(tmp_path):
    from code_intel.tools.framework_detect.yaml_rule_loader import (
        YamlMarker,
        YamlRule,
        YamlRuleLoader,
    )

    with pytest.raises(ValueError):
        YamlRule(name="x", category="gibt-es-nicht", markers=[YamlMarker(file="a")])
    with pytest.raises(ValueError):
        YamlMarker(file="a", confidence="extrem")

    bad = tmp_path / "bad.yaml"
    bad.write_text("rules:\n  - name: x\n    category: nope\n    markers:\n"
                   "      - file: package.json\n", encoding="utf-8")
    loader = YamlRuleLoader()
    assert loader.load_all(str(tmp_path)) == []


def test_framework_rules_dir_points_inside_plugin():
    from code_intel.tools.framework_detect.base import DEFAULT_YAML_RULES_DIR

    assert Path(DEFAULT_YAML_RULES_DIR).resolve() == (PLUGIN_ROOT / "data" / "rules").resolve()
