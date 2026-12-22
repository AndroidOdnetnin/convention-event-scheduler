from __future__ import annotations

import argparse
import csv
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import List, Dict, Any, Tuple, Optional

# Python 3.9+ standard library
try:
    from zoneinfo import ZoneInfo
except ImportError:
    ZoneInfo = None  # type: ignore


@dataclass
class Event:
    row: Dict[str, Any]
    name: str
    start_utc: datetime
    end_utc: datetime
    start_local: datetime
    end_local: datetime


def _csv_cell(value):
    # Event names, host fields and column labels come from an external export.
    if isinstance(value, str) and value.lstrip(" \t\r\n\ufeff").startswith(("=", "+", "-", "@")):
        return "'" + value
    return value


def parse_datetime_utc(dt_str: str) -> datetime:
    """
    Parse datetime string as UTC-aware datetime.
    tabletop.events typically exports ISO-like timestamps.
    """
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
    blacklist: Optional[List[str]] = None,
) -> Tuple[List[Event], List[str], str]:
    """
    Load events from CSV, convert times to local timezone,
    and apply blacklist filtering.
    """
    events: List[Event] = []
    with open(csv_path, newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        headers = reader.fieldnames or []

        required_cols = ["Start Date (UTC)", "Duration (minutes)", "Event Name"]
        for col in required_cols:
            if col not in headers:
                raise RuntimeError(f"Required column {col!r} not found in CSV headers: {headers}")

        # Normalize blacklist for case-insensitive exact-name matches
        blacklist_set = {name.strip().lower() for name in (blacklist or []) if name.strip()}

        # Timezone handling
        if ZoneInfo is None:
            # Fallback if zoneinfo isn't available; stay in UTC
            local_tz = timezone.utc
            tz_effective = "UTC"
        else:
            local_tz = ZoneInfo(tz_name)
            tz_effective = tz_name

        for row in reader:
            name = (row.get("Event Name") or "").strip()
            if not name:
                continue

            # Blacklist filter by exact event name (case-insensitive)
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

            # Convert to local timezone for readability
            start_local = start_utc.astimezone(local_tz)
            end_local = end_utc.astimezone(local_tz)

            events.append(Event(
                row=row,
                name=name,
                start_utc=start_utc,
                end_utc=end_utc,
                start_local=start_local,
                end_local=end_local,
            ))

    # Sort by local end time (equivalent to UTC for overlap logic)
    events.sort(key=lambda e: e.end_local)
    return events, headers, tz_effective


def select_max_events(
    events: List[Event],
    min_gap_minutes: int = 0,
    disallow_duplicate_names: bool = True,
) -> List[Event]:
    """
    Greedy interval scheduling using local times:
    - Events are already sorted by end_local.
    - Picks the max number of non-overlapping events.
    - Optionally enforces a minimum gap between events.
    - Optionally disallows multiple events with the same name.
    """
    selected: List[Event] = []
    gap = timedelta(minutes=min_gap_minutes)
    last_end: Optional[datetime] = None
    selected_names = set()

    for event in events:
        name_key = event.name.lower()

        # Disallow duplicates of the same event name in the chosen schedule
        if disallow_duplicate_names and name_key in selected_names:
            continue

        if last_end is None or event.start_local >= last_end + gap:
            selected.append(event)
            last_end = event.end_local
            if disallow_duplicate_names:
                selected_names.add(name_key)

    return selected


def write_schedule(
    all_events: List[Event],
    selected_events: List[Event],
    headers: List[str],
    output_path: str,
) -> None:
    """
    Write out a new CSV with:
    - All original columns
    - Selected (1/0)
    - Local Start, Local End, Local Day
    """
    selected_set = {id(e) for e in selected_events}

    extra_cols = ["Selected", "Local Start", "Local End", "Local Day"]
    out_headers = headers + [c for c in extra_cols if c not in headers]

    with open(output_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=out_headers)
        writer.writerow({key: _csv_cell(key) for key in writer.fieldnames})

        for ev in all_events:
            row = dict(ev.row)  # copy original row
            row["Selected"] = 1 if id(ev) in selected_set else 0
            row["Local Start"] = ev.start_local.isoformat(sep=" ")
            row["Local End"] = ev.end_local.isoformat(sep=" ")
            row["Local Day"] = ev.start_local.date().isoformat()
            writer.writerow({key: _csv_cell(value) for key, value in row.items()})


def print_summary(selected_events: List[Event], tz_name: str) -> None:
    """
    Print the full schedule in local time to the terminal.
    """
    if not selected_events:
        print("No events selected.")
        return

    selected_events_sorted = sorted(selected_events, key=lambda e: e.start_local)
    first_start = selected_events_sorted[0].start_local
    last_end = selected_events_sorted[-1].end_local
    days = sorted({ev.start_local.date() for ev in selected_events_sorted})

    print(f"Selected {len(selected_events)} events.")
    print(f"Timezone: {tz_name}")
    print(f"From {first_start} to {last_end} ({len(days)} day(s): {', '.join(map(str, days))})")
    print()
    print("Full schedule:")

    last_day = None
    for ev in selected_events_sorted:
        day = ev.start_local.date()
        if day != last_day:
            print(f"\n=== {day} ===")
            last_day = day
        name = ev.name
        room = ev.row.get("Room", "")
        start_local = ev.start_local.strftime("%H:%M")
        end_local = ev.end_local.strftime("%H:%M")
        print(f"{start_local}-{end_local}  {name}  [{room}]")


def load_blacklist(path: Optional[str]) -> List[str]:
    """
    Load a blacklist file: one event name per line.
    Matching is exact (case-insensitive) on Event Name.
    """
    if not path:
        return []
    names: List[str] = []
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                names.append(line)
    return names


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Build an optimal, non-overlapping schedule from a tabletop.events CSV export."
    )
    parser.add_argument("csv_path", help="Path to the tabletop.events CSV export")
    parser.add_argument(
        "-o", "--output",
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

    args = parser.parse_args()

    blacklist = load_blacklist(args.blacklist_file)
    events, headers, tz_effective = load_events(args.csv_path, args.timezone, blacklist)

    if not events:
        print("No valid events found in the CSV (after applying blacklist).")
        return

    selected = select_max_events(
        events,
        min_gap_minutes=args.min_gap,
        disallow_duplicate_names=True,
    )

    write_schedule(events, selected, headers, args.output)
    print_summary(selected, tz_effective)
    print(f"\nFull schedule written to: {args.output}")


if __name__ == "__main__":
    main()
