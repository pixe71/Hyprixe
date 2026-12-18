"""Date formatting and month navigation for the calendar."""

import ctypes
from datetime import date
import locale


def full_date(value):
    # Keep LC_TIME ordering and separators, using a complete year.
    pattern = locale.nl_langinfo(locale.D_FMT).replace('%y', '%Y').replace('%D', '%m/%d/%Y')
    return value.strftime('%A, ' + pattern)


def shift_month(year, month, offset):
    index = (year - 1) * 12 + month - 1 + offset
    year, month = divmod(max(0, min(index, date.max.year * 12 - 1)), 12)
    return date(year + 1, month + 1, 1)


def first_weekday():
    """Read the session's LC_TIME week start, in Python's Monday-first numbering."""
    try:
        langinfo = ctypes.CDLL(None).nl_langinfo
    except AttributeError:
        return 6
    langinfo.argtypes = [ctypes.c_int]
    langinfo.restype = ctypes.c_void_p
    # GNU langinfo.h items _NL_TIME_WEEK_1STDAY (a word) and
    # _NL_TIME_FIRST_WEEKDAY (a byte). Both supported profiles use glibc.
    origin = {19971130: 6, 19971201: 0}.get(langinfo(0x20066))
    offset = langinfo(0x20068)
    if origin is None or not offset:
        return 6
    return (origin + ctypes.c_ubyte.from_address(offset).value - 1) % 7


def month_cells(month, week_start):
    # Match Gtk.Calendar's six rows, including a preceding week when the month
    # starts on the first weekday.
    first = month.toordinal() - ((month.weekday() - week_start) % 7 or 7)
    return tuple(date.fromordinal(day) if 1 <= day <= date.max.toordinal() else None
                 for day in range(first, first + 42))


def panel_size(width, height):
    # Leave space for the Waybar exclusive zone, layer margins and panel padding.
    return max(1, min(348, width - 20)), max(1, min(404, height - 90))
