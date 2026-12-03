"""Durable operation/ownership/recovery state, partitioned by BTC account."""
import hashlib
import json
from btc_v2_research.demo_order_journal import OrderJournal


def encoded(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


class RecoveryJournal(OrderJournal):
    def __init__(self, directory, account_id):
        super().__init__(directory, account_id)
        with self.db:
            self.db.execute("CREATE TABLE IF NOT EXISTS venue_orders "
                            "(id INTEGER PRIMARY KEY, client_id TEXT, origin TEXT NOT NULL, payload TEXT NOT NULL)")
            self.db.execute("CREATE TABLE IF NOT EXISTS recovery_state "
                            "(name TEXT PRIMARY KEY, payload TEXT NOT NULL)")
            self.db.execute("CREATE TABLE IF NOT EXISTS operation_receipts "
                            "(intent TEXT PRIMARY KEY, target INTEGER, action TEXT NOT NULL, payload TEXT NOT NULL)")
            self.db.execute("CREATE TABLE IF NOT EXISTS qa_events "
                            "(id INTEGER PRIMARY KEY, stamp INTEGER NOT NULL, payload TEXT NOT NULL)")
            self.db.execute("CREATE TABLE IF NOT EXISTS broker_order_history "
                            "(id INTEGER PRIMARY KEY,payload TEXT NOT NULL)")
            self.db.execute("CREATE TABLE IF NOT EXISTS broker_fills "
                            "(id TEXT PRIMARY KEY,order_id INTEGER NOT NULL,filled_at_us INTEGER NOT NULL,payload TEXT NOT NULL)")

    def has_broker_fill(self,fill_id):
        return self.db.execute("SELECT 1 FROM broker_fills WHERE id=?",(fill_id,)).fetchone() is not None

    def record_broker_observations(self,orders,fills,watermark):
        with self.db:
            for row in orders:
                self.db.execute("INSERT OR REPLACE INTO broker_order_history VALUES (?,?)",(row["id"],encoded(row)))
            for row in fills:
                raw=encoded(row)
                existing=self.db.execute("SELECT payload FROM broker_fills WHERE id=?",(row["id"],)).fetchone()
                if existing and existing[0]!=raw:raise ValueError("conflicting_broker_fill")
                self.db.execute("INSERT OR IGNORE INTO broker_fills VALUES (?,?,?,?)",
                                (row["id"],row["order_id"],row["filled_at_us"],raw))
            self.db.execute("INSERT OR REPLACE INTO recovery_state VALUES ('broker_history',?)",(encoded(watermark),))

    def broker_report(self,limit=40):
        if type(limit) is not int or not 1<=limit<=200:raise ValueError("invalid_broker_report_limit")
        rows=[json.loads(r[0]) for r in self.db.execute(
            "SELECT payload FROM broker_fills ORDER BY filled_at_us DESC,id LIMIT ?",(limit,))]
        for row in rows:
            row['fill_sha256']=hashlib.sha256(row.pop('id').encode()).hexdigest()
            row['order_sha256']=hashlib.sha256(str(row.pop('order_id')).encode()).hexdigest()
        return dict(status="observed" if rows else "empty",fills=rows,
                    watermark=self.state("broker_history"),funding_collected=False,
                    note="Authenticated fills and commissions; not a complete net-PnL or profitability claim")

    def state(self, name):
        row = self.db.execute("SELECT payload FROM recovery_state WHERE name=?", (name,)).fetchone()
        return json.loads(row[0]) if row else None

    def save_state(self, name, value):
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO recovery_state VALUES (?,?)", (name, encoded(value)))

    def _store_owned(self, row, origin):
        if type(row.get("id")) is not int or row["id"] <= 0 or row.get("product_id") != 84:
            raise ValueError("invalid_owned_order")
        if row.get("product_symbol", "BTCUSD") != "BTCUSD":
            raise ValueError("foreign_order")
        old = self.db.execute("SELECT client_id,origin FROM venue_orders WHERE id=?", (row["id"],)).fetchone()
        if old and old[0] != row.get("client_order_id"):
            raise ValueError("order_identity_changed")
        self.db.execute("INSERT OR REPLACE INTO venue_orders VALUES (?,?,?,?)",
                        (row["id"], row.get("client_order_id"), old[1] if old else origin, encoded(row)))

    def own(self, row, origin):
        with self.db:
            self._store_owned(row, origin)

    def adopt_snapshot(self, orders, state, origin="adopted"):
        with self.db:
            for row in orders:
                self._store_owned(row, origin)
            self.db.execute("INSERT OR REPLACE INTO recovery_state VALUES ('position',?)", (encoded(state),))

    def owned_order(self, order_id):
        row = self.db.execute("SELECT payload FROM venue_orders WHERE id=?", (order_id,)).fetchone()
        return json.loads(row[0]) if row else None

    def close_proven_entry(self,intent,children,proof):
        """One atomic evidence/ownership/flat commit; no invented observed position."""
        with self.db:
            current=self.state('position')
            if not current or current.get('entry_intent')!=intent:
                raise ValueError('closed_entry_state_changed')
            for row in children:self._store_owned(row,'authenticated_closed_bracket')
            self.db.execute("INSERT OR REPLACE INTO recovery_state VALUES (?,?)",
                            ('closed_entry:'+intent,encoded(proof)))
            self.db.execute("INSERT OR REPLACE INTO recovery_state VALUES ('position','null')")

    def record_operation(self, intent, action, target=None):
        with self.db:
            self.db.execute("INSERT OR IGNORE INTO operation_receipts VALUES (?,?,?,?)",
                            (intent, target, action, "{}"))

    def record_pre_send_abort(self, intent, reason):
        """Retire only the current caller's positively unsent reservation.

        Caller must be before claim(), not a historical recovery scan.
        The conditional update prevents retiring a concurrently claimed intent.
        """
        if reason not in ("authorization_withdrawn", "preparation_failed"):
            raise ValueError("invalid_pre_send_abort_reason")
        with self.db:
            changed=self.db.execute(
                "UPDATE intents SET state='rejected' WHERE id=? AND state='reserved'",
                (intent,)).rowcount
            if changed!=1:
                return False
            receipt=self.db.execute(
                "SELECT payload FROM operation_receipts WHERE intent=?", (intent,)).fetchone()
            if (receipt is not None and json.loads(receipt[0])!={}
                    or self.db.execute("SELECT 1 FROM venue_orders WHERE client_id=?",(intent,)).fetchone()):
                raise ValueError("conflicting_pre_send_evidence")
            self.db.execute("INSERT INTO recovery_state VALUES (?,?)",
                            ("pre_send_abort:"+intent,encoded(dict(reason=reason,
                                execution_effect="none",prior_state="reserved"))))
        return True

    def acknowledged_entry(self, intent):
        """Read a positively acknowledged entry ID, never infer it from a position."""
        row=self.db.execute('SELECT r.payload FROM operation_receipts r JOIN intents i ON i.id=r.intent '
                            "WHERE r.intent=? AND r.action='entry' AND i.state='confirmed'",(intent,)).fetchone()
        if row is None:return None
        value=json.loads(row[0])
        if (type(value) is not dict or type(value.get('id')) is not int or value['id']<=0
                or value.get('product_id')!=84 or value.get('product_symbol','BTCUSD')!='BTCUSD'
                or value.get('client_order_id')!=intent):
            return None
        return value

    def acknowledge(self, intent, row, position_state=None):
        with self.db:
            self.db.execute("UPDATE operation_receipts SET payload=? WHERE intent=?", (encoded(row), intent))
            self._store_owned(row, "submitted")
            if self.db.execute("UPDATE intents SET state='confirmed' WHERE id=? AND state='uncertain'", (intent,)).rowcount != 1:
                raise ValueError("intent_not_uncertain")
            if position_state is not None:
                self.db.execute("INSERT OR REPLACE INTO recovery_state VALUES ('position',?)", (encoded(position_state),))

    def qa(self, stamp, report):
        # Reports are built from explicit safe fields by the engine. Never store
        # HTTP exception strings, request headers or raw account responses here.
        with self.db:
            self.db.execute("INSERT INTO qa_events(stamp,payload) VALUES (?,?)", (stamp, encoded(report)))
            self.db.execute("DELETE FROM qa_events WHERE id NOT IN "
                            "(SELECT id FROM qa_events ORDER BY id DESC LIMIT 10000)")

    def qa_recent(self, limit=40):
        if type(limit) is not int or not 1 <= limit <= 240:
            raise ValueError("invalid_qa_limit")
        return [json.loads(x[0]) for x in self.db.execute(
            "SELECT payload FROM qa_events ORDER BY id DESC LIMIT ?", (limit,))]

    def adoption_fingerprint(self, position, orders, initial_risk=None):
        return hashlib.sha256(encoded([self.account, position, sorted(orders,key=lambda x:x['id']),initial_risk]).encode()).hexdigest()
