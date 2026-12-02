import copy
import unittest
from unittest.mock import patch
from btc_v2_research import demo_activation as a
from btc_v2_research.demo_account_binding import Binding

class AdaptiveAuthorizationTests(unittest.TestCase):
    def setUp(self):
        self.provider=a.AuthorizationProvider(revision="a"*40,account="11",clock=lambda:1001)
        self.snapshot=dict(binding=Binding("11","22","33"),
            sizing=dict(leverage=20,allocation="0.05",settlement="USD",quantity=16,entry_sizing_verified=True),
            identity=dict(account_identity_verified=True,parent_membership_verified=True,gold_main_isolation_verified=True))
        self.payload=dict(account="11",product_id=84,action="entry",event="event",fields={"size":16},entry_allocation="0.05")
    def allowed(self):
        with patch.object(self.provider,"active",return_value=True):
            return self.provider("entry",self.snapshot,dict(payload=self.payload,fingerprint=a.digest(self.payload)))
    def test_all_tiers(self):
        for tier in a.POLICY["allocation_tiers"]:
            self.snapshot["sizing"]["allocation"]=tier
            self.payload["entry_allocation"]=tier
            self.assertTrue(self.allowed())
    def test_unapproved_tier(self):
        self.snapshot["sizing"]["allocation"]="0.21";self.payload["entry_allocation"]="0.21"
        self.assertFalse(self.allowed())
    def test_quantity_and_allocation_binding(self):
        self.payload["fields"]["size"]=17
        self.assertFalse(self.allowed())
        self.payload["fields"]["size"]=16;self.payload["entry_allocation"]="0.10"
        self.assertFalse(self.allowed())
    def test_unverified_sizing(self):
        self.snapshot["sizing"]["entry_sizing_verified"]=False
        self.assertFalse(self.allowed())
    def test_old_policy_and_revision_rejected(self):
        request=a.review_request(revision="a"*40,account="11",evidence={k:"b"*64 for k in a.GATES},now=1000)
        a.validate_request(request,revision="a"*40,account="11",now=1001)
        old=copy.deepcopy(request)
        old["policy"].pop("allocation_tiers");old["policy"].pop("entry_policy");old["policy"]["allocation"]="0.20"
        with self.assertRaises(ValueError):a.validate_request(old,revision="a"*40,account="11",now=1001)
        with self.assertRaises(ValueError):a.validate_request(request,revision="c"*40,account="11",now=1001)
    def test_review_does_not_alias_global_policy(self):
        request=a.review_request(revision="a"*40,account="11",evidence={k:"b"*64 for k in a.GATES},now=1000)
        request["policy"]["allocation_tiers"].append("1.00")
        self.assertNotIn("1.00",a.POLICY["allocation_tiers"])
