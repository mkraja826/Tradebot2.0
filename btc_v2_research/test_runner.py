import unittest
from types import SimpleNamespace
from unittest.mock import Mock
from btc_v2_research.runner import cycle, MIN_FREE

class RunnerTests(unittest.TestCase):
    def test_disk_pressure(self):
        store, collect = Mock(), Mock()
        result=cycle(store,".",collect,lambda p:SimpleNamespace(free=MIN_FREE-1))
        self.assertEqual(result["status"],"disk_pressure")
        collect.assert_not_called()
        store.append.assert_not_called()
    def test_complete(self):
        store=Mock()
        report={"recent_count":5,"expected_count":5}
        result=cycle(store,".",lambda:report,lambda p:SimpleNamespace(free=MIN_FREE))
        self.assertEqual(result["status"],"complete")
        store.append.assert_called_once_with(report)
    def test_degraded(self):
        result=cycle(Mock(),".",lambda:{"recent_count":2,"expected_count":5},lambda p:SimpleNamespace(free=MIN_FREE))
        self.assertEqual(result["status"],"degraded")
    def test_storage_failure(self):
        store=Mock()
        store.append.side_effect=OSError()
        result=cycle(store,".",lambda:{},lambda p:SimpleNamespace(free=MIN_FREE))
        self.assertEqual(result["status"],"failed")
