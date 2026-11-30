"""Commissioning transport; no automatic retry of exchange writes."""
import json
from urllib.request import build_opener, HTTPRedirectHandler
from btc_v2_research.demo_execution_contract import DEMO_HOST

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None

class DemoHTTPExecutor:
    def __init__(self, *, enabled=False):
        self.enabled = enabled is True
        self._opener = build_opener(NoRedirect())

    def send(self, request):
        if not self.enabled:
            raise PermissionError("exchange writes disabled")
        if request.full_url != DEMO_HOST + "/v2/orders":
            raise ValueError("unexpected exchange destination")
        if request.get_method() not in ("POST", "PUT", "DELETE"):
            raise ValueError("unexpected method")
        if not request.data or len(request.data) > 16384:
            raise ValueError("invalid request body")
        # Any exception is an uncertain outcome; caller must reconcile,
        # never retry automatically.
        with self._opener.open(request, timeout=10) as response:
            raw = response.read(2097153)
            if len(raw) > 2097152:
                raise ValueError("oversized exchange response")
            result = json.loads(raw)
            if not isinstance(result, dict):
                raise ValueError("unexpected exchange response")
            return result
