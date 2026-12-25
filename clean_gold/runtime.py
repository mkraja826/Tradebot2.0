"""Continuous read-only runtime loop; no order transmission."""
import logging
from datetime import datetime,timezone
from threading import Event

class Runtime:
    def __init__(self,scheduler,*,interval=15,clock=None,logger=None,heartbeat=None):
        if not 1<=interval<=60:raise ValueError("Invalid scan interval")
        self.scheduler=scheduler;self.interval=interval
        self.clock=clock or (lambda:datetime.now(timezone.utc))
        self.logger=logger or logging.getLogger("clean_gold.runtime")
        self.heartbeat=heartbeat
        self.stop_event=Event()
    def stop(self):
        self.stop_event.set()
    def step(self):
        result=self.scheduler.tick(self.clock())
        decision = result.get('decision') or {}
        self.logger.info(
            'scan_status=%s decision_status=%s',
            result.get('status', 'unknown'),
            decision.get('status', 'unknown')
        )
        if self.heartbeat is not None:
            self.heartbeat.publish(result)
        return result
    def run(self):
        while not self.stop_event.is_set():
            try:self.step()
            except Exception as exc:
                if self.heartbeat is not None:
                    try:
                        self.heartbeat.publish(error=exc)
                    except Exception:
                        self.logger.exception('heartbeat_failed')
                self.logger.warning("scan_failed=%s",type(exc).__name__)
            self.stop_event.wait(self.interval)
