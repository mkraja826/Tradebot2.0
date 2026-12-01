"""Pure acknowledgement classification for commissioning; no network writes."""
def classify(reply,expected_client_id,expected_product_id):
    if not isinstance(reply,dict) or reply.get("success") is not True:
        return "uncertain"
    row=reply.get("result")
    if not isinstance(row,dict):
        return "uncertain"
    if row.get("client_order_id")!=expected_client_id or row.get("product_id")!=expected_product_id:
        return "uncertain"
    if type(row.get("id")) is not int or row["id"]<=0:
        return "uncertain"
    if row.get("state") in ("open","pending","closed"):
        return "confirmed"
    return "uncertain"

def reconcile_intent(journal,intent_id,reply,product_id):
    """Resolve only positively identified accepted orders; absence is not rejection."""
    pending={row[0]:row[3] for row in journal.pending()}
    if pending.get(intent_id)!="uncertain":
        return {"state":"not_awaiting_reconciliation","execution_eligible":False}
    state=classify(reply,intent_id,product_id)
    if state=="confirmed":
        journal.resolve(intent_id,state)
    return {"state":state,"execution_eligible":False}
