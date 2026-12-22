"""Continuous read-only runtime loop; no order transmission."""
import logging
from datetime import datetime,timezone
from threading import Event

class Runtime:
    def __init__(self,scheduler,*,interval=15,clock=None,logger=None):
        if not 1<=interval<=60:raise ValueError("Invalid scan interval")
        self.scheduler=scheduler;self.interval=interval
        self.clock=clock or (lambda:datetime.now(timezone.utc))
        self.logger=logger or logging.getLogger("clean_gold.runtime")
        self.stop_event=Event()
    def stop(self):
        self.stop_event.set()
    def step(self):
        result=self.scheduler.tick(self.clock())
        self.logger.info("scan_status=%s",result.get("status","unknown"))
        return result
    def run(self):
        while not self.stop_event.is_set():
            try:self.step()
            except Exception as exc:
                self.logger.warning("scan_failed=%s",type(exc).__name__)
            self.stop_event.wait(self.interval)
