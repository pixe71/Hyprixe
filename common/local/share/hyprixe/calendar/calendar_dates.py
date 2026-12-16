"""Date formatting and month navigation for the calendar."""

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


def panel_size(width, height):
    # Leave space for the Waybar exclusive zone, layer margins and panel padding.
    return max(1, min(348, width - 20)), max(1, min(404, height - 90))
