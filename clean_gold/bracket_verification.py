"""Offline verification of observed protective orders."""

from decimal import Decimal, InvalidOperation

def verify_brackets(orders, product_id, side,
                    size, stop, target):
    if side not in ('buy', 'sell'):
        return False

    if type(size) is not int or size <= 0:
        return False

    if not isinstance(orders, list):
        return False

    exit_side = 'sell' if side == 'buy' else 'buy'
    found = {}

    try:
        for row in orders:
            if not isinstance(row, dict):
                return False

            if row.get('product_id') != product_id:
                continue

            kind = row.get('stop_order_type')

            if kind not in (
                'stop_loss_order',
                'take_profit_order'
            ):
                return False

            expected = stop if kind == \
                'stop_loss_order' else target

            if (
                row.get('bracket_order') is not True
                or row.get('reduce_only') is not True
                or row.get('side') != exit_side
                or row.get('state') not in ('open', 'pending')
                or row.get('stop_trigger_method') != 'mark_price'
                or Decimal(str(row.get('size'))) != size
                or Decimal(str(row.get('stop_price'))) !=
                   Decimal(str(expected))
                or type(row.get('id')) is not int
                or row['id'] <= 0
                or kind in found
            ):
                return False

            found[kind] = row['id']

    except (InvalidOperation, ValueError, TypeError):
        return False

    return len(found) == 2 and len(set(found.values())) == 2
