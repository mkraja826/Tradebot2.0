"""Offline end-to-end runtime rehearsal; never transmits exchange orders."""
from datetime import date
from .offline_execution import OfflineExecution

class Rehearsal:
    def __init__(self,scheduler,execution,snapshot_provider):
        if type(execution) is not OfflineExecution:raise ValueError("Offline execution required")
        self.scheduler=scheduler
        self.execution=execution
        self.snapshot_provider=snapshot_provider
    def tick(self,now):
        result=self.scheduler.tick(now)
        if result.get("status")!="planned":return result
        snapshot=self.snapshot_provider()
        ack=self.execution.execute(date.fromisoformat(result["ny_date"]),result,snapshot)
        return {"status":"simulated_acknowledgement" if ack else "uncertain",
                "acknowledgement":ack,"execution_effect":"simulation_only"}
