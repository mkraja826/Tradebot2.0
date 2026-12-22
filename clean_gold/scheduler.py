"""Read-only scheduling for completed execution candles."""
from datetime import datetime,timedelta,timezone
from .strategy import eligible

def latest_bar(now,frame):
    if now.tzinfo is None or now.utcoffset() is None:raise ValueError("Aware clock required")
    if frame not in ("1m","5m"):raise ValueError("Unsupported frame")
    seconds=int(frame[:-1])*60
    end=datetime.fromtimestamp(int(now.timestamp())//seconds*seconds,timezone.utc)
    return end-timedelta(seconds=seconds),end

class Scheduler:
    def __init__(self,scanner,frame):
        self.scanner=scanner;self.frame=frame;self.last_close=None
    def tick(self,now):
        start,end=latest_bar(now,self.frame)
        if self.last_close is not None and end<=self.last_close:
            return {"status":"already_scanned","execution_effect":"none"}
        if not eligible(end,None,True):
            self.last_close=end
            return {"status":"outside_session","execution_effect":"none"}
        result=self.scanner.scan(start,end)
        self.last_close=end
        return result
