"""Read-only, allowlisted deterministic strategy observations for the dashboard."""
import json,math,sqlite3,time
from pathlib import Path
BTC=Path('/var/lib/recover-btc-v3-commissioning/health.json')
GOLD=Path('/var/lib/recover-trading/gold-v2-mark-execution')
def scalar(v):
    if isinstance(v,bool) or v is None:return v
    if isinstance(v,(int,float)):return v if math.isfinite(v) else None
    if isinstance(v,str):return v[:160]
    return None
def fields(d,keys):
    return {k:scalar(d.get(k)) for k in keys} if isinstance(d,dict) else {}
def labels(v):
    return [scalar(x) for x in v[:60] if isinstance(x,str)] if isinstance(v,list) else []
def btc():
    h=json.loads(BTC.read_text())
    if h.get('symbol')!='BTCUSD' or h.get('account_identity_verified') is not True or h.get('gold_main_isolation_verified') is not True:
        return {'status':'identity_unverified'}
    o=fields(h,('updated_at','observation_time','strategy','decision','engine_status','weighted_coverage','bullish_score','bearish_score','raw_bullish','raw_bearish','cooldown_remaining','market_status','selected_quantity','immediate_confirmation','recovery_status','protection_status','broker_journal_current'))
    for k in ('conditions','failed_conditions','blockers','unavailable_features'):o[k]=labels(h.get(k))
    d=h.get('intelligence_diagnostics') or {}
    o['market_data']=fields(d,('provider','stream_active','stream_session_age','exchange_completeness_verified'))
    f=d.get('feature_diagnostics') or {}
    o['features']=[{'feature':k,**fields(v,('status','reason'))} for k,v in f.items() if k in ('flow','book','oi','funding','liquidations','macro')]
    return {'status':'observed','engine':'BTC V3.1','basis':'Engine health report; scores are deterministic, not probabilities.',**o}
def gold():
    h=json.loads((GOLD/'mark_execution_status.json').read_text())
    if h.get('symbol')!='XAUTUSD' or h.get('mode')!='demo_mark_execution':return {'status':'source_unverified'}
    out={'status':'observed','engine':'Gold V2','updated_at':scalar(h.get('timestamp')),'current_controller':fields(h.get('controller'),('status','execution_status','management_status','attempted','post_entry_observation')),'basis':'Current controller and last recorded completed-bar scan have independent timestamps.'}
    with sqlite3.connect((GOLD/'entry_qa.sqlite').as_uri()+'?mode=ro',uri=True,timeout=2) as c:
        c.execute('PRAGMA query_only=ON')
        row=c.execute('select boundary,started,finished,detail from scans order by rowid desc limit 1').fetchone()
    if not row:return out
    boundary,started,finished,raw=row
    d=json.loads(raw)
    if d.get('symbol')!='XAUTUSD':return {'status':'scan_symbol_unverified'}
    sc=d.get('scan') or {}
    out['scan']={'boundary':boundary,'finished':finished,**fields(sc,('model','data_status','matches_engine','bar_closed_at')),'data_blockers':labels(sc.get('data_blockers'))}
    out['scan']['controller']=fields(d.get('controller'),('status','execution_status','management_status','post_entry_observation'))
    out['scan']['candidates']=[list(x) for x in (sc.get('engine_candidates') or [])[:20] if isinstance(x,(list,tuple)) and len(x)==2 and all(isinstance(y,str) and len(y)<=100 for y in x)]
    out['scan']['rules']=[]
    for side,strategies in (sc.get('setups') or {}).items():
        if side not in ('LONG','SHORT') or not isinstance(strategies,dict):continue
        for name,checks in list(strategies.items())[:20]:
            if not isinstance(checks,dict):continue
            out['scan']['rules'].append({'side':side,'strategy':name[:100],'conditions':[{'name':k[:100],**fields(v,('value','operator','threshold','passed'))} for k,v in list(checks.items())[:30] if isinstance(v,dict)]})
    out['scan']['features']=[{'seconds':int(k),**fields(v,('atr','rsi14','adx','plus_di','minus_di','direction','structure','separation_atr')),'ema':[scalar(x) for x in (v.get('ema') or [])[:4]]} for k,v in (sc.get('features') or {}).items() if k in ('300','900','3600') and isinstance(v,dict)]
    scoring=sc.get('entry_scoring') or {}
    out['scan']['scoring']=fields(scoring,('eligible','reason','selected_direction','allocation_fraction','minimum_score','minimum_margin','margin','macro_context'))
    out['scan']['scoring']['directions']={k:{**fields(v,('score',)),'support':labels(v.get('support')),'opposing':labels(v.get('opposing'))} for k,v in (scoring.get('directions') or {}).items() if k in ('LONG','SHORT') and isinstance(v,dict)}
    return out
def report(symbol):
    try:return btc() if symbol=='BTCUSD' else gold() if symbol=='XAUTUSD' else {'status':'unsupported_symbol'}
    except Exception as e:return {'status':'unavailable','error_type':type(e).__name__}
