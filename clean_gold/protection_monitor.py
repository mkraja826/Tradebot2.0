"""Read-only protection monitoring for recorded fills."""

import json
from decimal import Decimal
from .acknowledgement import Acknowledgement


class ProtectionMonitor:
    def __init__(self, execution, tick):
        self.execution = execution
        self.ledger = execution.ledger
        self.tick = Decimal(str(tick))

        if not self.tick.is_finite() or self.tick <= 0:
            raise ValueError("Invalid tick size")

    def observe(self):
        results = []

        for row in self.ledger.filled_entries():
            cid = row["client_id"]

            try:
                payload = json.loads(row["payload"])
                data = json.loads(row["acknowledgement"])

                if data["average_fill"] is not None:
                    data["average_fill"] = Decimal(
                        str(data["average_fill"])
                    )

                ack = Acknowledgement(**data)

                evidence = self.execution.observe_protection(
                    payload, ack, self.tick
                )

                results.append({
                    "client_id": cid,
                    "evidence": evidence
                })

            except Exception as exc:
                results.append({
                    "client_id": cid,
                    "status": "observation_failed",
                    "error": type(exc).__name__
                })

        return results
