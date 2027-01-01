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


FUNDAMENTAL_PROVIDER=ProviderGuard()

def transport_failure(exc):
    """Classify explicit transport/rate-limit errors only. A missing field or
    delisted/empty response must never be treated as a provider-wide outage."""
    label=type(exc).__name__.lower()
    response=getattr(exc,"response",None)
    status=getattr(response,"status_code",None)
    message=str(exc).lower()
    if status==429 or "ratelimit" in label or "too many requests" in message:return "RATE_LIMIT"
    if any(v in label for v in ("timeout","connectionerror","connecterror","proxyerror","sslerror")) or status in (502,503,504):return "TRANSPORT"
    return None
