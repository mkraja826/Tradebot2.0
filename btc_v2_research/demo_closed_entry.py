"""Read-only proof that an acknowledged entry closed through its native bracket."""
import hashlib
import json
from btc_v2_research.demo_broker_journal import scope,stamp,fill_record
from btc_v2_research.demo_schema import number


def prove(*,parent,orders,fills,account,intent,fields,started_at,now):
    """Fail closed on extra orders/fills, incomplete exits or mismatched identity."""
    start=int((started_at-1)*1_000_000);end=int(now*1_000_000)
    if not 0<start<end or end-start>86_400_000_000:
        raise ValueError('bounded_closed_entry_window_required')
    scope(parent,account)
    size=number(fields['size']);side=fields['side'];opposite='sell' if side=='buy' else 'buy'
    if (side not in ('buy','sell') or size<=0 or size!=size.to_integral_value()
            or type(parent.get('id')) is not int or parent['id']<=0
            or parent.get('client_order_id')!=intent or parent.get('reduce_only') is not False
            or parent.get('state')!='closed' or parent.get('side')!=side
            or number(parent['size'])!=size or number(parent['unfilled_size'])!=0
            or number(parent['bracket_stop_loss_price'])!=number(fields['stop'])
            or number(parent['bracket_take_profit_price'])!=number(fields['target'])):
        raise ValueError('closed_parent_mismatch')
    if not started_at-1<=stamp(parent['created_at'])/1_000_000<=started_at+10:
        raise ValueError('closed_parent_outside_entry_window')
    if len(orders)!=3 or len({r['id'] for r in orders})!=3:
        raise ValueError('closed_order_inventory_ambiguous')
    history_parent=next((r for r in orders if r['id']==parent['id']),None)
    if history_parent!=parent:
        # History and GET can contain extra metadata; compare relevant fields only.
        keys=('id','client_order_id','product_id','side','size','unfilled_size','state','reduce_only',
              'bracket_stop_loss_price','bracket_take_profit_price')
        if history_parent is None or any(history_parent.get(k)!=parent.get(k) for k in keys):
            raise ValueError('closed_parent_history_mismatch')
    for row in orders:
        scope(row,account)
        if type(row.get('id')) is not int or row['id']<=0:raise ValueError('invalid_closed_order_id')
    children=[r for r in orders if r['id']!=parent['id']]
    if {r.get('stop_order_type') for r in children}!={'stop_loss_order','take_profit_order'}:
        raise ValueError('closed_child_kinds_mismatch')
    for row in children:
        trigger=fields['stop'] if row['stop_order_type']=='stop_loss_order' else fields['target']
        if (type(row.get('id')) is not int or row['id']<=0 or row.get('bracket_order') is not True
                or row.get('reduce_only') is not True or row.get('side')!=opposite
                or number(row['size'])!=size or row.get('state') not in ('closed','cancelled','canceled')
                or row.get('stop_trigger_method')!='mark_price' or number(row['stop_price'])!=number(trigger)
                or not 0<=number(row['unfilled_size'])<=size
                or not started_at-1<=stamp(row['created_at'])/1_000_000<=started_at+10):
            raise ValueError('closed_child_mismatch')
    normalized=[fill_record(r,account) for r in fills]
    if not normalized or len({r['id'] for r in normalized})!=len(normalized):
        raise ValueError('closed_fill_inventory_ambiguous')
    allowed={r['id']:r for r in orders};totals={oid:0 for oid in allowed}
    for row in normalized:
        if (row['order_id'] not in allowed or row['side']!=allowed[row['order_id']]['side']
                or not start<=row['filled_at_us']<=end):
            raise ValueError('closed_fill_link_mismatch')
        totals[row['order_id']]+=row['quantity']
    if any(totals[r['id']]!=int(size-number(r['unfilled_size'])) for r in orders):
        raise ValueError('closed_fill_quantities_mismatch')
    entries=[r for r in normalized if r['order_id']==parent['id']]
    exits=[r for r in normalized if r['order_id']!=parent['id']]
    if (totals[parent['id']]!=size or sum(totals[r['id']] for r in children)!=size
            or not entries or not exits
            or max(r['filled_at_us'] for r in entries)>min(r['filled_at_us'] for r in exits)):
        raise ValueError('closed_round_trip_unverified')
    proof=dict(parent=parent,children=sorted(children,key=lambda r:r['id']),
               fills=sorted(normalized,key=lambda r:r['id']),entry_quantity=int(size),exit_quantity=int(size))
    fingerprint=hashlib.sha256(json.dumps(proof,sort_keys=True,separators=(',',':'),allow_nan=False).encode()).hexdigest()
    return proof,fingerprint
