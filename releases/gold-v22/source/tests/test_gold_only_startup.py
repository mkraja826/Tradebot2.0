import unittest
from unittest.mock import Mock, patch
from recover_trading.gold_v2_runtime import config, verify_start

class GoldOnlyStartupTests(unittest.TestCase):
    def fixture(self):
        return {"RECOVER_GOLD_V2_ACCOUNT":"123","RECOVER_BTC_ACCOUNT":"456",
                "RECOVER_MAIN_ACCOUNT":"789","RECOVER_GOLD_DEMO_KEY":"synthetic-gold",
                "RECOVER_GOLD_DEMO_SECRET":"synthetic-test","RECOVER_GOLD_V2_ALLOCATION":"0.1"}

    def test_retired_credentials_not_required(self):
        result=config(self.fixture())
        self.assertEqual(result[:3],("123","456","789"))
        self.assertEqual(len(result),6)

    def test_excluded_account_ids_still_required_and_distinct(self):
        for key in ("RECOVER_BTC_ACCOUNT","RECOVER_MAIN_ACCOUNT"):
            for value in ("","123"):
                with self.subTest(key=key,value=value),self.assertRaises(ValueError):
                    config({**self.fixture(),key:value})

    def test_startup_only_checks_gold_broker(self):
        gold=Mock()
        with patch("recover_trading.gold_v2_runtime.verify_account") as verify, patch("recover_trading.gold_v2_runtime.account_snapshot",return_value={"position_state":"flat","bracket_state":"no_orders_observed"}) as snapshot, patch("recover_trading.gold_v2_runtime.outstanding",return_value=[]):
            result=verify_start(gold,"123","456","789",Mock())
        verify.assert_called_once_with(gold,"123")
        snapshot.assert_called_once_with(gold,"123")
        self.assertEqual(result["execution_effect"],"none")

    def test_unowned_orders_rejected(self):
        with patch("recover_trading.gold_v2_runtime.verify_account"),patch("recover_trading.gold_v2_runtime.account_snapshot",return_value={"position_state":"flat","bracket_state":"orders_present"}),patch("recover_trading.gold_v2_runtime.outstanding",return_value=[]):
            with self.assertRaisesRegex(ValueError,"legacy_or_unowned_position"):
                verify_start(Mock(),"123","456","789",Mock())

    def test_wrong_episode_owner_rejected(self):
        with patch("recover_trading.gold_v2_runtime.verify_account"),patch("recover_trading.gold_v2_runtime.account_snapshot",return_value={"position_state":"flat","bracket_state":"no_orders_observed"}),patch("recover_trading.gold_v2_runtime.outstanding",return_value=[("fixture",{"account_id":"456"})]):
            with self.assertRaisesRegex(ValueError,"episode_account_or_count_unverified"):
                verify_start(Mock(),"123","456","789",Mock())
