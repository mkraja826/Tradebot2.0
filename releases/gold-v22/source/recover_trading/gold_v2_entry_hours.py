"""Continuous Gold demo entries except full NYSE holidays (New York dates)."""
from datetime import datetime
from zoneinfo import ZoneInfo

NEW_YORK = ZoneInfo("America/New_York")

# Published NYSE calendar: https://www.nyse.com/markets/hours-calendars
HOLIDAYS = {
    2026: {"01-01", "01-19", "02-16", "04-03", "05-25", "06-19", "07-03", "09-07", "11-26", "12-25"},
    2027: {"01-01", "01-18", "02-15", "03-26", "05-31", "06-18", "07-05", "09-06", "11-25", "12-24"},
    2028: {"01-17", "02-21", "04-14", "05-29", "06-19", "07-04", "09-04", "11-23", "12-25"},
}


def entry_pause_reason(timestamp):
    local = datetime.fromtimestamp(timestamp, NEW_YORK)
    if local.year not in HOLIDAYS:
        return "calendar_update_required"
    if local.strftime("%m-%d") in HOLIDAYS[local.year]:
        return "nyse_holiday"
    return None


def orb_session(timestamp):
    """NYSE cash-session research anchor only; does not gate Gold execution.

    Source: https://www.nyse.com/trade/hours-calendars (2026-12-12).
    The 09:30–16:00 New York window is a research choice for XAUTUSD,
    not a statement of Delta's trading hours. Existing global hours unchanged.
    """
    from datetime import time
    local = datetime.fromtimestamp(timestamp,NEW_YORK)
    day = local.strftime("%m-%d")
    if local.year not in HOLIDAYS or local.weekday()>=5 or day in HOLIDAYS[local.year]:
        return None
    early = {2026:{"11-27","12-24"},2027:{"11-26"},2028:{"07-03","11-24"}}
    start = datetime.combine(local.date(),time(9,30),NEW_YORK)
    end = datetime.combine(local.date(),time(13 if day in early[local.year] else 16),NEW_YORK)
    return int(start.timestamp()),int(end.timestamp())
