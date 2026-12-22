from __future__ import annotations

import argparse
import csv
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone, time as dtime, date
from typing import List, Dict, Any, Tuple, Optional, Set
from bisect import bisect_right
import itertools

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
    locked: bool = False


@dataclass
class Break:
    label: str
    start_local: datetime
    end_local: datetime


@dataclass
class BlockConfig:
    label: str
    window: Tuple[dtime, dtime]
    duration_minutes: int


# -----------------------------
# Basic parsing helpers
# -----------------------------

def _csv_cell(value):
    # Event names, host fields and column labels come from an external export.
    if isinstance(value, str) and value.lstrip(" \t\r\n\ufeff").startswith(("=", "+", "-", "@")):
        return "'" + value
    return value


def parse_datetime_utc(dt_str: str) -> datetime:
    if not dt_str:
        raise ValueError("Missing Start Date (UTC)")
    dt = datetime.fromisoformat(dt_str)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    else:
        dt = dt.astimezone(timezone.utc)
    return dt


def parse_time(s: str) -> dtime:
    s = s.strip()
    return datetime.strptime(s, "%H:%M").time()


def parse_window(s: str) -> Optional[Tuple[dtime, dtime]]:
    """
    Parse "HH:MM-HH:MM" into a (start,end) window.
    'none' or 'off' or '' => disable.
    """
    s = s.strip()
    if not s or s.lower() in {"none", "off"}:
        return None
    parts = s.split("-")
    if len(parts) != 2:
        raise ValueError(f"Invalid window format {s!r}, expected HH:MM-HH:MM or 'none'")
    start = parse_time(parts[0])
    end = parse_time(parts[1])
    if end <= start:
        raise ValueError(f"Window end must be after start: {s!r}")
    return start, end


# -----------------------------
# Config loaders
# -----------------------------

def load_blacklist(path: Optional[str]) -> List[str]:
    if not path:
        return []
    items: List[str] = []
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                items.append(line)
    return items


def load_registered_ids(path: Optional[str]) -> Set[str]:
    if not path:
        return set()
    ids: Set[str] = set()
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                ids.add(line)
    return ids


def load_type_priorities(path: Optional[str]) -> Dict[str, float]:
    """
    CSV: Event Type,Weight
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
    CSV: kind,key,weight   (kind is 'name' or 'id')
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


def load_host_priorities(path: Optional[str]) -> Dict[str, float]:
    """
    CSV: Host Name,Weight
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
            host = row[0].strip().lower()
            w_str = row[1].strip()
            if not host or not w_str:
                continue
            try:
                w = float(w_str)
            except ValueError:
                continue
            weights[host] = w
    return weights


def load_age_priorities(path: Optional[str]) -> Dict[str, float]:
    """
    CSV: Age Range,Weight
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
            age = row[0].strip().lower()
            w_str = row[1].strip()
            if not age or not w_str:
                continue
            try:
                w = float(w_str)
            except ValueError:
                continue
            weights[age] = w
    return weights


def load_con_hours(path: Optional[str]) -> Dict[date, Tuple[dtime, dtime]]:
    """
    CSV: Date,Start,End
    Date is YYYY-MM-DD, times HH:MM.
    """
    if not path:
        return {}
    hours: Dict[date, Tuple[dtime, dtime]] = {}
    with open(path, encoding="utf-8") as f:
        reader = csv.DictReader(f)
        required = {"Date", "Start", "End"}
        if not required.issubset(set(reader.fieldnames or [])):
            raise RuntimeError(f"Convention hours file must have columns: {required}")
        for row in reader:
            d_str = (row.get("Date") or "").strip()
            s_str = (row.get("Start") or "").strip()
            e_str = (row.get("End") or "").strip()
            if not d_str or not s_str or not e_str:
                continue
            try:
                day = datetime.strptime(d_str, "%Y-%m-%d").date()
            except ValueError:
                continue
            try:
                start = parse_time(s_str)
                end = parse_time(e_str)
            except ValueError:
                continue
            if end <= start:
                continue
            hours[day] = (start, end)
    return hours


def load_blocks(path: Optional[str]) -> Dict[date, List[BlockConfig]]:
    """
    CSV: Label,Date,Start,End,DurationMinutes
    Date: YYYY-MM-DD, times: HH:MM
    DurationMinutes: integer > 0
    """
    blocks_by_day: Dict[date, List[BlockConfig]] = {}
    if not path:
        return blocks_by_day

    with open(path, encoding="utf-8") as f:
        reader = csv.DictReader(f)
        required = {"Label", "Date", "Start", "End", "DurationMinutes"}
        if not required.issubset(set(reader.fieldnames or [])):
            raise RuntimeError(f"Block file must have columns: {required}")
        for row in reader:
            label = (row.get("Label") or "").strip()
            d_str = (row.get("Date") or "").strip()
            s_str = (row.get("Start") or "").strip()
            e_str = (row.get("End") or "").strip()
            dur_str = (row.get("DurationMinutes") or "").strip()
            if not label or not d_str or not s_str or not e_str or not dur_str:
                continue
            try:
                day = datetime.strptime(d_str, "%Y-%m-%d").date()
                start_t = parse_time(s_str)
                end_t = parse_time(e_str)
                duration = int(dur_str)
            except Exception:
                continue
            if end_t <= start_t or duration <= 0:
                continue
            cfg = BlockConfig(label=label, window=(start_t, end_t), duration_minutes=duration)
            blocks_by_day.setdefault(day, []).append(cfg)

    return blocks_by_day


# -----------------------------
# Priority multipliers
# -----------------------------

def occupancy_multiplier(row: Dict[str, Any]) -> float:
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
        return 0.3  # sold out / waitlist only

    occ = sold / max_tickets
    occ = max(0.0, min(1.0, occ))
    return 0.5 + occ  # 0.5–1.5


def host_multiplier(row: Dict[str, Any], host_weights: Dict[str, float]) -> float:
    if not host_weights:
        return 1.0
    hosts_str = (row.get("Host Names") or "").strip()
    if not hosts_str:
        return 1.0

    mult = 1.0
    for token in hosts_str.split(","):
        h = token.strip().lower()
        if not h:
            continue
        if h in host_weights:
            mult = max(mult, host_weights[h])
    return mult


def age_multiplier(row: Dict[str, Any], age_weights: Dict[str, float]) -> float:
    if not age_weights:
        return 1.0
    age = (row.get("Age Range") or "").strip().lower()
    if not age:
        return 1.0
    return age_weights.get(age, 1.0)


def price_multiplier(row: Dict[str, Any], scale: float) -> float:
    """
    More expensive => less appealing.
    multiplier = 1 / (1 + scale * price)
    """
    if scale <= 0:
        return 1.0

    price_str = (row.get("Price") or "").strip()
    if not price_str:
        return 1.0

    raw = price_str.replace("$", "").strip()
    if not raw:
        return 1.0
    token = raw.split()[0]
    try:
        price = float(token)
    except ValueError:
        return 1.0

    if price <= 0:
        return 1.0

    return 1.0 / (1.0 + scale * price)


# -----------------------------
# Event loader (with time filters)
# -----------------------------

def load_events(
    csv_path: str,
    tz_name: str,
    priority_column: Optional[str],
    blacklist_items: Optional[List[str]],
    registered_ids: Set[str],
    type_priority: Dict[str, float],
    name_priority: Dict[str, float],
    id_priority: Dict[str, float],
    host_priority: Dict[str, float],
    age_priority: Dict[str, float],
    price_scale: float,
    locked_boost: float,
    day_window: Optional[Tuple[dtime, dtime]],
    day_earliest: Optional[dtime],
    day_latest: Optional[dtime],
    con_hours: Dict[date, Tuple[dtime, dtime]],
) -> Tuple[List[Event], List[str], str, timezone]:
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

            # blacklist by name or ID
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

            allowed = True

            # convention hours limit, per-day
            ch = con_hours.get(start_local.date())
            if ch is not None:
                ch_start, ch_end = ch
                cs = datetime.combine(start_local.date(), ch_start, tzinfo=local_tz)
                ce = datetime.combine(start_local.date(), ch_end, tzinfo=local_tz)
                if start_local < cs or end_local > ce:
                    allowed = False

            # global daily window / earliest / latest
            if allowed:
                if day_window is not None:
                    w_start, w_end = day_window
                    ws = datetime.combine(start_local.date(), w_start, tzinfo=local_tz)
                    we = datetime.combine(start_local.date(), w_end, tzinfo=local_tz)
                    if start_local < ws or end_local > we:
                        allowed = False
                else:
                    if day_earliest is not None and start_local.time() < day_earliest:
                        allowed = False
                    if day_latest is not None and end_local.time() > day_latest:
                        allowed = False

            if not allowed:
                continue

            locked = event_id in registered_ids if event_id else False

            # base priority
            pr = 1.0
            if priority_column and priority_column in headers:
                pr_str = (row.get(priority_column) or "").strip()
                if pr_str:
                    try:
                        pr *= float(pr_str)
                    except ValueError:
                        pass

            # type priority
            event_type = (row.get("Event Type") or "").strip().lower()
            pr *= type_priority.get(event_type, 1.0)

            # specific event priority (name/id)
            n_key = name.lower()
            if n_key in name_priority:
                pr *= name_priority[n_key]
            if event_id and event_id in id_priority:
                pr *= id_priority[event_id]

            # host / age / occupancy / price
            pr *= host_multiplier(row, host_priority)
            pr *= age_multiplier(row, age_priority)
            pr *= occupancy_multiplier(row)
            pr *= price_multiplier(row, price_scale)

            # locked boost
            if locked:
                pr *= locked_boost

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
                    locked=locked,
                )
            )

    events.sort(key=lambda e: e.end_local)
    return events, headers, tz_effective, local_tz


# -----------------------------
# Duplicate handling
# -----------------------------

def compute_conflict_counts(events: List[Event]) -> Dict[int, int]:
    counts: Dict[int, int] = {id(ev): 0 for ev in events}
    by_start = sorted(events, key=lambda e: e.start_local)
    n = len(by_start)
    for i in range(n):
        a = by_start[i]
        for j in range(i + 1, n):
            b = by_start[j]
            if b.start_local.date() != a.start_local.date():
                continue
            if b.start_local >= a.end_local:
                continue
            counts[id(a)] += 1
            counts[id(b)] += 1
    return counts


def collapse_duplicates_by_name(events: List[Event]) -> List[Event]:
    """
    At most one occurrence per Event Name *unless* some are locked:
      - If any locked events exist for that name, keep all locked ones, drop unlocked duplicates.
      - Otherwise pick a single best occurrence by:
          priority / (1 + conflict_count), then raw priority, then earliest end.
    """
    conflict_counts = compute_conflict_counts(events)
    groups: Dict[str, List[Event]] = {}
    for ev in events:
        key = ev.name.lower()
        groups.setdefault(key, []).append(ev)

    result: List[Event] = []

    for group in groups.values():
        locked_events = [ev for ev in group if ev.locked]
        if locked_events:
            result.extend(locked_events)
            continue

        if len(group) == 1:
            result.append(group[0])
            continue

        best_ev: Optional[Event] = None
        best_score: Optional[float] = None

        for ev in group:
            c = conflict_counts.get(id(ev), 0)
            score = ev.priority / (1 + c)

            if best_ev is None:
                best_ev = ev
                best_score = score
                continue

            if score > best_score:
                best_ev = ev
                best_score = score
            elif score == best_score:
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
    Maximize total priority with a gap between events.
    The gap is NOT applied around breaks; only between events.
    Locked events are simply very high-priority, so the DP tends to keep them.
    """
    n = len(events)
    if n == 0:
        return []

    events = sorted(events, key=lambda e: e.end_local)
    gap = timedelta(minutes=min_gap_minutes)
    end_with_gap = [ev.end_local + gap for ev in events]

    p = [-1] * n
    for i in range(n):
        start_i = events[i].start_local
        j = bisect_right(end_with_gap, start_i, 0, i) - 1
        p[i] = j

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
# Flexible breaks & blocks
# -----------------------------

def generate_break_options_for_day(
    day: date,
    local_tz,
    window: Optional[Tuple[dtime, dtime]],
    duration_minutes: int,
    label: str,
    step_minutes: int,
    con_hours_window: Optional[Tuple[dtime, dtime]],
) -> List[Break]:
    """
    Generate candidate breaks of given duration inside the given window,
    intersected with convention hours for that day (if provided).
    """
    options: List[Break] = []
    if window is None or duration_minutes <= 0:
        return options

    win_start_t, win_end_t = window
    win_start = datetime.combine(day, win_start_t, tzinfo=local_tz)
    win_end = datetime.combine(day, win_end_t, tzinfo=local_tz)

    if con_hours_window is not None:
        ch_start_t, ch_end_t = con_hours_window
        ch_start = datetime.combine(day, ch_start_t, tzinfo=local_tz)
        ch_end = datetime.combine(day, ch_end_t, tzinfo=local_tz)
        window_start = max(win_start, ch_start)
        window_end = min(win_end, ch_end)
    else:
        window_start = win_start
        window_end = win_end

    if window_end <= window_start:
        return options

    duration = timedelta(minutes=duration_minutes)
    step = timedelta(minutes=step_minutes)

    t = window_start
    while t + duration <= window_end + timedelta(seconds=1):
        options.append(Break(label=label, start_local=t, end_local=t + duration))
        t += step

    return options


def overlaps_any_break(ev: Event, breaks: List[Break]) -> bool:
    for br in breaks:
        if not (ev.end_local <= br.start_local or ev.start_local >= br.end_local):
            return True
    return False


def breaks_conflict(breaks: List[Break]) -> bool:
    """
    Check if any breaks overlap each other.
    """
    if len(breaks) <= 1:
        return False
    sorted_breaks = sorted(breaks, key=lambda b: b.start_local)
    prev = sorted_breaks[0]
    for br in sorted_breaks[1:]:
        if br.start_local < prev.end_local:
            return True
        prev = br
    return False


def best_schedule_for_day(
    day: date,
    day_events: List[Event],
    local_tz,
    con_hours_window: Optional[Tuple[dtime, dtime]],
    breakfast_window: Optional[Tuple[dtime, dtime]],
    lunch_window: Optional[Tuple[dtime, dtime]],
    dinner_window: Optional[Tuple[dtime, dtime]],
    breakfast_duration: int,
    lunch_duration: int,
    dinner_duration: int,
    day_blocks: List[BlockConfig],
    break_step_minutes: int,
    min_gap_minutes: int,
) -> Tuple[List[Event], List[Break]]:
    """
    Per day:
      - Build slots: breakfast, lunch, dinner, and any configured blocks.
      - For each slot, generate candidate placements.
      - Try all combinations (one option per slot), subject to:
          * no break overlaps,
          * breaks do not overlap locked events.
      - For each valid combo, drop events overlapping breaks, run weighted scheduling.
      - Choose combination with highest total priority.
    """
    # Prepare slot option lists
    slot_option_lists: List[List[Break]] = []

    # Breakfast
    b_opts = generate_break_options_for_day(
        day, local_tz, breakfast_window, breakfast_duration, "Breakfast",
        break_step_minutes, con_hours_window
    )
    if b_opts:
        slot_option_lists.append(b_opts)

    # Lunch
    l_opts = generate_break_options_for_day(
        day, local_tz, lunch_window, lunch_duration, "Lunch",
        break_step_minutes, con_hours_window
    )
    if l_opts:
        slot_option_lists.append(l_opts)

    # Dinner
    d_opts = generate_break_options_for_day(
        day, local_tz, dinner_window, dinner_duration, "Dinner",
        break_step_minutes, con_hours_window
    )
    if d_opts:
        slot_option_lists.append(d_opts)

    # Additional blocks (e.g., Exhibit Hall)
    for cfg in day_blocks:
        blk_opts = generate_break_options_for_day(
            day, local_tz, cfg.window, cfg.duration_minutes, cfg.label,
            break_step_minutes, con_hours_window
        )
        if blk_opts:
            slot_option_lists.append(blk_opts)

    locked_events = [ev for ev in day_events if ev.locked]

    # If there are no slots at all (no meals/blocks configured), just schedule events.
    if not slot_option_lists:
        selected = weighted_interval_scheduling(day_events, min_gap_minutes=min_gap_minutes)
        return selected, []

    best_score = -1.0
    best_sel: List[Event] = []
    best_breaks: List[Break] = []

    # Cartesian product of choices: one break from each slot's options
    for combo in itertools.product(*slot_option_lists):
        breaks = list(combo)

        # Breaks must not overlap each other
        if breaks_conflict(breaks):
            continue

        # Breaks must not overlap locked events
        if locked_events and any(overlaps_any_break(ev, breaks) for ev in locked_events):
            continue

        # Remove events that conflict with breaks
        candidates = [ev for ev in day_events if not overlaps_any_break(ev, breaks)]

        if candidates:
            sel = weighted_interval_scheduling(candidates, min_gap_minutes=min_gap_minutes)
            score = sum(ev.priority for ev in sel)
        else:
            sel = []
            score = 0.0

        if score > best_score:
            best_score = score
            best_sel = sel
            best_breaks = breaks

    # If no valid placement avoids locked events (or produces any events), fall back to "no breaks".
    if best_score < 0:
        best_sel = weighted_interval_scheduling(day_events, min_gap_minutes=min_gap_minutes)
        best_breaks = []

    return best_sel, best_breaks


# -----------------------------
# Output
# -----------------------------

def write_schedule(
    events_all: List[Event],
    selected_events: List[Event],
    headers: List[str],
    output_path: str,
) -> None:
    selected_ids = {id(e) for e in selected_events}
    extra_cols = ["Selected", "Local Start", "Local End", "Local Day", "Priority", "Locked"]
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
            row["Locked"] = 1 if ev.locked else 0
            writer.writerow({key: _csv_cell(value) for key, value in row.items()})


def write_schedule_with_breaks(
    events_all: List[Event],
    selected_events: List[Event],
    breaks_by_day: Dict[date, List[Break]],
    output_path: str,
) -> None:
    """
    Write a 'flattened' timeline CSV that includes:
      - selected events
      - all scheduled breaks/blocks (Breakfast, Lunch, Dinner, Exhibit Hall, etc.)

    Columns:
      - Kind: 'event' or 'break'
      - Label: Event Name or Break Label
      - Local Day
      - Local Start
      - Local End
      - Room (for events)
      - Event Number (for events)
      - Locked (1/0 for events, empty for breaks)
    """
    selected_ids = {id(e) for e in selected_events}

    rows: List[Dict[str, Any]] = []

    # Collect events + breaks per day, then flatten/sort.
    days = sorted({ev.start_local.date() for ev in selected_events} |
                  set(breaks_by_day.keys()))

    for day in days:
        day_items = []

        for ev in selected_events:
            if ev.start_local.date() == day:
                day_items.append(("event", ev.start_local, ev.end_local, ev))

        for br in breaks_by_day.get(day, []):
            day_items.append(("break", br.start_local, br.end_local, br))

        day_items.sort(key=lambda x: x[1])

        for kind, start, end, obj in day_items:
            if kind == "event":
                ev: Event = obj
                rows.append({
                    "Kind": "event",
                    "Label": ev.name,
                    "Local Day": ev.start_local.date().isoformat(),
                    "Local Start": ev.start_local.isoformat(sep=" "),
                    "Local End": ev.end_local.isoformat(sep=" "),
                    "Room": ev.row.get("Room", ""),
                    "Space": ev.row.get("Space", ""),
                    "Event Number": ev.event_id,
                    "View URI": ev.row.get("View URI", ""),
                    "Locked": 1 if ev.locked else 0,
                })
            else:
                br: Break = obj
                rows.append({
                    "Kind": "break",
                    "Label": br.label,
                    "Local Day": br.start_local.date().isoformat(),
                    "Local Start": br.start_local.isoformat(sep=" "),
                    "Local End": br.end_local.isoformat(sep=" "),
                    "Room": "",
                    "Space": "",
                    "Event Number": "",
                    "View URI": "",
                    "Locked": "",
                })

    fieldnames = [
        "Kind",
        "Label",
        "Local Day",
        "Local Start",
        "Local End",
        "Room",
        "Space",
        "Event Number",
        "View URI",
        "Locked",
    ]

    with open(output_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writerow({key: _csv_cell(key) for key in writer.fieldnames})
        for row in rows:
            writer.writerow({key: _csv_cell(value) for key, value in row.items()})


def print_summary(
    selected_events: List[Event],
    tz_name: str,
    breaks_by_day: Dict[date, List[Break]],
) -> None:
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
                room = (ev.row.get("Room") or "").strip()
                space = (ev.row.get("Space") or "").strip()
                location_parts = [p for p in [room, space] if p]
                location = " / ".join(location_parts)

                event_id = (ev.event_id or "").strip()
                lock_tag = " [LOCKED]" if ev.locked else ""

                id_tag = f"#{event_id} " if event_id else ""

                if location:
                    print(f"{start_str}-{end_str}  {id_tag}{ev.name}{lock_tag}  [{location}]")
                else:
                    print(f"{start_str}-{end_str}  {id_tag}{ev.name}{lock_tag}")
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
        help="File with one Event Name OR Event Number per line to exclude",
    )
    parser.add_argument(
        "--registered-file",
        help="File with one Event Number per line that you are registered for (locked events)",
    )
    parser.add_argument(
        "--priority-column",
        help="CSV column name with base numeric priority (default: all 1.0)",
    )
    parser.add_argument(
        "--type-priority-file",
        help="CSV mapping Event Type to weight: 'Event Type,Weight'",
    )
    parser.add_argument(
        "--event-priority-file",
        help="CSV mapping specific events by name/id: 'kind,key,weight'",
    )
    parser.add_argument(
        "--host-priority-file",
        help="CSV mapping Host Names to weight: 'Host Name,Weight'",
    )
    parser.add_argument(
        "--age-priority-file",
        help="CSV mapping Age Range to weight: 'Age Range,Weight'",
    )
    parser.add_argument(
        "--price-scale",
        type=float,
        default=0.1,
        help="Price penalty scale; higher means expensive games are less appealing (default: 0.1)",
    )
    parser.add_argument(
        "--con-hours-file",
        help="CSV file with convention operating hours: 'Date,Start,End' (Date=YYYY-MM-DD, times=HH:MM)",
    )
    # Meals: windows + durations
    parser.add_argument(
        "--breakfast-window",
        default="none",
        help="Local time window for a flexible breakfast break (HH:MM-HH:MM, 'none' to disable).",
    )
    parser.add_argument(
        "--lunch-window",
        default="11:00-14:00",
        help="Local time window for a flexible lunch break (HH:MM-HH:MM, 'none' to disable). Default: 11:00-14:00",
    )
    parser.add_argument(
        "--dinner-window",
        default="17:00-21:00",
        help="Local time window for a flexible dinner break (HH:MM-HH:MM, 'none' to disable). Default: 17:00-21:00",
    )
    parser.add_argument(
        "--breakfast-duration",
        type=int,
        default=60,
        help="Breakfast duration in minutes (default: 60)",
    )
    parser.add_argument(
        "--lunch-duration",
        type=int,
        default=60,
        help="Lunch duration in minutes (default: 60)",
    )
    parser.add_argument(
        "--dinner-duration",
        type=int,
        default=60,
        help="Dinner duration in minutes (default: 60)",
    )
    parser.add_argument(
        "--break-step",
        type=int,
        default=15,
        help="Minutes between candidate break start times inside each window (default: 15)",
    )
    parser.add_argument(
        "--locked-boost",
        type=float,
        default=1000.0,
        help="Multiplier applied to priority for registered events (default: 1000.0)",
    )
    # Overall daily time limits
    parser.add_argument(
        "--day-earliest",
        default="",
        help="Earliest local start time for events (HH:MM). Events starting before are ignored.",
    )
    parser.add_argument(
        "--day-latest",
        default="",
        help="Latest local end time for events (HH:MM). Events ending after are ignored.",
    )
    parser.add_argument(
        "--day-window",
        default="",
        help="Restrict events to this local time window each day (HH:MM-HH:MM). Overrides --day-earliest/--day-latest.",
    )
    # Additional flexible blocks (e.g., Exhibit Hall)
    parser.add_argument(
        "--block-file",
        help="CSV with flexible blocks: 'Label,Date,Start,End,DurationMinutes' (Date=YYYY-MM-DD, times=HH:MM)",
    )
    parser.add_argument(
        "--timeline-output",
        help="Optional CSV path for a flattened timeline including breaks (events + meals/blocks)",
    )


    args = parser.parse_args()

    blacklist_items = load_blacklist(args.blacklist_file)
    registered_ids = load_registered_ids(args.registered_file)
    type_priority = load_type_priorities(args.type_priority_file)
    name_priority, id_priority = load_event_priorities(args.event_priority_file)
    host_priority = load_host_priorities(args.host_priority_file)
    age_priority = load_age_priorities(args.age_priority_file)
    con_hours = load_con_hours(args.con_hours_file)
    blocks_by_day = load_blocks(args.block_file)

    breakfast_window = parse_window(args.breakfast_window)
    lunch_window = parse_window(args.lunch_window)
    dinner_window = parse_window(args.dinner_window)

    day_window = parse_window(args.day_window)
    day_earliest = parse_time(args.day_earliest) if args.day_earliest else None
    day_latest = parse_time(args.day_latest) if args.day_latest else None

    events0, headers, tz_effective, local_tz = load_events(
        args.csv_path,
        args.timezone,
        priority_column=args.priority_column,
        blacklist_items=blacklist_items,
        registered_ids=registered_ids,
        type_priority=type_priority,
        name_priority=name_priority,
        id_priority=id_priority,
        host_priority=host_priority,
        age_priority=age_priority,
        price_scale=args.price_scale,
        locked_boost=args.locked_boost,
        day_window=day_window,
        day_earliest=day_earliest,
        day_latest=day_latest,
        con_hours=con_hours,
    )

    if not events0:
        print("No valid events found in the CSV (after filters).")
        return

    # Collapse duplicates by name, preserving all locked occurrences
    events_all = collapse_duplicates_by_name(events0)

    # Group by day
    events_by_day: Dict[date, List[Event]] = {}
    for ev in events_all:
        d = ev.start_local.date()
        events_by_day.setdefault(d, []).append(ev)

    selected_all: List[Event] = []
    breaks_by_day: Dict[date, List[Break]] = {}

    for day, day_events in sorted(events_by_day.items()):
        con_window = con_hours.get(day)
        day_blocks = blocks_by_day.get(day, [])
        sel, day_breaks = best_schedule_for_day(
            day,
            day_events,
            local_tz,
            con_window,
            breakfast_window,
            lunch_window,
            dinner_window,
            args.breakfast_duration,
            args.lunch_duration,
            args.dinner_duration,
            day_blocks,
            break_step_minutes=args.break_step,
            min_gap_minutes=args.min_gap,
        )
        selected_all.extend(sel)
        if day_breaks:
            breaks_by_day[day] = day_breaks

    write_schedule(events_all, selected_all, headers, args.output)
    print_summary(selected_all, tz_effective, breaks_by_day)
    print(f"\nFull schedule written to: {args.output}")

    if args.timeline_output:
        write_schedule_with_breaks(
            events_all,
            selected_all,
            breaks_by_day,
            args.timeline_output,
        )
        print(f"Timeline (events + breaks) written to: {args.timeline_output}")


if __name__ == "__main__":
    main()
