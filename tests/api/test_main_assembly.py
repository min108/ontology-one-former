"""The frozen legacy contract is captured before the R1 route relocation."""

import ast
import hashlib
import json
import unittest
from pathlib import Path
from unittest.mock import patch

from backend import main

BASE = Path(__file__).resolve().parents[2]
CONTRACT = json.loads(Path(__file__).with_name("legacy_contract.json").read_text())


class AssemblyTests(unittest.TestCase):
    def test_legacy_route_set(self) -> None:
        actual = sorted(
            [method.upper(), path]
            for path, methods in main.app.openapi()["paths"].items()
            for method in methods
            if path.startswith("/api/") and not path.startswith("/api/v2/")
        )
        intranet_routes = [["GET", "/api/auth/oidc/start"], ["GET", "/api/auth/oidc/callback"], ["GET", "/api/ready"]]
        self.assertEqual(actual, sorted([*CONTRACT["routes"], *intranet_routes]))

    def test_no_inline_handlers_or_sql(self) -> None:
        tree = ast.parse((BASE / "backend/main.py").read_text())
        self.assertEqual(
            [node.name for node in ast.walk(tree) if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))],
            ["lifespan"],
        )
        self.assertFalse(
            any(
                isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "execute"
                for node in ast.walk(tree)
            )
        )

    def test_relocated_functions_are_ast_equivalent(self) -> None:
        from backend.api.v1 import core

        tree = ast.parse(Path(core.__file__).read_text())
        actual = {}
        for node in tree.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name in CONTRACT["functions"]:
                node.decorator_list = []
                for child in ast.walk(node):
                    if isinstance(child, ast.ImportFrom) and child.level:
                        child.level -= 2
                actual[node.name] = hashlib.sha256(ast.dump(node, include_attributes=False).encode()).hexdigest()
                self.assertIs(getattr(main, node.name), getattr(core, node.name))
        # Preserve every R1/R2 hash. R4 changes only asset discovery, kernel-backed
        # create/edit/restore, and the edit destination for derived relations.
        self.assertEqual(
            set(CONTRACT["r4_functions"]),
            {"entities", "_create_entity", "edit", "_restore_entity", "relation_work_entry"},
        )
        self.assertEqual(set(CONTRACT["r4a1_functions"]), {"_confirm_relation"})
        # These two older writes now register dependencies for a confirmed cross-scene reference.
        self.assertEqual(set(CONTRACT["r4b1_functions"]), {"_create_entity", "_confirm_relation"})
        # Both old catalog reads keep their response contracts and use the shared retrieval policy.
        self.assertEqual(set(CONTRACT["r4b2_functions"]), {"entities", "entity_facets"})
        # The legacy list, snapshots, detail and status writes recheck sensitive visibility.
        self.assertEqual(
            set(CONTRACT["r4bl_functions"]), {"entities", "versions", "entity_route", "detail", "_entity_action"}
        )
        # R12 applies sensitivity before catalog counts, relationship counts and per-page evidence.
        self.assertEqual(set(CONTRACT["r12_functions"]), {"catalog", "detail", "relations"})
        # Work reads, including aggregate counts, recheck the dossier and its original sources.
        # The original edit uses the row-locked work service within the caller's transaction.
        self.assertEqual(
            set(CONTRACT["r12_work_functions"]),
            {
                "entities",
                "entity_facets",
                "versions",
                "entity_route",
                "detail",
                "edit",
                "activity",
                "relations",
            },
        )
        self.assertEqual(set(CONTRACT["r12_capacity_functions"]), {"_create_entity", "detail"})
        # The signed scenario path can link its draft and its requirement atomically.
        self.assertEqual(set(CONTRACT["r12_scenario_functions"]), {"_create_entity"})
        # The original creation route shares the membership-scoped transaction and stale-target check.
        self.assertEqual(set(CONTRACT["r12_scoped_draft_functions"]), {"_create_entity"})
        # These original REST reads now project dictionary audit text and version reasons.
        self.assertEqual(set(CONTRACT["r12_dictionary_functions"]), {"versions", "detail", "activity"})
        self.assertEqual(
            actual,
            {
                **CONTRACT["functions"],
                **CONTRACT["r2_functions"],
                **CONTRACT["r4_functions"],
                **CONTRACT["r4a1_functions"],
                **CONTRACT["r4b1_functions"],
                **CONTRACT["r4b2_functions"],
                **CONTRACT["r4bl_functions"],
                **CONTRACT["r12_functions"],
                **CONTRACT["r12_work_functions"],
                **CONTRACT["r12_capacity_functions"],
                **CONTRACT["r12_dictionary_functions"],
                **CONTRACT["r12_scenario_functions"],
                **CONTRACT["r12_scoped_draft_functions"],
            },
        )

    def test_legacy_connection_patch_is_forwarded(self) -> None:
        from backend.api.v1 import core

        with patch.object(main, "connect", return_value="connection"):
            self.assertEqual(core.connect(), "connection")

    def test_connection_uses_original_factory(self) -> None:
        from backend import db
        from backend.api.v1 import core

        self.assertIs(main.connect, db.connect)
        with patch.object(main, "connect", return_value="normal") as factory:
            self.assertEqual(core.connect(), "normal")
            factory.assert_called_once_with()
