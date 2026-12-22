from __future__ import annotations

import argparse
import csv
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone, time as dtime, date
from typing import List, Dict, Any, Tuple, Optional
from bisect import bisect_right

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
    event_id: str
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
# Helper loaders
# -----------------------------

def _csv_cell(value):
    # Event names, host fields and column labels come from an external export.
    if isinstance(value, str) and value.lstrip(" \t\r\n\ufeff").startswith(("=", "+", "-", "@")):
        return "'" + value
    return value


def parse_datetime_utc(dt_str: str) -> datetime:
    """Parse 'Start Date (UTC)' into a timezone-aware UTC datetime."""
    if not dt_str:
        raise ValueError("Missing Start Date (UTC)")
    dt = datetime.fromisoformat(dt_str)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    else:
        dt = dt.astimezone(timezone.utc)
    return dt


def load_blacklist(path: Optional[str]) -> List[str]:
    """Load blacklist: lines can be event names or Event Numbers."""
    if not path:
        return []
    items: List[str] = []
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                items.append(line)
    return items


def load_type_priorities(path: Optional[str]) -> Dict[str, float]:
    """
    Load type priority weights from a CSV-like file:
      Event Type,Weight
    Example:
      Board/Card Game,2.0
      Social Deduction Game,0.8
    """
    if not path:
        return {}
    weights: Dict[str, float] = {}
    with open(path, encoding="utf-8") as f:
        reader = csv.reader(f)
        for row in reader:
            if not row or row[0].startswith("#"):
                continue
            if len(row) < 2:
                continue
            etype = row[0].strip().lower()
            w_str = row[1].strip()
            if not etype or not w_str:
                continue
            try:
                w = float(w_str)
            except ValueError:
                continue
            weights[etype] = w
    return weights


def load_event_priorities(path: Optional[str]) -> Tuple[Dict[str, float], Dict[str, float]]:
    """
    Load event-specific priority multipliers from a CSV file with rows like:
      kind,key,weight
    where kind is 'name' or 'id'.

    Example:
      kind,key,weight
      name,Midwinter Mega Dungeon,3.0
      id,12345,5.0
    """
    name_weights: Dict[str, float] = {}
    id_weights: Dict[str, float] = {}
    if not path:
        return name_weights, id_weights

    with open(path, encoding="utf-8") as f:
        reader = csv.reader(f)
        first = True
        for row in reader:
            if not row or row[0].startswith("#"):
                continue
            if first and row[0].strip().lower() in {"kind", "type", "key_type"}:
                first = False
                continue
            first = False
            if len(row) < 3:
                continue
            kind = row[0].strip().lower()
            key = row[1].strip()
            w_str = row[2].strip()
            if not key or not w_str:
                continue
            try:
                w = float(w_str)
            except ValueError:
                continue

            if kind == "name":
                name_weights[key.lower()] = w
            elif kind == "id":
                id_weights[key] = w

    return name_weights, id_weights


def occupancy_multiplier(row: Dict[str, Any]) -> float:
    """
    Compute a priority multiplier based on Max Tickets and Sold Count:
    - Sold out => strong penalty (waitlist).
    - Otherwise, higher occupancy gets higher weight.
    """
    max_str = (row.get("Max Tickets") or "").strip()
    sold_str = (row.get("Sold Count") or "").strip()
    if not max_str or not sold_str:
        return 1.0
    try:
        max_tickets = int(float(max_str))
        sold = int(float(sold_str))
    except ValueError:
        return 1.0

    if max_tickets <= 0:
        return 1.0

    remaining = max_tickets - sold
    if remaining <= 0:
        # Sold out => waitlist only; deprioritize
        return 0.3

    occ = sold / max_tickets
    if occ < 0:
        occ = 0.0
    if occ > 1:
        occ = 1.0

    # Range ~0.5–1.5; higher occupancy gives more weight
    return 0.5 + occ


def load_events(
    csv_path: str,
    tz_name: str,
    priority_column: Optional[str],
    blacklist_items: Optional[List[str]],
    type_priority: Dict[str, float],
    name_priority: Dict[str, float],
    id_priority: Dict[str, float],
) -> Tuple[List[Event], List[str], str, timezone]:
    """
    Load events, apply:
    - blacklist by name or Event Number,
    - base priority (from column or 1.0),
    - type-based weights,
    - event-specific weights (name / id),
    - occupancy-based weights,
    and convert to local time.
    """
    events: List[Event] = []

    with open(csv_path, newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        headers = reader.fieldnames or []

        required_cols = ["Start Date (UTC)", "Duration (minutes)", "Event Name"]
        for col in required_cols:
            if col not in headers:
                raise RuntimeError(f"Required column {col!r} not found in CSV headers: {headers}")

        blacklist_items = blacklist_items or []
        blacklist_names = {b.lower() for b in blacklist_items}
        blacklist_ids = set(blacklist_items)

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

            event_id = (row.get("Event Number") or "").strip()

            # Blacklist by name or ID
            if name.lower() in blacklist_names:
                continue
            if event_id and event_id in blacklist_ids:
                continue

            start_str = row["Start Date (UTC)"]
            dur_str = row["Duration (minutes)"]
            if not start_str or not dur_str:
                continue

            start_utc = parse_datetime_utc(start_str)
            try:
                duration_minutes = int(float(dur_str))
            except ValueError:
                continue

            end_utc = start_utc + timedelta(minutes=duration_minutes)
            start_local = start_utc.astimezone(local_tz)
            end_local = end_utc.astimezone(local_tz)

            # Base priority
            pr = 1.0
            if priority_column and priority_column in headers:
                pr_str = (row.get(priority_column) or "").strip()
                if pr_str:
                    try:
                        pr *= float(pr_str)
                    except ValueError:
                        pass

            # Type-based priority
            event_type = (row.get("Event Type") or "").strip().lower()
            type_mult = type_priority.get(event_type, 1.0)
            pr *= type_mult

            # Event-specific priorities
            n_key = name.lower()
            if n_key in name_priority:
                pr *= name_priority[n_key]
            if event_id and event_id in id_priority:
                pr *= id_priority[event_id]

            # Sold-out / near-full logic
            pr *= occupancy_multiplier(row)

            events.append(
                Event(
                    row=row,
                    name=name,
                    event_id=event_id,
                    start_utc=start_utc,
                    end_utc=end_utc,
                    start_local=start_local,
                    end_local=end_local,
                    priority=pr,
                )
            )

    # Sort by end time for consistent behavior
    events.sort(key=lambda e: e.end_local)
    return events, headers, tz_effective, local_tz


# -----------------------------
# Lunch / Dinner breaks
# -----------------------------

def parse_break_time(s: str) -> Optional[dtime]:
    """
    Parse "HH:MM" into a time.
    'none' or 'off' disables that break.
    """
    s = s.strip()
    if not s or s.lower() in {"none", "off"}:
        return None
    try:
        return datetime.strptime(s, "%H:%M").time()
    except ValueError as exc:
        raise ValueError(f"Invalid time format {s!r}, expected HH:MM") from exc


def build_breaks_by_day(
    events: List[Event],
    local_tz,
    lunch_time: Optional[dtime],
    dinner_time: Optional[dtime],
) -> Dict[date, List[Break]]:
    """
    For each day with events, create 1-hour lunch/dinner breaks.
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
    Events that overlap Lunch/Dinner on their day are 'blocked'.
    They are not considered by the scheduler.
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
# Conflict-based dedup by name
# -----------------------------

def compute_conflict_counts(events: List[Event]) -> Dict[int, int]:
    """
    For each event, count how many OTHER events it overlaps (same day).
    More conflicts mean the event blocks more alternatives.
    """
    counts: Dict[int, int] = {id(ev): 0 for ev in events}
    # Sort by start time for local scanning
    by_start = sorted(events, key=lambda e: e.start_local)

    n = len(by_start)
    for i in range(n):
        a = by_start[i]
        for j in range(i + 1, n):
            b = by_start[j]
            if b.start_local.date() != a.start_local.date():
                # If days differ and list is sorted by start, no guarantee of grouping,
                # but overlap can't happen across days anyway.
                continue
            if b.start_local >= a.end_local:
                # No more overlaps with a on this day
                continue
            # Overlap on same day
            counts[id(a)] += 1
            counts[id(b)] += 1

    return counts


def collapse_duplicates_by_name(events: List[Event]) -> List[Event]:
    """
    Enforce 'at most one occurrence per Event Name', but choose the
    best time slot per name:
      - Higher priority is better.
      - Fewer conflicts is better (frees up more room for other events).
      - Earlier end as final tie-breaker.
    """
    conflict_counts = compute_conflict_counts(events)
    groups: Dict[str, List[Event]] = {}
    for ev in events:
        key = ev.name.lower()
        groups.setdefault(key, []).append(ev)

    result: List[Event] = []
    for _, group in groups.items():
        if len(group) == 1:
            result.append(group[0])
            continue

        best_ev: Optional[Event] = None
        best_score: Optional[float] = None

        for ev in group:
            c = conflict_counts.get(id(ev), 0)
            score = ev.priority / (1 + c)  # penalize heavy conflicts

            if best_ev is None:
                best_ev = ev
                best_score = score
                continue

            if score > best_score:
                best_ev = ev
                best_score = score
            elif score == best_score:
                # tie-break: higher raw priority, then earlier end
                if ev.priority > best_ev.priority:
                    best_ev = ev
                elif ev.priority == best_ev.priority and ev.end_local < best_ev.end_local:
                    best_ev = ev

        result.append(best_ev)

    return result


# -----------------------------
# Weighted interval scheduling
# -----------------------------

def weighted_interval_scheduling(events: List[Event], min_gap_minutes: int) -> List[Event]:
    """
    Weighted interval scheduling:
    - Maximizes total priority.
    - min_gap_minutes applies between events only (NOT around breaks).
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

    # DP arrays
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

    # Reconstruct solution
    result: List[Event] = []
    i = n - 1
    while i >= 0:
        if take[i]:
            result.append(events[i])
            i = p[i]
        else:
            i -= 1

    result.reverse()
    return result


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
    Write all remaining (non-blacklisted, non-break-overlapping, de-duplicated) events with:
    - Selected (1/0)
    - Local Start, Local End, Local Day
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
    Print full selected schedule + breaks.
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

    days = sorted({ev.start_local.date() for ev in selected_events_sorted} |
                  set(breaks_by_day.keys()))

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
# CLI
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
        help="Optional path to a text file with one Event Name OR Event Number per line to exclude",
    )
    parser.add_argument(
        "--priority-column",
        help="Optional CSV column name with base numeric priority (default: all 1.0)",
    )
    parser.add_argument(
        "--type-priority-file",
        help="Optional CSV file mapping Event Type to weight: 'Event Type,Weight'",
    )
    parser.add_argument(
        "--event-priority-file",
        help="Optional CSV file mapping specific events by name/id to weights: 'kind,key,weight'",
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

    blacklist_items = load_blacklist(args.blacklist_file)
    type_priority = load_type_priorities(args.type_priority_file)
    name_priority, id_priority = load_event_priorities(args.event_priority_file)
    lunch_time = parse_break_time(args.lunch_time)
    dinner_time = parse_break_time(args.dinner_time)

    events0, headers, tz_effective, local_tz = load_events(
        args.csv_path,
        args.timezone,
        priority_column=args.priority_column,
        blacklist_items=blacklist_items,
        type_priority=type_priority,
        name_priority=name_priority,
        id_priority=id_priority,
    )

    if not events0:
        print("No valid events found in the CSV (after applying blacklist).")
        return

    # Build breaks based on all (non-blacklisted) events
    breaks_by_day = build_breaks_by_day(events0, local_tz, lunch_time, dinner_time)

    # Block events overlapping lunch/dinner
    blocked_ids = compute_blocked_events_for_breaks(events0, breaks_by_day)
    events1 = [ev for ev in events0 if id(ev) not in blocked_ids]

    if not events1:
        print("All events conflict with breaks or were filtered; nothing left to schedule.")
        write_schedule([], [], headers, args.output)
        return

    # Deduplicate by name, picking best time slot per name
    events_all = collapse_duplicates_by_name(events1)

    # Weighted interval scheduling with gap between events
    selected = weighted_interval_scheduling(events_all, min_gap_minutes=args.min_gap)

    write_schedule(events_all, selected, headers, args.output)
    print_summary(selected, tz_effective, breaks_by_day)
    print(f"\nFull schedule written to: {args.output}")


if __name__ == "__main__":
    main()
