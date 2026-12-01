"""Shared submission state machine; public entry point remains simulation-only."""
from btc_v2_research.demo_gateway_journal import prepare_intent
from btc_v2_research.demo_acknowledgement import classify

class SimulatedTransport:
    def __init__(self,reply=None):
        self.reply=reply
        self.calls=0
    def send(self,request):
        self.calls+=1
        if isinstance(self.reply,Exception):
            raise self.reply
        return self.reply

def execute_simulated(*,gateway,journal,transport,event,action,wallet_rows,fields):
    if type(transport) is not SimulatedTransport:
        raise ValueError("only simulated transport permitted")
    return _execute(gateway=gateway,journal=journal,transport=transport,event=event,
                    action=action,wallet_rows=wallet_rows,fields=fields)

def _execute(*,gateway,journal,transport,event,action,wallet_rows,fields):
    """Internal state machine; not a runtime authorization boundary."""
    if action not in ("entry","exit","protect"):
        raise ValueError("amendment and cancellation reconciliation not implemented")
    intent=prepare_intent(gateway=gateway,journal=journal,event=event,action=action,wallet_rows=wallet_rows,fields=fields)
    oid=intent["intent_id"]
    def result(state):
        return dict(intent_id=oid,state=state,execution_eligible=False,simulated=True)
    if intent["state"]!="reserved":
        return result(intent["state"])
    if any(row[0]!=oid and row[3]=="uncertain" for row in journal.pending()):
        return result("blocked_pending")
    if not journal.claim(oid):
        return result("reconciliation_required")
    try:
        reply=transport.send(intent["request"])
    except Exception:
        return result("uncertain")
    state=classify(reply,oid,gateway._product_id)
    if state=="confirmed":
        journal.resolve(oid,state)
    return result(state)
