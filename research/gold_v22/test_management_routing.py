"""Offline routing of exact V2.1 MarkController.cycle with mocked boundaries.
Does not execute or validate adaptive SL/TP algorithms or broker writes.
"""
import ast
import hashlib
import os
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

# Pin the exact adaptive-SL candidate controller; verify routing independently.
BLOB = 'a56a5e402f5003e82394d80f5c0016e88e3311ba'
DEFAULT = Path(__file__).resolve().parents[2] / 'releases/gold-v22/source/recover_trading/gold_v2_mark_controller.py' if len(Path(__file__).resolve().parents) > 2 else Path('gold_v2_mark_controller.py')
SOURCE = 'corroborated_production_mark'


def load_cycle(ns):
    path = Path(os.environ.get('GOLD_V21_MARK_CONTROLLER_FILE', str(DEFAULT)))
    data = path.read_bytes().replace(b'\r\n',b'\n')
    digest = hashlib.sha1(b'blob ' + str(len(data)).encode() + b'\0' + data).hexdigest()
    if digest != BLOB:
        raise AssertionError('mark controller blob mismatch')
    tree = ast.parse(data)
    cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == 'MarkController')
    method = next(n for n in cls.body if isinstance(n, ast.FunctionDef) and n.name == 'cycle')
    exec(compile(ast.Module(body=[method], type_ignores=[]), str(path), 'exec'), ns)
    return ns['cycle']


class ManagementRouting(unittest.TestCase):
    def setUp(self):
        self.seed = {'signal_provenance': {'signal_source': SOURCE, 'entry_family': 'mark_trend_pullback'}, 'signal_boundary': 300}
        self.outstanding = Mock(return_value=[('id', self.seed)])
        self.report = Mock(return_value={'status': 'observed'})
        self.manage = Mock(return_value={'status': 'management_fixture'})
        self.entry = Mock(return_value={'status': 'entry_fixture'})
        self.controller = SimpleNamespace(enabled=True, episodes=object(), clock=lambda: 600, manage_cycle=self.manage, entry_cycle=self.entry)
        self.cycle = load_cycle({'outstanding': self.outstanding, 'management_report': self.report, 'MARK_SOURCE': SOURCE, 'status': lambda name, **kwargs: {'status': name, **kwargs}})

    def test_open_episode_ignores_entry_reference(self):
        for reference in (None, {'strategy_policy': {'mode': 'paused'}}, {'analytics': {'severity': 'warning'}}, {'analytics': None}):
            self.manage.reset_mock()
            self.entry.reset_mock()
            self.assertEqual(self.cycle(self.controller, reference)['status'], 'management_fixture')
            self.manage.assert_called_once_with(self.report.return_value, (), self.seed)
            self.entry.assert_not_called()

    def test_unusable_data_still_routes_management(self):
        self.report.return_value = {'status': 'data_unusable', 'data_quality': 'stale'}
        self.manage.return_value = {'status': 'market_data_unavailable'}
        self.assertEqual(self.cycle(self.controller, None)['management_data_quality'], 'stale')
        self.manage.assert_called_once()
        self.entry.assert_not_called()

    def test_range_warning_preserved_on_management_result(self):
        self.report.return_value = {'status': 'observed', 'data_quality': 'extreme_range_unverified', 'management_scope': 'tighten_stop_only'}
        self.manage.return_value = {'status': 'holding'}
        self.assertEqual(self.cycle(self.controller, None), {'status': 'holding', 'management_data_quality': 'extreme_range_unverified'})
        self.manage.assert_called_once_with(self.report.return_value, (), self.seed)
        self.entry.assert_not_called()

    def test_multiple_episodes_not_dispatched(self):
        self.outstanding.return_value *= 2
        self.assertEqual(self.cycle(self.controller, None)['status'], 'multiple_unresolved_episodes')
        self.manage.assert_not_called()
        self.entry.assert_not_called()

    def test_wrong_source_not_dispatched(self):
        self.seed['signal_provenance']['signal_source'] = 'unknown'
        self.assertEqual(self.cycle(self.controller, None)['status'], 'wrong_episode_source')
        self.manage.assert_not_called()
        self.entry.assert_not_called()

    def test_flat_routes_entry_only(self):
        self.outstanding.return_value = []
        self.assertEqual(self.cycle(self.controller, {}, ref_ticker='fixture', reference_pid=42)['status'], 'entry_fixture')
        self.entry.assert_called_once_with({}, ref_ticker='fixture', reference_pid=42)
        self.manage.assert_not_called()

    def test_global_disabled_unchanged(self):
        self.controller.enabled = False
        self.assertEqual(self.cycle(self.controller, None)['status'], 'disabled')
        self.manage.assert_not_called()
        self.entry.assert_not_called()


if __name__ == '__main__': unittest.main()
