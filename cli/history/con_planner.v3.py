from __future__ import annotations

import argparse
import csv
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone, time as dtime, date
from typing import List, Dict, Any, Tuple, Optional

try:
    from zoneinfo import ZoneInfo
except ImportError:
    ZoneInfo = None  # type: ignore


# -----------------------------
# Data models
# -----------------------------

@dataclass
class Event:
    row: Dict[str, Any]
    name: str
    start_utc: datetime
    end_utc: datetime
    start_local: datetime
    end_local: datetime
    priority: float


@dataclass
class Break:
    label: str  # e.g. "Lunch", "Dinner"
    start_local: datetime
    end_local: datetime


# -----------------------------
# Parsing & loading
# -----------------------------

def _csv_cell(value):
    # Event names, host fields and column labels come from an external export.
    if isinstance(value, str) and value.lstrip(" \t\r\n\ufeff").startswith(("=", "+", "-", "@")):
        return "'" + value
    return value


def parse_datetime_utc(dt_str: str) -> datetime:
    """Parse a 'Start Date (UTC)' string into a timezone-aware UTC datetime."""
    if not dt_str:
        raise ValueError("Missing Start Date (UTC)")
    dt = datetime.fromisoformat(dt_str)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    else:
        dt = dt.astimezone(timezone.utc)
    return dt


def load_events(
    csv_path: str,
    tz_name: str,
    priority_column: Optional[str] = None,
    blacklist: Optional[List[str]] = None,
) -> Tuple[List[Event], List[str], str, timezone]:
    """
    Load events from the tabletop.events CSV, convert to local time,
    apply blacklist, and attach priorities.
    """
    events: List[Event] = []

    with open(csv_path, newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        headers = reader.fieldnames or []

        required_cols = ["Start Date (UTC)", "Duration (minutes)", "Event Name"]
        for col in required_cols:
            if col not in headers:
                raise RuntimeError(f"Required column {col!r} not found in CSV headers: {headers}")

        # Blacklist is case-insensitive on Event Name
        blacklist_set = {name.strip().lower() for name in (blacklist or []) if name.strip()}

        # Timezone
        if ZoneInfo is None:
            local_tz = timezone.utc
            tz_effective = "UTC"
        else:
            local_tz = ZoneInfo(tz_name)
            tz_effective = tz_name

        for row in reader:
            name = (row.get("Event Name") or "").strip()
            if not name:
                continue

            # Skip blacklisted events entirely
            if blacklist_set and name.lower() in blacklist_set:
                continue

            start_str = row["Start Date (UTC)"]
            dur_str = row["Duration (minutes)"]
            if not start_str or not dur_str:
                continue

            start_utc = parse_datetime_utc(start_str)
            try:
                duration_minutes = int(float(dur_str))
            except ValueError:
                # Malformed duration, skip
                continue

            end_utc = start_utc + timedelta(minutes=duration_minutes)

            # Convert to local time for readability & scheduling
            start_local = start_utc.astimezone(local_tz)
            end_local = end_utc.astimezone(local_tz)

            # Priority (default 1.0)
            pr = 1.0
            if priority_column and priority_column in headers:
                pr_str = (row.get(priority_column) or "").strip()
                if pr_str:
                    try:
                        pr = float(pr_str)
                    except ValueError:
                        pr = 1.0

            events.append(
                Event(
                    row=row,
                    name=name,
                    start_utc=start_utc,
                    end_utc=end_utc,
                    start_local=start_local,
                    end_local=end_local,
                    priority=pr,
                )
            )

    # Sort by end time, which is useful later
    events.sort(key=lambda e: e.end_local)
    return events, headers, tz_effective, local_tz


def collapse_duplicates_by_name(events: List[Event]) -> List[Event]:
    """
    Enforce "no duplicates by Event Name":
    - Group by name (case-insensitive).
    - Keep the variant with highest priority; if tied, keep the one that ends earliest.
    """
    best_by_name: Dict[str, Event] = {}

    for ev in events:
        key = ev.name.lower()
        existing = best_by_name.get(key)
        if existing is None:
            best_by_name[key] = ev
        else:
            if ev.priority > existing.priority:
                best_by_name[key] = ev
            elif ev.priority == existing.priority and ev.end_local < existing.end_local:
                best_by_name[key] = ev

    return list(best_by_name.values())


# -----------------------------
# Breaks (lunch & dinner)
# -----------------------------

def build_breaks_by_day(
    events: List[Event],
    local_tz,
    lunch_time: Optional[dtime],
    dinner_time: Optional[dtime],
) -> Dict[date, List[Break]]:
    """
    For each day that has at least one event, create a 1-hour lunch and/or dinner break.
    Times are local to the convention timezone.
    """
    days = {ev.start_local.date() for ev in events}
    breaks_by_day: Dict[date, List[Break]] = {}

    for day in sorted(days):
        day_breaks: List[Break] = []

        if lunch_time:
            start = datetime.combine(day, lunch_time, tzinfo=local_tz)
            end = start + timedelta(hours=1)
            day_breaks.append(Break("Lunch", start, end))

        if dinner_time:
            start = datetime.combine(day, dinner_time, tzinfo=local_tz)
            end = start + timedelta(hours=1)
            day_breaks.append(Break("Dinner", start, end))

        if day_breaks:
            breaks_by_day[day] = day_breaks

    return breaks_by_day


def overlaps_break(ev: Event, breaks: List[Break]) -> bool:
    """Check if an event overlaps any break on its day."""
    for br in breaks:
        if not (ev.end_local <= br.start_local or ev.start_local >= br.end_local):
            return True
    return False


def compute_blocked_events_for_breaks(
    events: List[Event],
    breaks_by_day: Dict[date, List[Break]],
) -> set:
    """
    Events that overlap Lunch/Dinner on their day are 'blocked' and
    will not be considered by the scheduler.
    """
    blocked = set()
    for ev in events:
        bs = breaks_by_day.get(ev.start_local.date())
        if not bs:
            continue
        if overlaps_break(ev, bs):
            blocked.add(id(ev))
    return blocked


# -----------------------------
# Weighted interval scheduling
# -----------------------------

from bisect import bisect_right


def weighted_interval_scheduling(events: List[Event], min_gap_minutes: int) -> List[Event]:
    """
    Weighted interval scheduling with an optional gap between events.
    - Maximizes total priority, not just number of events.
    - 'events' should be a list of non-blocked, de-duplicated events.
    - min_gap_minutes is enforced only between events (NOT around lunch/dinner).
    """
    n = len(events)
    if n == 0:
        return []

    # Sort by end time
    events = sorted(events, key=lambda e: e.end_local)

    gap = timedelta(minutes=min_gap_minutes)
    end_with_gap = [ev.end_local + gap for ev in events]

    # p[i] = index of last event that finishes (with gap) before events[i] starts
    p = [-1] * n
    for i in range(n):
        start_i = events[i].start_local
        j = bisect_right(end_with_gap, start_i, 0, i) - 1
        p[i] = j

    # DP over intervals
    dp = [0.0] * n
    take = [False] * n

    for i in range(n):
        incl = events[i].priority
        if p[i] != -1:
            incl += dp[p[i]]

        excl = dp[i - 1] if i > 0 else 0.0

        if incl > excl:
            dp[i] = incl
            take[i] = True
        else:
            dp[i] = excl
            take[i] = False

    # Reconstruct chosen set
    res: List[Event] = []
    i = n - 1
    while i >= 0:
        if take[i]:
            res.append(events[i])
            i = p[i]
        else:
            i -= 1

    res.reverse()
    return res


# -----------------------------
# Output
# -----------------------------

def write_schedule(
    events_all: List[Event],
    selected_events: List[Event],
    headers: List[str],
    output_path: str,
) -> None:
    """
    Write all (non-blacklisted, de-duplicated) events with:
    - Selected (1/0)
    - Local Start / Local End / Local Day
    - Priority
    """
    selected_ids = {id(e) for e in selected_events}

    extra_cols = ["Selected", "Local Start", "Local End", "Local Day", "Priority"]
    out_headers = headers + [c for c in extra_cols if c not in headers]

    with open(output_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=out_headers)
        writer.writerow({key: _csv_cell(key) for key in writer.fieldnames})

        for ev in events_all:
            row = dict(ev.row)
            row["Selected"] = 1 if id(ev) in selected_ids else 0
            row["Local Start"] = ev.start_local.isoformat(sep=" ")
            row["Local End"] = ev.end_local.isoformat(sep=" ")
            row["Local Day"] = ev.start_local.date().isoformat()
            row["Priority"] = ev.priority
            writer.writerow({key: _csv_cell(value) for key, value in row.items()})


def print_summary(
    selected_events: List[Event],
    tz_name: str,
    breaks_by_day: Dict[date, List[Break]],
) -> None:
    """
    Print the full selected schedule plus lunch/dinner breaks to the terminal.
    """
    if not selected_events and not breaks_by_day:
        print("No events selected.")
        return

    selected_events_sorted = sorted(selected_events, key=lambda e: e.start_local)

    if selected_events_sorted:
        first_start = selected_events_sorted[0].start_local
        last_end = selected_events_sorted[-1].end_local
        print(f"Selected {len(selected_events)} events.")
        print(f"Timezone: {tz_name}")
        print(f"Approx schedule range: {first_start} to {last_end}")
    else:
        print(f"No events selected, but breaks are scheduled. Timezone: {tz_name}")

    print()
    print("Full schedule including breaks:")

    days = sorted({ev.start_local.date() for ev in selected_events_sorted} | set(breaks_by_day.keys()))

    for day in days:
        print(f"\n=== {day} ===")
        items = []

        for ev in selected_events_sorted:
            if ev.start_local.date() == day:
                items.append(("event", ev.start_local, ev.end_local, ev))

        for br in breaks_by_day.get(day, []):
            items.append(("break", br.start_local, br.end_local, br))

        items.sort(key=lambda x: x[1])

        for kind, start, end, obj in items:
            start_str = start.strftime("%H:%M")
            end_str = end.strftime("%H:%M")
            if kind == "event":
                ev: Event = obj
                room = ev.row.get("Room", "")
                print(f"{start_str}-{end_str}  {ev.name}  [{room}]")
            else:
                br: Break = obj
                print(f"{start_str}-{end_str}  *** {br.label} Break ***")


# -----------------------------
# Blacklist & time parsing
# -----------------------------

def load_blacklist(path: Optional[str]) -> List[str]:
    """Load blacklist file: one Event Name per line."""
    if not path:
        return []
    names: List[str] = []
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                names.append(line)
    return names


def parse_break_time(s: str) -> Optional[dtime]:
    """
    Parse "HH:MM" into a time object.
    Special values: 'none', 'off', '' => disables that break.
    """
    s = s.strip()
    if not s or s.lower() in {"none", "off"}:
        return None
    try:
        return datetime.strptime(s, "%H:%M").time()
    except ValueError as exc:
        raise ValueError(f"Invalid time format {s!r}, expected HH:MM") from exc


# -----------------------------
# CLI entry point
# -----------------------------

def main() -> None:
    parser = argparse.ArgumentParser(
        description="Build an optimal, non-overlapping schedule from a tabletop.events CSV export."
    )
    parser.add_argument("csv_path", help="Path to the tabletop.events CSV export")
    parser.add_argument(
        "-o",
        "--output",
        default="optimal_schedule.csv",
        help="Path for the output CSV with Selected flag (default: optimal_schedule.csv)",
    )
    parser.add_argument(
        "--min-gap",
        type=int,
        default=0,
        help="Minimum gap in minutes between events (default: 0)",
    )
    parser.add_argument(
        "--timezone",
        default="America/Chicago",
        help="IANA timezone name for local times (default: America/Chicago)",
    )
    parser.add_argument(
        "--blacklist-file",
        help="Optional path to a text file with one Event Name per line to exclude",
    )
    parser.add_argument(
        "--priority-column",
        help="Optional CSV column name containing numeric priority weights (default: all 1.0)",
    )
    parser.add_argument(
        "--lunch-time",
        default="12:00",
        help="Local time for a 1-hour lunch break (HH:MM, 'none' to disable). Default: 12:00",
    )
    parser.add_argument(
        "--dinner-time",
        default="18:00",
        help="Local time for a 1-hour dinner break (HH:MM, 'none' to disable). Default: 18:00",
    )

    args = parser.parse_args()

    blacklist = load_blacklist(args.blacklist_file)
    lunch_time = parse_break_time(args.lunch_time)
    dinner_time = parse_break_time(args.dinner_time)

    events, headers, tz_effective, local_tz = load_events(
        args.csv_path,
        args.timezone,
        priority_column=args.priority_column,
        blacklist=blacklist,
    )

    if not events:
        print("No valid events found in the CSV (after applying blacklist).")
        return

    # Enforce "no duplicates by name"
    events_all = collapse_duplicates_by_name(events)

    # Build per-day lunch/dinner breaks
    breaks_by_day = build_breaks_by_day(events_all, local_tz, lunch_time, dinner_time)

    # Block events that overlap the breaks
    blocked_ids = compute_blocked_events_for_breaks(events_all, breaks_by_day)
    candidates = [ev for ev in events_all if id(ev) not in blocked_ids]

    if not candidates:
        print("All events conflict with breaks or were filtered; nothing left to schedule.")
        write_schedule(events_all, [], headers, args.output)
        return

    # Weighted interval scheduling with optional min-gap
    selected = weighted_interval_scheduling(candidates, min_gap_minutes=args.min_gap)

    # Write CSV + print schedule
    write_schedule(events_all, selected, headers, args.output)
    print_summary(selected, tz_effective, breaks_by_day)
    print(f"\nFull schedule written to: {args.output}")


if __name__ == "__main__":
    main()
