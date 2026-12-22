from __future__ import annotations

import argparse
import csv
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import List, Dict, Any, Tuple


@dataclass
class Event:
    """Represents a single convention event with parsed start/end times."""
    row: Dict[str, Any]
    start: datetime
    end: datetime


def _csv_cell(value):
    # Event names, host fields and column labels come from an external export.
    if isinstance(value, str) and value.lstrip(" \t\r\n\ufeff").startswith(("=", "+", "-", "@")):
        return "'" + value
    return value


def parse_datetime(dt_str: str) -> datetime:
    """
    Parse the Start Date (UTC) string from the CSV.
    tabletop.events exports ISO-like strings, e.g. '2026-01-08T15:00:00'.
    """
    if not dt_str:
        raise ValueError("Missing Start Date (UTC)")
    try:
        return datetime.fromisoformat(dt_str)
    except Exception as exc:
        raise ValueError(f"Could not parse datetime: {dt_str!r}") from exc


def load_events(csv_path: str) -> Tuple[List[Event], List[str]]:
    """Load events from the tabletop.events CSV export."""
    events: List[Event] = []
    with open(csv_path, newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        headers = reader.fieldnames or []

        required_cols = ["Start Date (UTC)", "Duration (minutes)"]
        for col in required_cols:
            if col not in headers:
                raise RuntimeError(f"Required column {col!r} not found in CSV headers: {headers}")

        for row in reader:
            start_str = row["Start Date (UTC)"]
            dur_str = row["Duration (minutes)"]

            # Skip rows without a start or duration
            if not start_str or not dur_str:
                continue

            start = parse_datetime(start_str)

            try:
                duration_minutes = int(float(dur_str))
            except ValueError:
                # If duration is malformed, skip this event
                continue

            end = start + timedelta(minutes=duration_minutes)

            events.append(Event(row=row, start=start, end=end))

    # Sort by end time ascending (needed for the greedy algorithm)
    events.sort(key=lambda e: e.end)
    return events, headers


def select_max_events(events: List[Event], min_gap_minutes: int = 0) -> List[Event]:
    """
    Greedy interval scheduling:
    - Assumes 'events' is sorted by end time ascending.
    - Picks the maximum number of non-overlapping events.
    - min_gap_minutes can enforce a buffer between events.
    """
    selected: List[Event] = []
    gap = timedelta(minutes=min_gap_minutes)
    last_end: datetime | None = None

    for event in events:
        if last_end is None or event.start >= last_end + gap:
            selected.append(event)
            last_end = event.end

    return selected


def write_schedule(
    all_events: List[Event],
    selected_events: List[Event],
    headers: List[str],
    output_path: str,
) -> None:
    """
    Write out a new CSV with all original columns plus:
      - Selected (1/0)
      - Start Parsed
      - End Parsed
      - Day (YYYY-MM-DD)
    """
    selected_set = {id(e) for e in selected_events}

    extra_cols = ["Selected", "Start Parsed", "End Parsed", "Day"]
    out_headers = headers + [c for c in extra_cols if c not in headers]

    with open(output_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=out_headers)
        writer.writerow({key: _csv_cell(key) for key in writer.fieldnames})

        for ev in all_events:
            row = dict(ev.row)  # copy original
            row["Selected"] = 1 if id(ev) in selected_set else 0
            row["Start Parsed"] = ev.start.isoformat(sep=" ")
            row["End Parsed"] = ev.end.isoformat(sep=" ")
            row["Day"] = ev.start.date().isoformat()
            writer.writerow({key: _csv_cell(value) for key, value in row.items()})


def print_summary(selected_events: List[Event]) -> None:
    """Print a quick human-readable summary to the console."""
    if not selected_events:
        print("No events selected.")
        return

    selected_events_sorted = sorted(selected_events, key=lambda e: e.start)
    first_start = selected_events_sorted[0].start
    last_end = selected_events_sorted[-1].end
    days = sorted({ev.start.date() for ev in selected_events_sorted})

    print(f"Selected {len(selected_events)} events.")
    print(f"From {first_start} to {last_end} ({len(days)} day(s): {', '.join(map(str, days))})")
    print()
    print("Sample of your schedule:")
    last_day = None
    for ev in selected_events_sorted[:25]:  # just show first 25 lines
        day = ev.start.date()
        if day != last_day:
            print(f"\n=== {day} ===")
            last_day = day
        name = ev.row.get("Event Name", "(Unnamed)")
        room = ev.row.get("Room", "")
        start_local = ev.start.strftime("%H:%M")
        end_local = ev.end.strftime("%H:%M")
        print(f"{start_local}-{end_local}  {name}  [{room}]")

    if len(selected_events_sorted) > 25:
        print("\n... (rest of schedule is in the output CSV)")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Build an optimal, non-overlapping schedule from a tabletop.events CSV export."
    )
    parser.add_argument(
        "csv_path",
        help="Path to the tabletop.events CSV export (e.g. midwinter-gaming-convention-2026-schedule.csv)",
    )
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

    args = parser.parse_args()

    events, headers = load_events(args.csv_path)
    if not events:
        print("No valid events found in the CSV.")
        return

    selected = select_max_events(events, min_gap_minutes=args.min_gap)
    write_schedule(events, selected, headers, args.output)
    print_summary(selected)
    print(f"\nFull schedule written to: {args.output}")


if __name__ == "__main__":
    main()
