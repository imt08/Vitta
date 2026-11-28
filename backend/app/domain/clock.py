"""The product's notion of "today".

Users are in India, so "this month", "the 25th" and "bills due in 30 days" are India dates,
whatever timezone the server runs in. India has no daylight saving, so a fixed UTC+05:30
offset is exact, and it avoids depending on an IANA timezone database (absent on Windows).
Storage stays UTC; only date boundaries use this.
"""

from datetime import date, datetime, timedelta, timezone

IST = timezone(timedelta(hours=5, minutes=30), name="IST")


def now_ist() -> datetime:
    return datetime.now(IST)


def today_ist() -> date:
    return now_ist().date()
