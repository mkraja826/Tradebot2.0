"""Disposable frontend fixtures; no VM, credentials, exchange or order access."""
import json
import re
from http.server import SimpleHTTPRequestHandler,ThreadingHTTPServer
from pathlib import Path
from threading import Thread
import time
from playwright.sync_api import sync_playwright

ROOT=Path(__file__).resolve().parents[1]
IDS=['mark_trend_pullback','mark_swing_continuation','mark_structure_breakout',
     'mark_volatility_expansion','mark_vwap_mean_reversion','mark_opening_range_breakout']


class Files(SimpleHTTPRequestHandler):
    def __init__(self,*args,**kw):super().__init__(*args,directory=str(ROOT/'dashboard-next/dist'),**kw)
    def log_message(self,*args):pass


def main():
    server=ThreadingHTTPServer(('127.0.0.1',0),Files)
    worker=Thread(target=server.serve_forever,daemon=True);worker.start()
    screenshots=ROOT/'browser-artifacts';screenshots.mkdir(exist_ok=True)
    try:
        with sync_playwright() as p:
            browser=p.chromium.launch()
            for width in (375,768,1440):
                context=browser.new_context(viewport=dict(width=width,height=900))
                page=context.new_page()
                state=dict(policy=dict(version='gold-v22-policy.1',revision=0,
                    modes={k:'enabled' if i<3 else 'shadow' for i,k in enumerate(IDS)}),fail=False)
                modes_seen=[]
                def api(route):
                    url=route.request.url;code=200
                    if '/analytics?' in url:
                        from urllib.parse import urlsplit,parse_qs
                        q=parse_qs(urlsplit(url).query);mode=q['mode'][0];modes_seen.append(mode)
                        metric=dict(closed_episodes=0,verified=0,unknown=0,wins=0,losses=0,breakeven=0,
                            verified_net_pnl=None,win_rate=None,gross_pnl=None,fees=None,funding=None,
                            profit_factor=None,profit_factor_status='unavailable',expectancy=None,
                            maximum_drawdown=None,last_signal=None)
                        body=dict(symbol='XAUTUSD',environment='demo',currency='USD',mode=mode,
                            start=int(q['start'][0]),end=int(q['end'][0]),execution_effect='none',
                            verified_net_pnl=None,strategies={k:metric for k in IDS+['historical_or_unknown']},
                            warnings=['QA fixture: no verified financial observations'],severity='warning')
                    elif url.endswith('/policy'):
                        if state['fail']:code,body=503,dict(error='fixture_unavailable')
                        else:
                            change=route.request.post_data_json
                            assert change['expected_revision']==state['policy']['revision']
                            state['policy']['modes'][change['family']]=change['mode'];state['policy']['revision']+=1
                            body=dict(confirmed=True,policy=state['policy'])
                    elif url.endswith('/history'):body=dict(audit=[])
                    else:body=dict(policy=state['policy'],csrf='a'*64,observed_at=int(time.time()),
                        read_only=False,symbol='XAUTUSD',environment='demo')
                    route.fulfill(status=code,content_type='application/json',body=json.dumps(body))
                page.route('**/api/**',lambda r:r.fulfill(status=503,content_type='application/json',body='{}'))
                page.route(re.compile(r'.*/api/gold/strategies(?:[/?].*)?$'),api)
                page.goto(f'http://127.0.0.1:{server.server_port}')
                page.get_by_role('button',name='Strategies',exact=True).click()
                centre=page.get_by_role('region',name='Gold strategy control centre')
                centre.get_by_text('Confirmed policy revision 0').wait_for()
                assert centre.locator('article').count()==6
                assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth+1')
                card=centre.locator('article').filter(has=page.get_by_role('heading',name='Trend Pullback',exact=True))
                card.get_by_role('button',name='Paused',exact=True).click()
                centre.get_by_text('Confirmed policy revision 1').wait_for()
                assert card.get_by_role('button',name='Paused',exact=True).get_attribute('aria-pressed')=='true'
                for revision,name in enumerate(('Volatility Compression & Expansion','VWAP Mean Reversion','Opening Range Breakout'),start=2):
                    promoted=centre.locator('article').filter(has=page.get_by_role('heading',name=name,exact=True))
                    promoted.get_by_role('button',name='Enabled',exact=True).click()
                    centre.get_by_text('Confirmed policy revision '+str(revision)).wait_for()
                    assert promoted.get_by_role('button',name='Enabled',exact=True).get_attribute('aria-pressed')=='true'
                card.get_by_role('button',name='Enabled',exact=True).click()
                centre.get_by_text('Confirmed policy revision 5').wait_for()
                assert set(state['policy']['modes'].values())=={'enabled'}
                state['fail']=True
                card.get_by_role('button',name='Shadow',exact=True).click()
                page.get_by_role('alert').filter(has_text='not confirmed').wait_for()
                assert state['policy']['modes'][IDS[0]]=='enabled'
                page.get_by_label('Strategy performance type').select_option('shadow')
                centre.get_by_text('Showing shadow results only.',exact=False).wait_for()
                assert 'executed' in modes_seen and 'shadow' in modes_seen
                page.screenshot(path=str(screenshots/f'gold-v22-qa-fixture-{width}.png'),full_page=True)
                context.close()
            browser.close()
        print('Gold V2.2 browser: 3 viewports; 6 cards; confirmed edits, failed edits, shadow separation and no overflow passed')
    finally:
        server.shutdown();server.server_close();worker.join()


if __name__=='__main__':main()
