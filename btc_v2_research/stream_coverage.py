"""Track observed session continuity without claiming exchange completeness."""
import math

class StreamCoverage:
    def __init__(self):
        self.disconnect()
    def disconnect(self):
        self.started=None
        self.last=None
        self.messages=0
    def connect(self,now):
        if not math.isfinite(now):
            raise ValueError("invalid clock")
        self.disconnect()
        self.started=now
    def observe(self,now):
        if self.started is None or not math.isfinite(now) or now<(self.last if self.last is not None else self.started):
            self.disconnect()
            raise ValueError("invalid session observation")
        self.last=now
        self.messages+=1
    def status(self,now,window=300,max_idle=30):
        continuous=bool(self.started is not None and self.last is not None
            and math.isfinite(now) and now>=self.last
            and now-self.started>=window and now-self.last<=max_idle)
        return {"session_window_observed":continuous,"messages":self.messages,
                "coverage_verified":False}
