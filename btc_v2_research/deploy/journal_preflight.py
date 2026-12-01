"""Read-only deployment evidence; never authorizes transmission or edits a journal.

The operator must supply a fresh authenticated, account-scoped broker snapshot.
This module checks its consistency with an already-open query-only SQLite
connection. It neither authenticates a supplied snapshot nor replaces passkey,
release-signature, account-isolation or execution acceptance checks.
"""
import json


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('duplicate_checkpoint_field')
        result[key] = value
    return result


def _nonfinite(value):
    raise ValueError('nonfinite_checkpoint')


def inspect(db, *, expected_account, broker_positions, broker_orders):
    """Compare a journal checkpoint without treating a cleared state as corrupt.

    RecoveryJournal.state('position') returns None for either an absent row or
    a committed JSON-null marker. Keep those cases distinct in the evidence;
    neither supplies a historical position, risk value or ownership proof.
    """
    if not isinstance(expected_account, str) or not expected_account.strip():
        raise ValueError('explicit_btc_account_required')
    if type(broker_positions) is not list or type(broker_orders) is not list:
        raise ValueError('explicit_broker_inventory_required')
    if len(broker_positions) > 1 or len(broker_orders) > 1000:
        raise ValueError('broker_inventory_out_of_scope')
    if any(type(row) is not dict or row.get('product_id') != 84
           for row in broker_positions + broker_orders):
        raise ValueError('btc_only_inventory_required')
    if db.execute('PRAGMA query_only').fetchone()[0] != 1:
        raise PermissionError('query_only_connection_required')
    own_transaction = not db.in_transaction
    if own_transaction:
        db.execute('BEGIN')
    try:
        if db.execute('PRAGMA integrity_check').fetchone()[0] != 'ok':
            raise ValueError('journal_integrity_failure')
        if db.execute('SELECT id,account FROM binding').fetchall() != [(1, expected_account)]:
            raise ValueError('journal_account_mismatch')
        counts = dict(db.execute('SELECT state,count(*) FROM intents GROUP BY state'))
        if set(counts) - {'reserved', 'uncertain', 'confirmed', 'rejected'}:
            raise ValueError('unknown_intent_state')
        row = db.execute("SELECT payload FROM recovery_state WHERE name='position'").fetchone()
        if row is None:
            saved, representation = None, 'row_absent'
        else:
            raw = row[0]
            if type(raw) is not str or len(raw.encode()) > 262144:
                raise ValueError('invalid_checkpoint_payload')
            saved = json.loads(raw, object_pairs_hook=_unique, parse_constant=_nonfinite)
            if saved is None:
                representation = 'cleared_json_null'
            elif type(saved) is dict and type(saved.get('position')) is list:
                representation = 'position_checkpoint'
            else:
                raise ValueError('invalid_position_checkpoint')
        positions = [] if saved is None else saved['position']
        matches = positions == broker_positions
        pending = counts.get('reserved', 0) + counts.get('uncertain', 0)
        return dict(journal_integrity='ok', account_binding_matches=True,
                    position_representation=representation,
                    position_checkpoint_present=saved is not None,
                    checkpoint_matches_supplied_positions=matches,
                    pending_intents=pending, intent_state_counts=counts,
                    flat_readonly_restart_consistent=matches and not broker_positions
                        and not broker_orders and pending == 0,
                    authenticated_snapshot_required=True,
                    activation_authorized=False, execution_effect='none')
    finally:
        if own_transaction:
            db.rollback()
