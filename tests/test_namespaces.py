"""Tests for the namespace tool fusion (P3.3).

The fusion replaces 70 individual ``code_*`` tool schemas with 7 dispatchers.
The critical invariant: nothing may disappear — every tool in the real
registration catalog must be reachable through exactly one ``op``.
"""

from __future__ import annotations

import json
from unittest.mock import MagicMock

import pytest
from code_intel import namespaces as ns

# ─── Fixtures ────────────────────────────────────────────────────────────────


@pytest.fixture(scope="module")
def catalog():
    """The real registration catalog (AST tools + LSP tools)."""
    from code_intel import _register_ast_tools, _register_bughunt
    from code_intel.lsp.handlers import register_lsp_tools

    ns.reset_catalog()
    cat = ns.build_catalog(_register_ast_tools, register_lsp_tools, _register_bughunt)
    assert cat, "catalog must not be empty"
    return cat


@pytest.fixture
def fake_catalog():
    """Two ops with required parameters, one without."""
    return {
        "code_alpha": {
            "schema": {
                "parameters": {
                    "type": "object",
                    "properties": {"path": {"type": "string", "description": "project directory"}, "line": {"type": "integer"}},
                    "required": ["path"],
                }
            },
            "handler": lambda args: json.dumps({"status": "ok", "echo": args}),
            "description": "alpha",
        },
        "code_beta": {
            "schema": {
                "parameters": {
                    "type": "object",
                    "properties": {"query": {"type": "string", "description": "q"}},
                    "required": [],
                }
            },
            "handler": lambda args: json.dumps({"status": "ok", "beta": args}),
            "description": "beta",
        },
    }


# ─── Flag ────────────────────────────────────────────────────────────────────


class TestFlag:
    def test_default_off(self, monkeypatch):
        """Default = Deferred-Einzeltool-Flaeche; Dispatcher nur per Flag (t2)."""
        monkeypatch.delenv(ns.ENV_FLAG, raising=False)
        assert ns.namespaces_enabled() is False

    @pytest.mark.parametrize("value", ["0", "false", "no", "off", "legacy", "FALSE", "", "quatsch"])
    def test_explicit_off(self, monkeypatch, value):
        monkeypatch.setenv(ns.ENV_FLAG, value)
        assert ns.namespaces_enabled() is False

    @pytest.mark.parametrize("value", ["1", "true", "yes", "on", "dispatcher", "namespaces"])
    def test_explicit_on(self, monkeypatch, value):
        monkeypatch.setenv(ns.ENV_FLAG, value)
        assert ns.namespaces_enabled() is True


# ─── Coverage: nothing may be lost ───────────────────────────────────────────


class TestCoverage:
    def test_union_of_ops_equals_catalog(self, catalog):
        declared = [(group, op) for group, cfg in ns.GROUPS.items() for op in cfg["ops"]]
        expected = set(catalog)

        assert len(declared) == len(set(declared)), (
            f"(group, op) doppelt zugeordnet: {[x for x in declared if declared.count(x) > 1]}"
        )

        mapped = {ns._op_tool_name(group, op) for group, op in declared}
        missing = expected - mapped
        unknown = mapped - expected
        assert not missing, f"Tools ohne Namespace-Op (würden verloren gehen): {sorted(missing)}"
        assert not unknown, f"Ops ohne echtes Tool: {sorted(unknown)}"

    def test_eight_groups(self):
        assert len(ns.GROUPS) == 8

    def test_every_group_has_ops_in_catalog(self, catalog):
        for group, cfg in ns.GROUPS.items():
            present = [op for op in cfg["ops"] if ns._op_tool_name(group, op) in catalog]
            assert present, f"{group} hat keine auflösbaren Ops"


class TestSchemas:
    def test_one_spec_per_group(self, catalog):
        specs = ns.build_tool_specs(catalog)
        assert len(specs) == 8
        assert {s["name"] for s in specs} == set(ns.GROUPS)

    def test_schema_shape(self, catalog):
        for spec in ns.build_tool_specs(catalog):
            params = spec["schema"]["parameters"]
            assert params["type"] == "object"
            assert params["required"] == ["op"]
            props = params["properties"]
            # R10-14: "batch" steht im Enum, aber nicht in ops (es ist kein
            # Einzel-Op-Handler, sondern ein Dispatcher-Zweig).
            expected_enum = ["help", "batch", *spec["ops"]]
            if spec.get("advanced_ops"):
                expected_enum.append("advanced")
            assert props["op"]["enum"] == expected_enum, f"{spec['name']}: op-Enum falsch"
            assert len(props) > 1, f"{spec['name']}: keine Parameter übernommen"

    def test_required_params_of_every_tool_are_available(self, catalog):
        """A tool's required args must be expressible in its namespace schema."""
        for spec in ns.build_tool_specs(catalog):
            for op in spec["ops"]:
                tool_params = (catalog[ns._op_tool_name(spec["name"], op)]["schema"] or {}).get("parameters") or {}
                required = tool_params.get("required") or []
                missing = [r for r in required if r not in spec["schema"]["parameters"]["properties"]]
                assert not missing, f"{spec['name']}/op={op}: Pflichtparameter fehlen im Schema: {missing}"

    def test_all_declared_params_have_types(self, catalog):
        for spec in ns.build_tool_specs(catalog):
            for key, val in spec["schema"]["parameters"]["properties"].items():
                assert val.get("type") in {"string", "integer", "boolean", "array", "number", "object"}, (
                    f"{spec['name']}.{key}: type fehlt"
                )


class TestTokenBudget:
    def test_namespaces_are_much_cheaper_than_legacy(self, catalog):
        legacy = json.dumps(
            [
                {
                    "name": name,
                    "description": tool.get("description", ""),
                    "parameters": (tool.get("schema") or {}).get("parameters") or {},
                }
                for name, tool in catalog.items()
            ],
            ensure_ascii=False,
        )
        fused = json.dumps(
            [
                {"name": s["name"], "description": s["schema"]["description"], "parameters": s["schema"]["parameters"]}
                for s in ns.build_tool_specs(catalog)
            ],
            ensure_ascii=False,
        )

        legacy_tok = len(legacy) / 3.7
        fused_tok = len(fused) / 3.7
        assert fused_tok < legacy_tok * 0.75, (
            f"Fusion spart zu wenig: legacy {legacy_tok:.0f} Tok vs "
            f"namespaces {fused_tok:.0f} Tok "
            f"({(1 - fused_tok / legacy_tok) * 100:.0f} % Ersparnis, erwartet >25 %)")


# ─── Dispatch ────────────────────────────────────────────────────────────────


class TestDispatch:
    def test_dispatch_passes_args(self, fake_catalog, monkeypatch):
        monkeypatch.setitem(ns.GROUPS, "code_search", {"description": "d", "ops": ["alpha", "beta"]})
        spec = ns.build_tool_specs(fake_catalog)[0]
        out = json.loads(spec["handler"]({"op": "alpha", "path": "/x.py", "line": 3}))
        assert out["status"] == "ok"
        assert out["echo"] == {"path": "/x.py", "line": 3}

    def test_op_is_not_forwarded(self, fake_catalog, monkeypatch):
        monkeypatch.setitem(ns.GROUPS, "code_search", {"description": "d", "ops": ["alpha", "beta"]})
        spec = ns.build_tool_specs(fake_catalog)[0]
        out = json.loads(spec["handler"]({"op": "beta", "query": "x"}))
        assert "op" not in out["beta"]

    def test_missing_op_lists_choices(self, fake_catalog, monkeypatch):
        monkeypatch.setitem(ns.GROUPS, "code_search", {"description": "d", "ops": ["alpha", "beta"]})
        spec = ns.build_tool_specs(fake_catalog)[0]
        out = json.loads(spec["handler"]({}))
        assert out["status"] == "error"
        assert "alpha" in out["error"] and "beta" in out["error"]

    def test_unknown_op(self, fake_catalog, monkeypatch):
        monkeypatch.setitem(ns.GROUPS, "code_search", {"description": "d", "ops": ["alpha", "beta"]})
        spec = ns.build_tool_specs(fake_catalog)[0]
        out = json.loads(spec["handler"]({"op": "gamma"}))
        assert out["status"] == "error"
        assert "unknown op" in out["error"]

    def test_missing_required_param_is_named(self, fake_catalog, monkeypatch):
        monkeypatch.setitem(ns.GROUPS, "code_search", {"description": "d", "ops": ["alpha", "beta"]})
        spec = ns.build_tool_specs(fake_catalog)[0]
        out = json.loads(spec["handler"]({"op": "alpha"}))
        assert out["status"] == "error"
        assert "path" in out["error"]

    def test_handler_exception_becomes_error_json(self, fake_catalog, monkeypatch):
        def boom(args):
            raise RuntimeError("kaputt")

        fake_catalog["code_alpha"]["handler"] = boom
        monkeypatch.setitem(ns.GROUPS, "code_search", {"description": "d", "ops": ["alpha", "beta"]})
        spec = ns.build_tool_specs(fake_catalog)[0]
        out = json.loads(spec["handler"]({"op": "alpha", "path": "/x"}))
        assert out["status"] == "error"
        assert "kaputt" in out["error"]

    def test_kwargs_are_merged(self, fake_catalog, monkeypatch):
        monkeypatch.setitem(ns.GROUPS, "code_search", {"description": "d", "ops": ["alpha", "beta"]})
        spec = ns.build_tool_specs(fake_catalog)[0]
        out = json.loads(spec["handler"](op="beta", query="kw"))
        assert out["beta"] == {"query": "kw"}


# ─── Registration ────────────────────────────────────────────────────────────


class TestHelp:
    """``op=help`` liest aus der Registry — Pflichtfelder, Beispiel, Caps."""

    @staticmethod
    def _handler(catalog, group="code_search"):
        specs = {spec["name"]: spec for spec in ns.build_tool_specs(catalog)}
        return specs[group]["handler"]

    def test_help_without_target_lists_the_group(self, catalog):
        out = self._handler(catalog)({"op": "help"})
        assert "code_search:" in out
        assert "op=symbols" in out and "tier 1" in out
        assert "op=help query=<op>" in out

    def test_help_with_target_shows_fields_example_and_caps(self, catalog):
        out = self._handler(catalog)({"op": "help", "query": "symbols"})
        assert "op=symbols" in out
        assert "required: path" in out
        assert "example:" in out and "'op': 'symbols'" in out
        assert "limits:" in out and "max_tokens=1500" in out

    def test_help_routes_foreign_ops_to_their_group(self, catalog):
        # 30 d: code_search op=references/diagnostics und code_graph
        # op=type_hierarchy kamen an. Der Host validiert das Enum vor dem
        # Handler — die Gruppenhilfe ist der Ort fuer die Zielgruppe.
        search_help = self._handler(catalog, "code_search")({"op": "help"})
        assert "references" in search_help and "code_lsp" in search_help
        assert "callers" in search_help and "code_graph" in search_help
        graph_help = self._handler(catalog, "code_graph")({"op": "help"})
        assert "type_hierarchy" in graph_help and "code_lsp" in graph_help

    def test_help_accepts_symbol_as_target_carrier(self, catalog):
        out = self._handler(catalog, "code_lsp")({"op": "help", "symbol": "definition"})
        assert "op=definition" in out and "required:" in out

    def test_help_for_foreign_op_names_the_group(self, catalog):
        payload = json.loads(self._handler(catalog)({"op": "help", "query": "definition"}))
        assert payload["status"] == "error"
        assert "code_search" in payload["help"]

    def test_missing_required_carries_registry_help(self, catalog):
        payload = json.loads(self._handler(catalog)({"op": "symbols"}))
        assert payload["status"] == "error"
        assert "requires path" in payload["error"]
        assert "required: path" in payload["help"]

    def test_unknown_op_carries_group_help(self, catalog):
        payload = json.loads(self._handler(catalog)({"op": "nope"}))
        assert payload["status"] == "error"
        assert "unknown op 'nope'" in payload["error"]
        assert "op=search" in payload["help"]

    def test_missing_op_carries_group_help(self, catalog):
        # t7: ohne op faellt code_search auf seinen Default (search) zurueck;
        # fehlende Pflichtfelder liefern weiter die Op-Hilfe + Hinweissatz.
        payload = json.loads(self._handler(catalog)({}))
        assert payload["status"] == "error"
        assert "op fehlte — Default 'search'" in payload.get("note", "")
        assert "op=search" in payload["help"]

    def test_schema_description_mentions_help(self, catalog):
        specs = {spec["name"]: spec for spec in ns.build_tool_specs(catalog)}
        assert "op=help query=<op>" in specs["code_search"]["description"]

    def test_op_field_description_mentions_help(self, catalog):
        # Der help-Pfad muss auch dort stehen, wo das Schema das op-Feld
        # beschreibt — das Tool-Ops-Fenster liest tool_describe, nicht den Text.
        specs = {spec["name"]: spec for spec in ns.build_tool_specs(catalog)}
        for name, spec in specs.items():
            desc = spec["schema"]["parameters"]["properties"]["op"]["description"]
            assert "op=help" in desc, name

    def test_group_descriptions_explain_core_ops(self, catalog):
        # Die Op-Namen allein sagen dem Modell nichts. Fuer die taeglichen Ops
        # muss ein Satz dabeistehen (was, mit welchen Pflichtangaben).
        specs = {s["name"]: s for s in ns.build_tool_specs(catalog)}
        expect = {
            "code_search": ("search:", "symbols:", "overview:", "capsule:"),
            "code_lsp": ("diagnostics:", "references:", "definition:"),
            "code_graph": ("callers:", "impact:"),
            "code_edit": ("rename:", "replace_body:"),
            "code_review": ("diff_analysis:",),
            "code_git": ("git_blame:",),
            "code_meta": ("index:", "workspace_symbols:"),
        }
        for name, needles in expect.items():
            desc = specs[name]["schema"]["description"]
            for needle in needles:
                assert needle in desc, f"{name}: {needle} fehlt in der Description"

    def test_description_does_not_duplicate_the_op_enum(self, catalog):
        # Das Enum steht im Schema; die Description-Wiederholung kostete Budget,
        # das die Kern-Op-Saetze brauchen (6600-Token-Gate).
        for spec in ns.build_tool_specs(catalog):
            assert "Ops: " not in spec["description"], spec["name"]

    def test_help_is_part_of_the_op_enum(self, catalog):
        # 0.6.40 bewarb op=help in jeder Description, das Enum enthielt es aber
        # nicht — der Aufruf scheiterte an der Validierung (F18).
        specs = {spec["name"]: spec for spec in ns.build_tool_specs(catalog)}
        for spec in specs.values():
            assert "help" in spec["schema"]["parameters"]["properties"]["op"]["enum"]


class TestRegistration:
    def test_registers_seven_tools_with_full_schema(self, catalog):
        ctx = MagicMock()
        count = ns.register_namespaces(ctx, catalog)

        assert count == 8
        assert ctx.register_tool.call_count == 8
        for call in ctx.register_tool.call_args_list:
            kwargs = call.kwargs
            name = kwargs["name"]
            schema = kwargs["schema"]
            assert schema["name"] == name
            params = schema.get("parameters")
            assert isinstance(params, dict), f"{name}: parameters fehlen"
            assert params["properties"], f"{name}: leeres Schema"
            assert callable(kwargs["handler"])
            assert kwargs["toolset"] == ns.TOOLSET

    def test_real_op_runs_real_handler(self, catalog):
        """End-to-end: op=symbols must execute the original code_symbols handler."""
        spec = [s for s in ns.build_tool_specs(catalog) if s["name"] == "code_search"][0]
        out = spec["handler"]({"op": "symbols", "path": "/home/jo/.hermes/plugins/code_intel/_fmt.py"})
        assert "def " in out or "fmt_ok" in out


class TestOpsDiaet:
    """Ops-Diaet 0.6.162: Kern-Enum, advanced-Sentinel, Editor-Ops raus."""

    EDITOR_ONLY = (
        "inlay_hints", "inline_values", "selection_range", "code_lens",
        "linked_editing", "document_links", "folding_range",
    )

    @staticmethod
    def _specs(catalog):
        return {s["name"]: s for s in ns.build_tool_specs(catalog)}

    def test_editor_only_ops_not_in_any_enum(self, catalog):
        specs = self._specs(catalog)
        for name, spec in specs.items():
            enum = spec["schema"]["parameters"]["properties"]["op"]["enum"]
            for op in self.EDITOR_ONLY:
                assert op not in enum, f"{name}: {op} noch im Enum"

    def test_editor_only_op_is_unknown_for_handler(self, catalog):
        spec = self._specs(catalog)["code_lsp"]
        out = json.loads(spec["handler"]({"op": "inlay_hints", "path": "x.py"}))
        assert out["status"] == "error" and "unknown op" in out["error"]

    def test_core_enum_is_small_and_has_advanced_sentinel(self, catalog):
        """0.6.168 (t5): Schema voll — jedes Gruppen-Enum traegt ALLE Ops, kein advanced."""
        specs = self._specs(catalog)
        for name, spec in specs.items():
            enum = spec["schema"]["parameters"]["properties"]["op"]["enum"]
            assert "advanced" not in enum, name
            assert enum == ["help", "batch", *spec["ops"]], name
            assert spec["advanced_ops"] == [], f"{name}: advanced_ops muessen leer sein"
            for op in self.EDITOR_ONLY:
                assert op not in enum, f"{name}: Editor-Op {op} im Enum"

    def test_bughunt_enum_unchanged_without_advanced(self, catalog):
        spec = self._specs(catalog)["bughunt"]
        enum = spec["schema"]["parameters"]["properties"]["op"]["enum"]
        assert "advanced" not in enum
        assert spec["advanced_ops"] == []

    def test_advanced_op_without_subop_is_rejected(self, catalog):
        handler = self._specs(catalog)["code_graph"]["handler"]
        out = json.loads(handler({"op": "advanced", "path": "x.py"}))
        assert out["status"] == "error"
        assert "requires subop" in out["error"]

    def test_advanced_route_has_no_ops_left(self, catalog):
        handler = self._specs(catalog)["code_graph"]["handler"]
        out = json.loads(handler({"op": "advanced", "subop": "nope", "path": "x.py"}))
        assert out["status"] == "error"
        assert "is not an advanced op" in out["error"]

    def test_formerly_advanced_op_is_directly_callable(self, catalog):
        spec = self._specs(catalog)["code_graph"]
        out = json.loads(spec["handler"]({
            "op": "complexity",
            "path": "/home/jo/.hermes/plugins/code_intel/_fmt.py",
        }))
        assert out.get("status") in ("ok", "partial"), out.get("error")

    def test_help_lists_former_advanced_ops_directly(self, catalog):
        handler = self._specs(catalog)["code_graph"]["handler"]
        out = json.loads(handler({"op": "help"}))["help"]
        assert "op=complexity" in out
        assert "Advanced: op=advanced subop=<op>." not in out

    def test_help_query_for_advanced_op_still_works(self, catalog):
        handler = self._specs(catalog)["code_graph"]["handler"]
        out = json.loads(handler({"op": "help", "query": "complexity"}))["help"]
        assert "op=complexity" in out and "required:" in out


class TestSteeringSection:
    """Steering laeuft ueber ctx.register_system_prompt_section — ohne Core-Patch.

    Absicht bleibt: der Hinweis darf nie auf Tools zeigen, die der aktive Modus
    nicht hat. Seit v0.6.37 wird dafuer kein fremdes Tool-Schema mehr gepatcht
    (Hermes-Review PR #157345, Punkt 2).
    """

    TOUCHED = ("search_files", "read_file", "patch")
    LEGACY_ONLY = ("code_symbols", "code_refactor", "code_definition", "code_references")

    class _Ctx:
        def __init__(self):
            self.sections = {}

        def register_system_prompt_section(self, section_id, content, **kwargs):
            self.sections[section_id] = content

    def test_section_deferred_default(self, monkeypatch):
        """Default (deferred Einzeltools): Text nennt die 4 Eager-Tools + tool_search."""
        import code_intel as ci

        monkeypatch.delenv("CODE_INTEL_NAMESPACES", raising=False)
        ctx = self._Ctx()
        ci._register_steering_section(ctx)

        assert "code-intel" in ctx.sections
        text = ctx.sections["code-intel"]
        assert "code_search" in text and "code_symbols" in text
        assert "code_diagnostics" in text and "tool_search" in text

    def test_section_uses_dispatcher_ops(self, monkeypatch):
        """Dispatcher-Modus (Flag an): alte Zusicherung gilt weiter."""
        import code_intel as ci

        monkeypatch.setenv("CODE_INTEL_NAMESPACES", "1")
        ctx = self._Ctx()
        ci._register_steering_section(ctx)

        assert "code-intel" in ctx.sections
        text = ctx.sections["code-intel"]
        assert "code_search" in text and "code_edit" in text
        for gone in self.LEGACY_ONLY:
            assert gone not in text, f"Steering nennt {gone} — im Dispatcher-Modus existiert das nicht"

    def test_no_schema_mutation(self):
        from tools.registry import registry

        for name in self.TOUCHED + self.LEGACY_ONLY:
            registry.register(name=name, toolset="t", schema={"description": "base"})
        import code_intel as ci

        ci._register_steering_section(self._Ctx())

        for name in self.TOUCHED:
            entry = registry.get_entry(name)
            assert entry is not None
            assert entry.schema["description"] == "base", (
                f"{name}-Schema wurde mutiert — Core-Patch ist zurueck"
            )

    def test_missing_api_does_not_raise(self):
        import code_intel as ci

        class _OldCtx:
            pass

        ci._register_steering_section(_OldCtx())


# ─── Host-Kontext vs Agent-Argumente ─────────────────────────────────────────


class TestHostContext:
    """Hermes schickt seine session_id (local-<sha256>) als kwarg in jeden Call.

    Ein gleichnamiges Agent-Argument muss gewinnen; die Host-Session-ID bleibt
    fuer die Pfadaufloesung (Session-cwd) erhalten.
    """

    HOST_SID = "local-" + "ab" * 32
    HUNT_SID = "6038c12b-159"

    @staticmethod
    def _spec(fake_catalog, monkeypatch):
        monkeypatch.setitem(ns.GROUPS, "code_search", {"description": "d", "ops": ["alpha", "beta"]})
        return ns.build_tool_specs(fake_catalog)[0]

    def test_agent_session_id_wins_over_host_kwarg(self, fake_catalog, monkeypatch):
        seen: dict = {}

        def capture(args):
            seen.update(args)
            return json.dumps({"status": "ok"})

        fake_catalog["code_alpha"]["handler"] = capture
        spec = self._spec(fake_catalog, monkeypatch)
        out = json.loads(spec["handler"](
            {"op": "alpha", "path": "/x.py", "session_id": self.HUNT_SID},
            session_id=self.HOST_SID,
        ))
        assert out["status"] == "ok"
        assert seen["session_id"] == self.HUNT_SID

    def test_host_context_reaches_handler_when_agent_sets_nothing(self, fake_catalog, monkeypatch):
        seen: dict = {}

        def capture(args):
            seen.update(args)
            return json.dumps({"status": "ok"})

        fake_catalog["code_alpha"]["handler"] = capture
        spec = self._spec(fake_catalog, monkeypatch)
        json.loads(spec["handler"]({"op": "alpha", "path": "/x.py"}, session_id=self.HOST_SID))
        assert seen["session_id"] == self.HOST_SID

    def test_path_resolution_uses_host_session_id(self, fake_catalog, monkeypatch):
        calls: list = []

        def fake_resolve(raw, session_id=None):
            calls.append(session_id)
            return raw

        import importlib

        paths_mod = importlib.import_module("code_intel._paths")
        monkeypatch.setattr(paths_mod, "resolve_session_relative_path", fake_resolve)
        spec = self._spec(fake_catalog, monkeypatch)
        spec["handler"](
            {"op": "alpha", "path": "sub/x.py", "session_id": self.HUNT_SID},
            session_id=self.HOST_SID,
        )
        assert calls == [self.HOST_SID]

    def test_batch_path_resolution_uses_host_session_id(self, fake_catalog, monkeypatch):
        calls: list = []

        def fake_resolve(raw, session_id=None):
            calls.append(session_id)
            return raw

        import importlib

        paths_mod = importlib.import_module("code_intel._paths")
        monkeypatch.setattr(paths_mod, "resolve_session_relative_path", fake_resolve)
        spec = self._spec(fake_catalog, monkeypatch)
        spec["handler"](
            {"op": "batch", "ops": [{"op": "alpha", "path": "sub/x.py"}]},
            session_id=self.HOST_SID,
        )
        assert calls == [self.HOST_SID]


# ─── t13: Setting project_default_path ───────────────────────────────────────


class TestProjectDefaultPath:
    """Setting project_default_path: aktives Projekt als Default-Pfad (Default aus)."""

    @staticmethod
    def _spec(fake_catalog, monkeypatch):
        monkeypatch.setitem(ns.GROUPS, "code_search", {"description": "d", "ops": ["alpha", "beta"]})
        return ns.build_tool_specs(fake_catalog)[0]

    @staticmethod
    def _bridge(monkeypatch, path):
        import importlib

        bridge = importlib.import_module("code_intel.projects_bridge")
        monkeypatch.setattr(bridge, "active_project_path", lambda: path)

    def test_default_aus_fuellt_nichts(self, fake_catalog, monkeypatch, tmp_path):
        project = tmp_path / "proj"
        project.mkdir()
        self._bridge(monkeypatch, str(project))
        monkeypatch.delenv("CODE_INTEL_PROJECT_DEFAULT_PATH", raising=False)
        seen: dict = {}

        def capture(args):
            seen.update(args)
            return json.dumps({"status": "ok"})

        fake_catalog["code_alpha"]["handler"] = capture
        spec = self._spec(fake_catalog, monkeypatch)
        out = json.loads(spec["handler"]({"op": "alpha"}))
        assert out.get("status") == "error"
        assert seen == {}

    def test_default_an_nutzt_aktives_projekt(self, fake_catalog, monkeypatch, tmp_path):
        project = tmp_path / "proj"
        project.mkdir()
        self._bridge(monkeypatch, str(project))
        monkeypatch.setenv("CODE_INTEL_PROJECT_DEFAULT_PATH", "1")
        seen: dict = {}

        def capture(args):
            seen.update(args)
            return json.dumps({"status": "ok"})

        fake_catalog["code_alpha"]["handler"] = capture
        spec = self._spec(fake_catalog, monkeypatch)
        out = json.loads(spec["handler"]({"op": "alpha"}))
        assert out["status"] == "ok"
        assert seen["path"] == str(project)

    def test_expliziter_path_gewinnt(self, fake_catalog, monkeypatch, tmp_path):
        project = tmp_path / "proj"
        project.mkdir()
        self._bridge(monkeypatch, str(project))
        monkeypatch.setenv("CODE_INTEL_PROJECT_DEFAULT_PATH", "1")
        seen: dict = {}

        def capture(args):
            seen.update(args)
            return json.dumps({"status": "ok"})

        fake_catalog["code_alpha"]["handler"] = capture
        spec = self._spec(fake_catalog, monkeypatch)
        spec["handler"]({"op": "alpha", "path": "/x.py"})
        assert seen["path"] == "/x.py"

    def test_ops_ohne_path_param_unberuehrt(self, fake_catalog, monkeypatch, tmp_path):
        project = tmp_path / "proj"
        project.mkdir()
        self._bridge(monkeypatch, str(project))
        monkeypatch.setenv("CODE_INTEL_PROJECT_DEFAULT_PATH", "1")
        seen: dict = {}

        def capture(args):
            seen.update(args)
            return json.dumps({"status": "ok"})

        fake_catalog["code_beta"]["handler"] = capture
        spec = self._spec(fake_catalog, monkeypatch)
        spec["handler"]({"op": "beta", "query": "q"})
        assert "path" not in seen

    def test_helper_when_setting_aus_oder_bridge_fehlt(self, monkeypatch):
        import importlib

        monkeypatch.delenv("CODE_INTEL_PROJECT_DEFAULT_PATH", raising=False)
        assert ns._default_project_path() == ""
        monkeypatch.setenv("CODE_INTEL_PROJECT_DEFAULT_PATH", "1")
        bridge = importlib.import_module("code_intel.projects_bridge")

        def boom():
            raise RuntimeError("kaputt")

        monkeypatch.setattr(bridge, "active_project_path", boom)
        assert ns._default_project_path() == ""
