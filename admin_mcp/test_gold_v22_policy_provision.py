"""Policy creation stays within the existing authorized provisioning operation."""
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock,patch
from gold_release_registry import V22_REVIEW_POLICY as P
import gold_operational_provision as provision


class V22PolicyProvisionTests(unittest.TestCase):
    def test_unchanged_legacy_provisioning_has_no_policy_effect(self):
        with patch.object(provision,'strategy_policy_state') as state:
            provision.provision_strategy_policy({},None);state.assert_not_called()

    def test_existing_policy_is_never_reinitialized(self):
        expected=dict(present=True,policy={'revision':12,'modes':{'fixture':'paused'}})
        with patch.object(provision,'strategy_policy_state',return_value=expected),patch.object(provision,'strategy_registry') as registry:
            provision.provision_strategy_policy(P,expected);registry.assert_not_called()

    def test_changed_plan_is_rejected_without_creation(self):
        with patch.object(provision,'strategy_policy_state',return_value={'present':True}),patch.object(provision,'strategy_registry') as registry:
            with self.assertRaises(PermissionError):provision.provision_strategy_policy(P,{'present':False})
            registry.assert_not_called()

    def test_apply_fences_before_any_policy_creation(self):
        # The existing console requirement is enforced before plan or effects.
        with patch.object(provision,'root_console',side_effect=PermissionError('console required')),patch.object(provision,'provision_strategy_policy') as create:
            with self.assertRaises(PermissionError):provision.apply('a'*40,1,'b'*64,'c'*64)
            create.assert_not_called()


if __name__=='__main__':unittest.main()
