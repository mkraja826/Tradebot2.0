"""Reporting-only tests for the Gold flat-history diagnostic candidate."""
import copy
import json
import unittest
from datetime import datetime, timezone
from gold_flat_history_reporting import project_trade_epoch
from gold_reporting_snapshot import validate

B = 3600000

def row(boundary, status="flat_attribution_unverified", qty=2):
    cid = str(boundary)
    seed = dict(client_id=cid, symbol="XAUTUSD", account_id="123", flat_verified=True,
                flat_observed_at=boundary+1, signal_boundary=boundary,
                product_id=42, side="sell", size=qty or 2)
    result = dict(symbol="XAUTUSD", execution_effect="none", status=status, size=0)
    if status == "closed":
        result["fill_ids"] = ["closed-entry","closed-exit"]
    else:
        result.update(historical_status="unattributed_fill", attribution_verified=False,
                      current_exposure="verified_flat")
    receipt = dict(client_order_id=cid,user_id=123,product_id=42,side="sell",
                   reduce_only=False,id=9,state="closed" if qty else "cancelled",
                   size=seed["size"],unfilled_size=0 if qty else seed["size"])
    fills = [dict(id=1,order_id=9,product_id=42,side="sell",size=qty,
                  created_at=datetime.fromtimestamp(boundary+2,timezone.utc).isoformat())] if qty else []
    evidence = dict(complete=True,receipt=receipt,fills=fills,
                    snapshot=dict(symbol="XAUTUSD",positions=[],active_orders=[],
                                  active_orders_complete=True,observed=boundary+3))
    return [cid,seed,result,evidence]

def project(*rows, start=B):
    return project_trade_epoch([(cid,json.dumps(seed),json.dumps(result),json.dumps(ev))
                               for cid,seed,result,ev in rows],start_utc=start,account_id="123")

class FlatHistoryReportingTests(unittest.TestCase):
    def test_verified_entry_numbering_does_not_claim_pnl(self):
        p=project(row(B),row(B+300,"closed"))
        self.assertTrue(p["numbering_complete"])
        self.assertEqual(p["numbered_trade_count"],2)
        self.assertEqual([e["trade_number"] for e in p["episodes"]],[1,2])
        self.assertFalse(p["episodes"][0]["pnl_attribution_verified"])
        self.assertEqual(p["current_attribution_warning_count"],1)
        self.assertEqual(p["current_unresolved_outcome_count"],0)
    def test_historical_warning_separately_reported(self):
        p=project(row(B),row(B+300,"closed"),start=B+300)
        self.assertEqual(p["historical_attribution_warning_count"],1)
        self.assertEqual(p["historical_unresolved_count"],0)
        self.assertEqual(p["numbered_trade_count"],1)
    def test_verified_zero_entry_does_not_create_trade(self):
        p=project(row(B,qty=0),row(B+300,"closed"))
        self.assertEqual([e["trade_number"] for e in p["episodes"]],[None,1])
    def test_missing_or_conflicting_proof_does_not_number(self):
        for variant in ("incomplete","wrong_account","wrong_product","duplicate_fill","wrong_qty","active_order","wrong_receipt","open_position","wrong_marker"):
            with self.subTest(variant=variant):
                x=row(B)
                e=x[3]
                if variant=="incomplete": e["complete"]=False
                if variant=="wrong_account": e["receipt"]["user_id"]=456
                if variant=="wrong_product": e["fills"][0]["product_id"]=43
                if variant=="duplicate_fill": e["fills"].append(copy.deepcopy(e["fills"][0]))
                if variant=="wrong_qty": e["fills"][0]["size"]=1
                if variant=="active_order": e["snapshot"]["active_orders"]=[{"id":10}]
                if variant=="wrong_receipt": e["receipt"]["client_order_id"]="other"
                if variant=="open_position": e["snapshot"]["positions"]=[{"size":-2}]
                if variant=="wrong_marker": x[2]["attribution_verified"]=True
                p=project(x,row(B+300,"closed"))
                self.assertFalse(p["numbering_complete"])
                self.assertEqual(p["numbered_trade_count"],0)
                self.assertEqual(p["current_unresolved_outcome_count"],1)
    def test_legacy_three_column_row_still_supported(self):
        cid,seed,result,_=row(B,"closed")
        p=project_trade_epoch([(cid,json.dumps(seed),json.dumps(result))],start_utc=B,account_id="123")
        self.assertEqual(p["numbered_trade_count"],1)

    def test_missing_evidence_preserves_unresolved_state(self):
        cid,seed,result,_=row(B)
        p=project_trade_epoch([(cid,json.dumps(seed),json.dumps(result))],start_utc=B,account_id="123")
        self.assertFalse(p["numbering_complete"])
        self.assertEqual(p["current_unresolved_outcome_count"],1)

    def test_public_warning_schema_cannot_claim_pnl_or_hide_warning(self):
        p=project(row(B),row(B+300,"closed"))
        p.update(version=1,environment="demo",commit_sha="a"*40,manifest_sha256="b"*64,
                 reporting_digest="c"*64,generated=B+600,next_trade_number=3,
                 session_pnl=None,pnl_basis="attribution_warning_unverified")
        for i,e in enumerate(p["episodes"]):
            del e["client_id"]
            e["trade_ref"]=str(i+1)*64
        self.assertEqual(validate(p,B+600),p)
        for variant in ("pnl","basis","marker","count","unknown_field"):
            with self.subTest(variant=variant):
                bad=copy.deepcopy(p)
                if variant=="pnl":bad["session_pnl"]="10"
                if variant=="basis":bad["pnl_basis"]="use_existing_trade_accounting"
                if variant=="marker":bad["episodes"][0]["pnl_attribution_verified"]=True
                if variant=="count":bad["current_attribution_warning_count"]=0
                if variant=="unknown_field":bad["extra"]=True
                with self.assertRaises(ValueError):validate(bad,B+600)
