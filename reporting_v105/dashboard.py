"""Compose after the reviewed PIN-aware launcher. No listener of its own."""
from urllib.parse import urlsplit
from .contract import encode
from .publish import read, safe

API="/api/gold/v23/reporting"


def mount(base, existing, hosts=(), reader=read):
    allowed={"localhost","127.0.0.1",*(h.lower() for h in hosts)}
    class Handler(base):
        def reporting(self,method):
            u=urlsplit(self.path)
            links={"/strategy-controls":"/#strategies","/strategy-controls-v23":"/#strategies","/gold-v23":"/#overview"}
            if u.path!=API and u.path not in links:
                return False
            try:
                if (len(self.headers.get_all("Host",[]))!=1 or self.headers.get("Host","").split(":")[0].lower() not in allowed
                    or not existing.authorize(self.headers,self.client_address[0])):
                    raise PermissionError
                if method!="GET":
                    code,value=405,dict(error="read_only")
                elif u.path in links:
                    self.send_response(302)
                    self.send_header("Location",links[u.path])
                    self.send_header("Cache-Control","private, no-store")
                    self.send_header("Content-Length","0")
                    self.end_headers()
                    return True
                elif u.query:
                    code,value=400,dict(error="no_parameters")
                else:
                    doc=safe(reader)
                    code,value=(200,doc) if doc else (503,dict(error="unverified_reporting_snapshot"))
            except PermissionError:
                code,value=403,dict(error="owner_required")
            raw=encode(value)
            self._headers(len(raw),"application/json; charset=utf-8",code)
            if method!="HEAD":
                self.wfile.write(raw)
            return True
        def do_GET(self):
            if not self.reporting("GET"):
                super().do_GET()
        def do_HEAD(self):
            if not self.reporting("HEAD"):
                super().do_HEAD()
        def do_POST(self):
            if not self.reporting("POST"):
                super().do_POST()
    return Handler
