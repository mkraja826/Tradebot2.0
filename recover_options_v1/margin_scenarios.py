"""Synthetic collateral stress accounting, never an exchange margin estimator.

Per-leg margin inputs are explicitly invented test assumptions. The exchange
may apply offsets, floors and risk matrices unavailable to this model.
"""
import argparse, dataclasses, json, unittest
from demo_broker import BrokerError, number
from strategies import Leg, metrics, candidates
from unified_simulation import fixture, STRATEGIES, NOW

def stress(legs,filled,per_contract_margin,equity,reserved,commission,vol_factor=1,collateral_change=0):
    if not legs or len(legs)!=len(filled) or len(legs)!=len(per_contract_margin):raise BrokerError('shape mismatch')
    if any(type(q) is not int or not 0<=q<=abs(l.qty) for q,l in zip(filled,legs)):raise BrokerError('invalid partial fill')
    values=[number(x) for x in (equity,reserved,commission,vol_factor,collateral_change)]
    eq,res,fee,vol,change=values
    if min(eq,res,fee)<0 or vol<=0:raise BrokerError('invalid collateral assumptions')
    margins=[number(m) for m in per_contract_margin]
    if any(m<0 for m in margins):raise BrokerError('negative margin assumption')
    assumed=sum((q*m*vol for q,m in zip(filled,margins)),number(0))
    headroom=eq+change-res-fee-assumed
    active=[dataclasses.replace(l,qty=q if l.qty>0 else -q) for l,q in zip(legs,filled) if q]
    payoff=metrics(active,float(fee)) if active else None
    return dict(synthetic=True,execution_enabled=False,exchange_margin_verified=False,
        theoretical_expiry_loss_is_margin=False,margin_model='explicit_synthetic_per_contract_stress',
        assumed_initial_margin=str(assumed),headroom=str(headroom),collateral_sufficient=headroom>=0,
        theoretical_expiry_max_loss=payoff['max_loss'] if payoff else 0,
        incomplete_bundle=any(q!=abs(l.qty) for q,l in zip(filled,legs)),
        incomplete_unlimited_expiry_loss=payoff['unlimited_loss'] if payoff else False)

def coverage():
    results=[]
    for asset in ('BTC','ETH'):
        rows,_=fixture(asset)
        for c in candidates(rows,NOW):
            legs=[Leg(**l) for l in c['legs']];full=[abs(l.qty) for l in legs]
            for name,qs,vol,change in [('complete',full,1,0),('partial',[1]+[0]*(len(legs)-1),1,0),
                                      ('volatility',full,3,0),('collateral_loss',full,1,-1000)]:
                r=stress(legs,qs,[10]*len(legs),100,10,1,vol,change)
                results.append(dict(asset=asset,strategy=c['strategy'],scenario=name,**r))
    return dict(scenarios=len(results),strategies=sorted({r['strategy'] for r in results}),results=results,
                exchange_margin_verified=False,execution_enabled=False)

class Tests(unittest.TestCase):
    def setUp(self):self.legs=[Leg('C',100,1,5),Leg('C',110,-1,2)]
    def call(self,**kw):
        a=dict(legs=self.legs,filled=[1,1],per_contract_margin=[10,20],equity=100,reserved=5,commission=1)
        a.update(kw);return stress(**a)
    def test_collateral(self):self.assertEqual(self.call()['headroom'],'64')
    def test_reserved_not_available_double_count(self):
        self.assertEqual(self.call(equity=100,reserved=0)['headroom'],'69')
    def test_volatility(self):self.assertEqual(self.call(vol_factor=2)['headroom'],'34')
    def test_fee(self):self.assertEqual(self.call(commission=2)['headroom'],'63')
    def test_collateral_change(self):self.assertFalse(self.call(collateral_change=-100)['collateral_sufficient'])
    def test_partial(self):self.assertTrue(self.call(filled=[1,0])['incomplete_bundle'])
    def test_incomplete_short(self):self.assertTrue(self.call(filled=[0,1])['incomplete_unlimited_expiry_loss'])
    def test_loss_not_margin(self):
        r=self.call();self.assertFalse(r['theoretical_expiry_loss_is_margin']);self.assertNotEqual(float(r['assumed_initial_margin']),r['theoretical_expiry_max_loss'])
    def test_invalid(self):
        for kw in (dict(filled=[2,1]),dict(vol_factor=0),dict(equity='NaN'),dict(per_contract_margin=[-1,1])):
            with self.assertRaises(BrokerError):self.call(**kw)
    def test_all_strategies(self):
        r=coverage();self.assertEqual(set(r['strategies']),STRATEGIES);self.assertEqual(r['scenarios'],64)
        self.assertFalse(r['exchange_margin_verified'])

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--self-test',action='store_true');p.add_argument('--run',action='store_true');a=p.parse_args()
    if a.self_test:raise SystemExit(not unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests)).wasSuccessful())
    if not a.run:p.error('offline scenarios only')
    print(json.dumps(coverage(),allow_nan=False))
