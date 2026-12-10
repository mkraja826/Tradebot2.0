"""Offline fixed service inventory tests."""
import copy
import hashlib
import unittest
from unittest.mock import patch
import consolidated_service_inventory as inv


class ServiceInventoryTests(unittest.TestCase):
    def observed(self):
        raw=b"fixture unit"
        with patch.object(inv,"_file_digest",return_value=hashlib.sha256(raw).hexdigest()), \
             patch.object(inv,"_dropins",side_effect=lambda _:{}):
            return inv.inspect({("systemd/"+name):raw for name in inv.PACKAGED})

    def test_fixed_inventory_and_preserve_external(self):
        report=self.observed()
        self.assertEqual(len(report["units"]),12)
        self.assertFalse(report["deployment_authorized"])
        for row in report["units"]:
            if row["unit"] in inv.EXTERNAL:
                self.assertIsNone(row["candidate_matches"])
                self.assertEqual(row["scope"],"preserve_external")
            else:
                self.assertTrue(row["candidate_matches"])

    def test_external_override_change_detected(self):
        prior=self.observed()
        current=copy.deepcopy(prior)
        current["units"][0]["dropins"]["fixture.conf"]="f"*64
        result=inv.compare_baseline(current,prior)
        self.assertFalse(result["unchanged"])
        self.assertEqual(result["changed_units"],[inv.EXTERNAL[0]])

    def test_unavailable_never_matches(self):
        prior=self.observed()
        with patch.object(inv,"_file_digest",side_effect=PermissionError), \
             patch.object(inv,"_dropins") as drops:
            current=inv.inspect()
        drops.assert_not_called()
        result=inv.compare_baseline(current,prior)
        self.assertFalse(result["unchanged"])
        self.assertEqual(len(result["unavailable_units"]),12)

    def test_incomplete_baseline_rejected(self):
        prior=self.observed()
        current=copy.deepcopy(prior)
        current["units"].pop()
        with self.assertRaises(ValueError):
            inv.compare_baseline(current,prior)

    def test_identical_baseline_is_not_authorization(self):
        prior=self.observed()
        result=inv.compare_baseline(prior,copy.deepcopy(prior))
        self.assertTrue(result["unchanged"])
        self.assertFalse(result["deployment_authorized"])


if __name__=="__main__":
    unittest.main()
