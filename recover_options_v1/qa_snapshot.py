"""Unprivileged, network-free Options readiness snapshot and dashboard page.

Reads only sanitized reports supplied through systemd credentials. Missing or
stale evidence stays unknown. Never imports the broker or constructs orders.
"""
import argparse, html, json, math, os, pathlib, tempfile, time, unittest
from operational_readiness import read

ALIASES=('monitor','research','performance','forward','regime','calibration','isolation','margin_ws')

def finite(v):return type(v) in (int,float) and math.isfinite(v)

def ws_evidence(doc,now):
    stamp=doc.get('observed_at')
    if not finite(stamp) or not 0<=now-stamp<=86400:return False
    if doc.get('account_suffix')!='4574' or doc.get('execution_enabled') is not False or doc.get('authenticated') is not True or doc.get('subscription_acknowledged') is not True or doc.get('margin_mode_verified') is not True:return False
    obs=doc.get('observations')
    if not isinstance(obs,list) or len(obs)!=2 or any(not isinstance(r,dict) for r in obs):return False
    if {r.get('index') for r in obs}!={'.DEETHUSD','.DEXBTUSD'}:return False
    return all(r.get('arithmetic_consistent') is True and r.get('execution_enabled') is False and finite(r.get('observed_at')) and abs(r['observed_at']-stamp)<=30 for r in obs)

def build(reports,now):
    m=reports.get('monitor',{});stamp=m.get('observed_at')
    fresh=finite(stamp) and 0<=now-stamp<=1800
    healthy=fresh and m.get('execution_enabled') is False and m.get('diagnostic_ready') is True
    margin=m.get('margin_diagnostics') or {}
    rest_mode=margin.get('explicit_margin_mode') if healthy and margin.get('margin_mode_verified') is True else None
    ws=reports.get('margin_ws',{})
    ws_ok=healthy and ws_evidence(ws,now)
    conflict=bool(ws_ok and rest_mode and rest_mode!='portfolio')
    selected_mode=None if conflict else rest_mode or ('portfolio' if ws_ok else None)
    verified_mode=bool(selected_mode)
    mode_source='authenticated_rest' if rest_mode and not conflict else 'authenticated_ws_flat_observation' if ws_ok and not conflict else None
    iso=reports.get('isolation',{});istamp=iso.get('observed_at');accounts=iso.get('accounts',{})
    identity_verified=(finite(istamp) and 0<=now-istamp<=86400 and iso.get('distinct_keys') is True and
        iso.get('distinct_configured_accounts') is True and set(accounts)=={'BTC','GOLD','OPTIONS'} and
        all(v.get('verified') is True for v in accounts.values()))
    matrix={
        'B1':dict(status='PARTIAL' if verified_mode else 'BLOCKED',evidence=mode_source if verified_mode else 'margin_mode_conflict' if conflict else 'margin_mode_not_verified',remaining='account-specific initial/maintenance/liquidation requirements'),
        'B2':dict(status='PARTIAL',evidence='synthetic_collateral_stress_coverage',remaining='exchange incremental margin for each bundle and intermediate state'),
        'B3':dict(status='PARTIAL',evidence='IOC_no_liquidity_incident_identified',remaining='separately authorized demo closing validation'),
        'B4':dict(status='PARTIAL',evidence='REST_depth_and_WS_sequence_checksum_validation',remaining='fresh continuous demo books; independent Greek/IV and fee conventions'),
        'B5':dict(status='PARTIAL',evidence='hash-linked_simulation_recovery_and_failure_injection',remaining='real active multi-leg restart commissioning'),
        'B6':dict(status='PARTIAL',evidence='three_authenticated_distinct_accounts' if identity_verified else 'mapping_evidence_missing_or_stale',remaining='privileged monitor remains root; dedicated execution identity not commissioned'),
        'B7':dict(status='PARTIAL' if healthy else 'BLOCKED',evidence='read_only_monitor_healthy' if healthy else 'monitor_unavailable_or_stale',remaining='authorized autonomous supervisor commissioning'),
    }
    analytics={}
    for name in ('research','performance','forward','regime','calibration'):
        r=reports.get(name,{});t=next((r[k] for k in ('completed_at','observed_at','generated_at','generated') if finite(r.get(k))),None)
        source=r.get('overall') if name in ('performance','forward') and isinstance(r.get('overall'),dict) else r
        values={k:source[k] for k in ('evaluated','observations','settled','pending','overdue','calibrated') if finite(source.get(k)) or type(source.get(k)) is bool}
        analytics[name]=dict(available=bool(r) and r.get('execution_enabled') is False,observed_at=t,
            age_seconds=now-t if t is not None else None,values=values,
            status=r.get('status') if isinstance(r.get('status'),str) and len(r['status'])<100 else None,
            actual_trading_profitability=False,source='shared_forward_journal_performance_export' if name in ('forward','performance') else name)
    balance=m.get('available_usd');balance=balance if isinstance(balance,str) and len(balance)<40 and all(x in '0123456789.-' for x in balance) else None
    return dict(mode='sanitized_read_only_options_QA',observed_at=now,monitor_observed_at=stamp if finite(stamp) else None,
        monitor_fresh=fresh,diagnostic_ready=bool(healthy),execution_enabled=False,autonomous_ready=False,
        account_suffix='4574',available_usd=balance if fresh else None,
        positions=m.get('positions') if fresh and type(m.get('positions')) is int else None,
        pending_orders=m.get('pending_orders') if fresh and type(m.get('pending_orders')) is int else None,
        explicit_margin_mode=selected_mode,margin_mode_source=mode_source,
        margin_ws_observed_at=ws.get('observed_at') if ws_ok else None,margin_ws_max_age_seconds=86400,
        actual_multi_leg_margin_verified=False,
        account_mapping_verified=bool(identity_verified),blockers=matrix,analytics=analytics,
        trading_controls_available=False,unknown_positions_automatically_adopted=False)

def dashboard(doc):
    esc=lambda s:html.escape(str(s))
    rows=''.join('<tr><td>'+esc(k)+'</td><td>'+esc(v['status'])+'</td><td>'+esc(v['remaining'])+'</td></tr>' for k,v in doc['blockers'].items())
    reports=''.join('<li>'+esc(k)+': '+('available' if v['available'] else 'unknown')+'; observation age '+esc(v['age_seconds'])+' seconds</li>' for k,v in doc['analytics'].items())
    return '''<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta http-equiv="refresh" content="60"><title>Options commissioning QA</title>
<style>body{font:16px system-ui;background:#101722;color:#eef3fc;margin:0;padding:32px;max-width:1100px}h1{font-size:28px}.cards{display:flex;flex-wrap:wrap;gap:16px}.card{background:#1b2737;border:1px solid #33465e;padding:20px;border-radius:12px;min-width:180px}strong{display:block;font-size:26px;margin-top:8px}.warning{color:#ffce81}table{border-collapse:collapse;width:100%;margin-top:24px}td,th{text-align:left;border-bottom:1px solid #33465e;padding:14px}p,li{line-height:1.6;color:#c0cdde}a{color:#98caff}</style>
<h1>Options commissioning QA</h1><p class="warning">Order transmission disabled · Autonomous execution not ready</p><p>Account …4574. Sanitized evidence snapshots refresh every 60 seconds. These are not live market quotes.</p>
<div class="cards"><div class="card">Account monitor<strong>'''+('Healthy' if doc['diagnostic_ready'] else 'Review required')+'''</strong></div><div class="card">Positions<strong>'''+esc(doc['positions'] if doc['positions'] is not None else 'Unknown')+'''</strong></div><div class="card">Pending orders<strong>'''+esc(doc['pending_orders'] if doc['pending_orders'] is not None else 'Unknown')+'''</strong></div><div class="card">Margin mode<strong>'''+esc(doc['explicit_margin_mode'] or 'Unverified')+'''</strong></div></div>
<table><thead><tr><th>Blocker</th><th>Status</th><th>Remaining requirement</th></tr></thead><tbody>'''+rows+'''</tbody></table><p>Offline tests and synthetic analytics do not establish exchange execution reliability or profitability.</p><ul>'''+reports+'''</ul><p><a href="latest.json">Read the sanitized JSON receipt</a></p></html>'''

def publish(path,data):
    p=pathlib.Path(path);raw=data.encode()
    if len(raw)>65536:raise ValueError('QA snapshot too large')
    fd,tmp=tempfile.mkstemp(prefix='.qa-',dir=p.parent)
    try:
        with os.fdopen(fd,'wb') as f:
            os.chmod(tmp,0o640);f.write(raw);f.flush();os.fsync(f.fileno())
        os.replace(tmp,p)
        if hasattr(os,'O_DIRECTORY'):
            d=os.open(p.parent,os.O_RDONLY|os.O_DIRECTORY)
            try:os.fsync(d)
            finally:os.close(d)
    finally:
        if os.path.exists(tmp):os.unlink(tmp)

def run(folder,output,now):
    reports={};errors={}
    for alias in ALIASES:
        try:reports[alias]=read(pathlib.Path(folder)/alias)
        except (OSError,ValueError,TypeError):errors[alias]='unavailable'
    doc=build(reports,now);doc['report_errors']=errors
    publish(pathlib.Path(output)/'latest.json',json.dumps(doc,sort_keys=True,allow_nan=False))
    publish(pathlib.Path(output)/'index.html',dashboard(doc))
    return doc

class Tests(unittest.TestCase):
    def reports(self):return dict(monitor=dict(observed_at=100,execution_enabled=False,diagnostic_ready=True,positions=0,pending_orders=0,available_usd='1',margin_diagnostics=dict(margin_mode_verified=True,explicit_margin_mode='isolated')))
    def ws_fixture(self):
        return dict(observed_at=100,account_suffix='4574',authenticated=True,subscription_acknowledged=True,margin_mode_verified=True,execution_enabled=False,observations=[dict(index=k,observed_at=100,arithmetic_consistent=True,execution_enabled=False) for k in ('.DEETHUSD','.DEXBTUSD')])
    def test_ws(self):
        r=self.reports();r['monitor']['margin_diagnostics']={};r['margin_ws']=self.ws_fixture()
        d=build(r,100);self.assertEqual(d['explicit_margin_mode'],'portfolio');self.assertEqual(d['blockers']['B1']['status'],'PARTIAL');self.assertFalse(d['actual_multi_leg_margin_verified'])
    def test_ws_stale(self):
        r=self.reports();r['monitor']['observed_at']=86501;r['monitor']['margin_diagnostics']={};r['margin_ws']=self.ws_fixture()
        self.assertIsNone(build(r,86501)['explicit_margin_mode'])
    def test_ws_conflict(self):
        r=self.reports();r['margin_ws']=self.ws_fixture()
        self.assertIsNone(build(r,100)['explicit_margin_mode'])
    def test_ws_wrong_account(self):
        r=self.reports();r['monitor']['margin_diagnostics']={};r['margin_ws']=dict(self.ws_fixture(),account_suffix='9999')
        self.assertIsNone(build(r,100)['explicit_margin_mode'])
    def test_ws_incomplete(self):
        r=self.reports();r['monitor']['margin_diagnostics']={};r['margin_ws']=self.ws_fixture();r['margin_ws']['observations'].pop()
        self.assertIsNone(build(r,100)['explicit_margin_mode'])
    def test_never_enabled(self):
        r=build(self.reports(),100);self.assertFalse(r['autonomous_ready']);self.assertFalse(r['trading_controls_available'])
    def test_stale(self):self.assertFalse(build(self.reports(),1901)['diagnostic_ready'])
    def test_future(self):self.assertFalse(build(self.reports(),99)['diagnostic_ready'])
    def test_enabled_input_rejected(self):
        r=self.reports();r['monitor']['execution_enabled']=True;self.assertFalse(build(r,100)['diagnostic_ready'])
    def test_secret_not_forwarded(self):
        r=self.reports();r['monitor']['api_secret']='MUST_NOT_LEAK';self.assertNotIn('MUST_NOT_LEAK',json.dumps(build(r,100)))
    def test_unknown(self):
        r=build({},100);self.assertIsNone(r['positions']);self.assertEqual(r['blockers']['B1']['status'],'BLOCKED')
    def test_no_fake_resolution(self):
        self.assertNotIn('RESOLVED',[v['status'] for v in build(self.reports(),100)['blockers'].values()])
    def test_snapshot_publication(self):
        with tempfile.TemporaryDirectory() as d:
            root=pathlib.Path(d);sources=root/'sources';out=root/'out';sources.mkdir();out.mkdir()
            (sources/'monitor').write_text(json.dumps(self.reports()['monitor']))
            doc=run(sources,out,100)
            self.assertTrue(doc['diagnostic_ready']);self.assertTrue((out/'index.html').is_file())
            self.assertFalse(json.loads((out/'latest.json').read_text())['execution_enabled'])
    def test_html(self):
        r=build(self.reports(),100);r['blockers']['B1']['remaining']='<script>alert(1)</script>'
        self.assertNotIn('<script>',dashboard(r))

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--self-test',action='store_true');p.add_argument('--check',action='store_true');p.add_argument('--output',default='/var/lib/recover-options-qa');a=p.parse_args()
    if a.self_test:raise SystemExit(not unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Tests)).wasSuccessful())
    if not a.check:p.error('read-only QA only')
    d=run(os.environ['CREDENTIALS_DIRECTORY'],a.output,int(time.time()))
    print(json.dumps({k:d[k] for k in ('observed_at','diagnostic_ready','execution_enabled','autonomous_ready')}))
