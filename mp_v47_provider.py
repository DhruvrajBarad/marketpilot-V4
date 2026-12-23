"""Small process-level transport circuit breaker for targeted news requests.
A successful empty feed is not an outage; a blocked source is not neutral news."""
from threading import Lock
import time

class ProviderGuard:
    def __init__(self,clock=time.monotonic):
        self.clock=clock;self.lock=Lock();self.failures=0;self.until=0.;self.probe=False
    def allow(self):
        with self.lock:
            if self.clock()<self.until:return False
            if self.failures>=2:
                if self.probe:return False
                self.probe=True
            return True
    def success(self):
        with self.lock:
            self.failures=0;self.until=0.;self.probe=False
    def failure(self,rate_limited=False):
        with self.lock:
            self.failures=max(2,self.failures+1) if rate_limited else self.failures+1
            self.probe=False
            if self.failures>=2:self.until=max(self.until,self.clock()+(120 if rate_limited else 60))

TARGETED_RSS=ProviderGuard()
