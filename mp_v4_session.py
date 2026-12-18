"""IST trading session bounds; official overrides, holiday list, calendar fallback."""
from datetime import datetime, timedelta, time
from functools import lru_cache
from zoneinfo import ZoneInfo
from dataclasses import dataclass
import pandas as pd
IST=ZoneInfo("Asia/Kolkata")

@dataclass(frozen=True)
class Session:
    day: object
    start: datetime
    end: datetime
    source: str

class TradingCalendar:
    def __init__(self, overrides=None, holidays=None, library=None):
        self.overrides=overrides or {}; self.holidays=holidays or {}
        if library is None:
            try:
                import exchange_calendars as xcals
                library=xcals.get_calendar("XBOM")
            except Exception: library=False
        self.library=library
    @lru_cache(maxsize=400)
    def session(self,day):
        def bounds(start,end,source):
            return Session(day,datetime.combine(day,start,IST),datetime.combine(day,end,IST),source)
        if day in self.overrides:
            status,start,end=self.overrides[day]
            return bounds(start,end,"Configured exchange calendar") if status=="OPEN" else None
        if day in self.holidays:
            # Special trading hours must be supplied explicitly; do not assume regular hours.
            return None
        if self.library is not False:
            try:
                label=pd.Timestamp(day)
                first=pd.Timestamp(self.library.first_session).tz_localize(None)
                last=pd.Timestamp(self.library.last_session).tz_localize(None)
                if first<=label<=last:
                    if not self.library.is_session(label): return None
                    return Session(day,self.library.session_open(label).tz_convert(IST).to_pydatetime(),
                                   self.library.session_close(label).tz_convert(IST).to_pydatetime(),"XBOM calendar")
            except Exception: pass
        if day.weekday()>=5: return None
        return bounds(time(9,15),time(15,30),"Provisional weekday hours — verify holidays")
    def __call__(self,now):
        now=now.astimezone(IST)
        session=self.session(now.date())
        return bool(session and session.start<=now<session.end)
    def completed(self,now):
        now=now.astimezone(IST)
        for offset in range(40):
            s=self.session(now.date()-timedelta(days=offset))
            if s and s.end<=now: return s
        return None
    def label(self,now):
        s=self.session(now.astimezone(IST).date())
        if s is None: return "HOLIDAY / NON-TRADING DAY"
        return "MARKET OPEN" if self(now) else "MARKET CLOSED"

def session_for(calendar,now):
    # Callable-only calendars are supported for pre-existing live integrations.
    return calendar.completed(now) if hasattr(calendar,"completed") else TradingCalendar(library=False).completed(now)
