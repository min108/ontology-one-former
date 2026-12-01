"""Binding conditions on an assisted draft stay attributable to a complete source passage."""

import unittest

from backend.domains.source_claims import unsupported_obligations


class SourceObligations(unittest.TestCase):
    def test_added_workflow_and_lost_conditions_do_not_become_policy(self) -> None:
        source = ["编号不符时，退回经办人核对。但原件角标模糊时可先向库房核实。"]
        self.assertTrue(unsupported_obligations("退回经办人核对。", source))
        self.assertTrue(unsupported_obligations("编号不符时，退回经办人核对。", source))
        self.assertEqual(unsupported_obligations(source[0], source), [])
        self.assertTrue(unsupported_obligations("核实后必须上报主管并重新签字。", source))
        self.assertTrue(unsupported_obligations("是否已经登记，必须上报主管。", source))
        self.assertEqual(unsupported_obligations("请核实是否上报主管。", source), [])
