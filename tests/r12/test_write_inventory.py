import json
import unittest
from unittest.mock import patch

from backend.agent_service import app as agent
from backend.api.v2.routes import registry
from backend.capabilities.context import CapabilityContext
from backend.capabilities.registry import READ_EFFECTS
from backend.core.errors import ApiError
from backend.main import app
from scripts.checks import write_inventory
from tests.security.test_permissions import principal


class WriteInventory(unittest.TestCase):
    def test_every_entry_has_a_reviewed_owner_and_live_guard(self) -> None:
        found = write_inventory.entries(app, agent, registry.entries)
        groups = json.loads(write_inventory.RECEIPT.read_text())
        self.assertEqual(write_inventory.check(found, groups), [])
        self.assertTrue(write_inventory.check([*found, "api POST /api/new-alias backend.unreviewed.write"], groups))
        self.assertTrue(write_inventory.check(found[1:], groups))

    def test_each_business_capability_stops_readonly_before_validation_or_side_effects(self) -> None:
        with patch("backend.capabilities.registry.store.append_audit"):
            for name, item in registry.entries.items():
                if item.effect in READ_EFFECTS:
                    continue
                with self.subTest(capability=name), self.assertRaises(ApiError) as caught:
                    registry.invoke(
                        name, CapabilityContext(principal(readonly=True), permissions=frozenset(item.permissions)), {}
                    )
                self.assertEqual(caught.exception.code, "PERMISSION_DENIED")
