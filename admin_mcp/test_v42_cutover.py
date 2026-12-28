"""Offline tests for deployment, with no broker, credentials or live service."""
from contextlib import ExitStack
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

import gold_v42_control as g
from host_operation_spec import standalone_passkey


def paused():
    return dict(commit_sha=g.rt.PREVIOUS_ENTRY[0], manifest_sha256=g.rt.PREVIOUS_ENTRY[1],
                environment='demo', symbol='XAUTUSD', version=1, generation=3, paused=True)


class Cutover(unittest.TestCase):
    def test_separate_authorizations(self):
        args = dict(commit_sha=g.PROFILE.commit)
        for op in (g.DEPLOY,g.RESUME,g.ROLLBACK):
            self.assertTrue(standalone_passkey(op,args))
        self.assertFalse(standalone_passkey(g.SAVE,args))
        self.assertFalse(standalone_passkey(g.RESUME,dict(commit_sha=g.PREVIOUS.commit)))

    def test_approved_identity_moves_only_to_paused_target(self):
        old = paused()
        self.assertEqual(g.digest(old),g.ORIGINAL)
        g.preconditions(g.DEPLOY,g.PREVIOUS,old,True)
        with self.assertRaises(PermissionError):
            g.preconditions(g.DEPLOY,g.PREVIOUS,dict(old,generation=4),True)
        with self.assertRaises(PermissionError):
            g.transition(old,g.PROFILE,False)
        new = g.transition(old,g.PROFILE,True)
        self.assertTrue(new['paused'])
        self.assertEqual(new['generation'],4)
        self.assertEqual(new['commit_sha'],g.PROFILE.commit)
        g.preconditions(g.RESUME,g.PROFILE,new,False)
        active = g.transition(new,g.PROFILE,False)
        self.assertFalse(active['paused'])
        self.assertEqual(active['generation'],5)
        with self.assertRaises(PermissionError):
            g.transition(active,g.PREVIOUS,True)
        with self.assertRaises(PermissionError):
            g.preconditions(g.ROLLBACK,g.PROFILE,active,True)

    def test_reject_unresolved_or_mixed_journal(self):
        with sqlite3.connect(':memory:') as db:
            db.execute('CREATE TABLE demo_orders(client_id,ny_date,payload,state,acknowledgement,order_id)')
            p = dict(client_order_id='cg-1',size=4,product_id=181689,reduce_only=False)
            a = dict(client_id='cg-1',order_id=3,state='closed',filled=4,remaining=0)
            db.execute('INSERT INTO demo_orders VALUES(?,?,?,?,?,?)',
                       ('cg-1','2026-01-01',json.dumps(p),'closed',json.dumps(a),3))
            self.assertEqual(len(g.journal(db)),64)
            db.commit()  # Roll back each invalid update independently of the fixture.
            for sql in ("state='uncertain'", "order_id=9", "acknowledgement=NULL"):
                with self.assertRaises(PermissionError),db:
                    db.execute('UPDATE demo_orders SET '+sql)
                    g.journal(db)
            db.execute('CREATE TABLE v42_emergency_exits(owner_id,state)')
            db.execute("INSERT INTO v42_emergency_exits VALUES('cg-1','pending')")
            with self.assertRaises(PermissionError):
                g.journal(db)

    def test_wrong_target_and_missing_claim_denied(self):
        a = g.Standalone()
        with self.assertRaises(PermissionError):
            a.observe(g.binding(g.DEPLOY,*g.pair(g.PREVIOUS)))
        with self.assertRaises(PermissionError):
            a.apply(g.binding(g.DEPLOY,*g.pair(g.PROFILE)), state_digest='0'*64,
                    request_id='0'*64,fingerprint='1'*64)

    def simulate(self,action,fail_start=False,fail_flat=False):
        events=[]
        deploy=action==g.DEPLOY
        start = paused() if deploy else g.transition(paused(),g.PROFILE,True)
        gate=[start]
        origin=g.PREVIOUS if deploy else g.PROFILE
        current=[origin]
        old_env=b'old' if deploy else g.render(g.pair(g.PROFILE),False)
        state={'runtime':{'pid':'12','gate':g.digest(start),'config':g.sha(old_env)}}
        def move(previous,profile,paused=True):
            self.assertEqual(previous,gate[0])
            gate[0]=g.transition(previous,profile,paused)
            events.append(('gate',paused))
            return gate[0]
        def service(op,unit):
            self.assertEqual(unit,g.rt.UNIT)
            self.assertTrue(gate[0]['paused'])
            events.append(op)
        def switch(previous,target):
            self.assertEqual(current[0],previous)
            self.assertTrue(gate[0]['paused'])
            current[0]=target
            events.append('select')
        def wait(target,entry,enabled,*args):
            self.assertTrue(entry['paused'])
            self.assertEqual(target,current[0])
            self.assertEqual(enabled,action==g.RESUME)
            events.append('heartbeat')
            if fail_start: raise RuntimeError('missing heartbeat')
            return {'pid':'23'}
        def flat(*a,**kw):
            events.append('flat')
            if fail_flat:raise PermissionError('position changed')
        with tempfile.TemporaryDirectory() as d, ExitStack() as stack:
            lock=Path(d)/'lock'
            lock.touch()
            stack.enter_context(patch.object(g,'LOCK',lock))
            stack.enter_context(patch.object(g.rt,'service',return_value={'MainPID':'12'}))
            stack.enter_context(patch.object(g.rt,'active_profile',side_effect=lambda:current[0]))
            stack.enter_context(patch.object(g.rt,'inventory_matches',return_value=True))
            for name,fn in dict(get_gate=lambda:gate[0], bounded=lambda *a:old_env,
                    flock_writers=lambda st:['12'],owned=lambda path:path.stat(),ctl=service,
                    move_gate=move,stopped=lambda:events.append('inactive'),flat_recheck=flat,
                    replace_bytes=lambda path,old,data:events.append(data),switch_path=switch,
                    wait_running=wait,runtime=lambda *args:{'pid':'23'},
                    reporting=lambda *args:events.append('reporting') or True).items():
                stack.enter_context(patch.object(g,name,side_effect=fn))
            if fail_start or fail_flat:
                with self.assertRaises((RuntimeError,PermissionError)):
                    g.change_service(action,state)
                self.assertTrue(gate[0]['paused'])
                self.assertNotIn(('gate',False),events)
            else:
                g.change_service(action,state)
        return events

    def test_disabled_start_and_exclusive_switch(self):
        events=self.simulate(g.DEPLOY)
        self.assertLess(events.index('stop'),events.index('select'))
        self.assertLess(events.index('select'),events.index('start'))
        self.assertIn(g.render(g.pair(g.PROFILE),False),events)
        self.assertNotIn(('gate',False),events)

    def test_resume_waits_for_verified_heartbeat_and_reporting(self):
        events=self.simulate(g.RESUME)
        self.assertIn(g.render(g.pair(g.PROFILE),True),events)
        self.assertEqual(events[-2:],['reporting',('gate',False)])
        self.assertNotIn('select',events)

    def test_no_unpause_on_error(self):
        self.simulate(g.RESUME,fail_start=True)
        self.assertNotIn('start',self.simulate(g.DEPLOY,fail_flat=True))

    def test_rollback_is_submission_disabled(self):
        events=self.simulate(g.ROLLBACK)
        self.assertIn(g.render(g.pair(g.PREVIOUS),False),events)
        self.assertNotIn(('gate',False),events)
