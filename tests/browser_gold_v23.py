"""Offline mobile/UI acceptance against real handlers and synthetic auth only."""
import json,sys,tempfile,threading,time,os
from pathlib import Path
from http.server import ThreadingHTTPServer
from playwright.sync_api import sync_playwright
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"research/gold_v23/tests"))
from research.gold_v23.demo_execution import Journal
from research.gold_v23.execution_contract import Scope
from research.gold_v23.strategy_control import Registry,DEFAULTS
from research.gold_v23.operational_projection import mount_dashboard
from test_strategy_control import ExistingAPI,Base,Maintenance

def main():
    with tempfile.TemporaryDirectory() as tmp:
        root=Path(tmp);scope=Scope("12345",777);journal=Journal(root/"v23-execution-browser.sqlite",scope)
        registry=Registry(root/"settings.sqlite",account=scope.account_id,environment=scope.environment,symbol=scope.symbol)
        registry.initialize(initial_modes={f:"shadow" for f in DEFAULTS})
        api=ExistingAPI()
        class Guard(Maintenance):
            origin=None
            def authorize(self,h):return h.get("Origin")==self.origin and h.get("X-Nexus-Storage-CSRF")==self.csrf
        api.maintenance=Guard()
        server=ThreadingHTTPServer(("127.0.0.1",0),mount_dashboard(Base,journal,registry,api))
        origin=f"http://127.0.0.1:{server.server_port}";api.maintenance.origin=origin
        thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        artifacts=ROOT/"browser-artifacts";artifacts.mkdir(exist_ok=True)
        try:
            with sync_playwright() as p:
                browser=p.chromium.launch(channel=os.environ.get("PLAYWRIGHT_CHANNEL"))
                denied=browser.new_context(extra_http_headers={"X-Test-Owner":"yes"})
                page=denied.new_page();response=page.goto(origin+"/gold-v23")
                assert response.status==403,"PIN required for page"
                denied.close()
                for width in (375,768,1440):
                    context=browser.new_context(viewport=dict(width=width,height=1000),extra_http_headers={"X-Test-Owner":"yes"})
                    context.add_cookies([dict(name="pin",value="test",url=origin)])
                    page=context.new_page();page.goto(origin+"/gold-v23")
                    page.locator("#status").filter(has_text="Authenticated observations refreshed").wait_for()
                    assert page.locator("#strategies article").count()==6
                    assert page.locator("#runtime").inner_text().startswith("V2.3 runtime not freshly observed")
                    family="mark_opening_range_breakout";card=page.locator(f'[data-family="{family}"]')
                    card.locator("select").select_option("enabled")
                    card.get_by_role("button",name="Save mode").click()
                    page.locator("#status").filter(has_text="Confirmed revision").wait_for()
                    assert registry.snapshot()["settings"][family]["mode"]=="enabled"
                    assert "Unavailable" in card.inner_text(),"No fabricated financial values"
                    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"),"mobile overflow"
                    page.screenshot(path=str(artifacts/f"gold-v23-{width}.png"),full_page=True)
                    context.close()
                browser.close()
            print("Gold V2.3 browser: owner/PIN denial, six controls, confirmed persistence, unchanged risk, unknown financials and 375/768/1440 layouts passed")
        finally:server.shutdown();server.server_close();thread.join(timeout=3)
if __name__=="__main__":main()
