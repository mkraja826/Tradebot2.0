"""Recovery state matrix fixtures. No live directories or authorization."""
import unittest
from consolidated_recovery_layout import recovery_action
S="a"*40
T="b"*40

class RecoveryLayoutTests(unittest.TestCase):
    def test_before_first_rename(self):
        self.assertEqual(recovery_action(S,S,T,"source","absent","absent"),"source_already_restored")
    def test_after_first_rename_before_target_install(self):
        self.assertEqual(recovery_action(S,S,T,"absent","source","absent"),"restore_prior")
    def test_after_install_before_or_after_selection(self):
        for selected in (S,T):
            self.assertEqual(recovery_action(selected,S,T,"target","source","absent"),"retain_target_then_restore")
    def test_after_failed_target_rename(self):
        for selected in (S,T):
            self.assertEqual(recovery_action(selected,S,T,"absent","source","target"),"restore_prior")
    def test_after_source_restore_before_or_after_pointer_change(self):
        for selected in (S,T):
            self.assertEqual(recovery_action(selected,S,T,"source","absent","target"),"source_already_restored")
    def test_unknown_and_conflicting_layouts_denied(self):
        for layout in (("unknown","source","absent"),("target","absent","absent"),
                       ("source","source","absent"),("target","source","target"),
                       ("absent","absent","target"),("absent","target","absent")):
            with self.assertRaises(PermissionError):
                recovery_action(S,S,T,*layout)
    def test_target_selected_without_retained_target_denied(self):
        for layout in (("absent","source","absent"),("source","absent","absent")):
            with self.assertRaises(PermissionError):recovery_action(T,S,T,*layout)
    def test_unrelated_pointer_denied(self):
        with self.assertRaises(PermissionError):recovery_action("c"*40,S,T,"source","absent","absent")
