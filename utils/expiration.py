"""
Expiration date utilities for the options data collection pipeline.

When the current date coincides with an expiration date, data collection
should skip today's expiration and begin from the next available one.
This module centralizes that logic so find_near_delta_puts.py,
upload_to_sheet.py, and atm_straddle.py all share the same behavior.
"""

from datetime import datetime, timedelta


def is_today_an_expiration(exp_date_str: str) -> bool:
    """Return True if *exp_date_str* (YYYY-MM-DD) matches today's date."""
    today = datetime.now().date()
    try:
        exp = datetime.strptime(exp_date_str, '%Y-%m-%d').date()
    except (ValueError, TypeError):
        return False
    return exp == today


def next_available_expiration(exp_date_str: str, available_dates: list[str] | None = None) -> str | None:
    """Given an expiration date string, return the next *non-today* expiration.

    If *exp_date_str* is today, skip it and return the next available date.
    When *available_dates* is provided (sorted YYYY-MM-DD strings), pick the
    next one after today.  Otherwise fall back to adding 7 days.

    Returns None when no next date could be determined.
    """
    if not is_today_an_expiration(exp_date_str):
        return exp_date_str

    if available_dates:
        today_str = datetime.now().date().isoformat()
        for d in available_dates:
            if d > today_str:
                return d
    else:
        today = datetime.now().date()
        fallback = (today + timedelta(days=7)).isoformat()
        return fallback

    return None


def next_friday_skip_today(skip: int = 0) -> datetime:
    """Return the Nth Friday from today, skipping today if it IS Friday.

    This is the drop-in replacement for the ad-hoc *next_friday* helpers in
    find_near_delta_puts.py and upload_to_sheet.py.
    """
    today = datetime.now()
    days_until_friday = (4 - today.weekday()) % 7

    # If today is Friday, always advance to next week
    if days_until_friday == 0:
        target = today + timedelta(days=7)
    else:
        target = today + timedelta(days=days_until_friday)

    return target + timedelta(weeks=skip)


def _week_key(day):
    iso = day.isocalendar()
    return (iso[0], iso[1])


def resolve_friday_expiration(target: datetime, available_dates: list[str] | None,
                              today: datetime | None = None) -> datetime:
    """Return a listed expiration for a calendar Friday.

    Uses *target* when that Friday is listed and still in the future.
    When the Friday is missing (exchange holiday), uses the last listed
    expiration in the same ISO week that is still after today. Otherwise
    uses the next week's last listed expiration.
    """
    if not available_dates:
        return target

    target_day = target.date()
    today_day = (today or datetime.now()).date()
    listed = []
    for raw in available_dates:
        try:
            listed.append(datetime.strptime(raw, '%Y-%m-%d').date())
        except (ValueError, TypeError):
            continue
    if not listed:
        return target

    if target_day in listed and target_day > today_day:
        return datetime.combine(target_day, target.time())

    target_week = _week_key(target_day)
    same_week = [
        day for day in listed
        if _week_key(day) == target_week and today_day < day <= target_day
    ]
    if same_week:
        return datetime.combine(max(same_week), target.time())

    endings = {}
    for day in listed:
        if day <= today_day:
            continue
        key = _week_key(day)
        if key not in endings or day > endings[key]:
            endings[key] = day
    future = [day for key, day in endings.items() if key > target_week]
    if future:
        return datetime.combine(min(future), target.time())

    return target
