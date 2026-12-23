"""Runtime recovery coordination without new submissions."""

class RuntimeRecovery:
    def __init__(self, ledger, execution):
        self.ledger = ledger
        self.execution = execution

    def retire_unclaimed(self):
        """Requires exclusive runtime ownership."""
        retired = []

        for row in self.ledger.unresolved():
            if row["state"] == "reserved":
                cid = row["client_id"]
                if self.ledger.abandon_reserved(cid):
                    retired.append(cid)

        return retired

    def reconcile(self):
        results = []

        for row in self.ledger.unresolved():
            cid = row["client_id"]

            if row["state"] == "reserved":
                results.append({
                    "client_id": cid,
                    "status": "reserved_unresolved"
                })
                continue

            try:
                ack = self.execution.recover(cid)
                results.append({
                    "client_id": cid,
                    "status": "observed" if ack is not None
                              else "unresolved"
                })
            except Exception as exc:
                results.append({
                    "client_id": cid,
                    "status": "recovery_failed",
                    "error": type(exc).__name__
                })

        return results
