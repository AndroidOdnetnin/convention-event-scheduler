"""Read a complete public convention catalog before changing a plan."""
import json
import re
import threading
import time
from datetime import datetime, timedelta, timezone
from http.client import HTTPException
from urllib.error import HTTPError
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, urlopen

from availability import ticket_count
from day_rules import ZONE

AGE_LABELS = {
    "all": "All Ages", "kids": "Kids Only (12 and under)", "preteen": "Preteen (8+)",
    "teen": "Teen (13+)", "adult": "Adult (18+)", "drinking_age": "Legal Drinking Age (21+)",
}
_import_lock = threading.Lock()
_next_request = 0.0


def edition_slug(value):
    slug = value.strip() if isinstance(value, str) else ""
    if slug.startswith("https://tabletop.events/conventions/"):
        slug = slug.removeprefix("https://tabletop.events/conventions/").rstrip("/")
    if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", slug) or len(slug) > 200:
        raise ValueError("Enter the convention URL or its Tabletop.Events slug.")
    return slug


def read_page(path, params):
    global _next_request
    time.sleep(max(0, _next_request - time.monotonic()))
    _next_request = time.monotonic() + 3.2
    url = "https://tabletop.events/api/" + path + "?" + urlencode(params, doseq=True)
    request = Request(url, headers={"Accept": "application/json", "User-Agent": "ConventionPlannerPrototype/26"})
    try:
        with urlopen(request, timeout=25) as response:
            data = response.read(12 * 1024 * 1024 + 1)
        if len(data) > 12 * 1024 * 1024:
            raise ValueError("Catalog page exceeded the download limit.")
        result = json.loads(data).get("result")
        if not isinstance(result, dict):
            raise ValueError("Tabletop.Events did not return a catalog page.")
        return result
    except HTTPError as exc:
        if exc.code in (429, 452):
            _next_request = time.monotonic() + 60
            raise ValueError("Tabletop.Events requested a pause. Try importing again later.") from exc
        raise ValueError(f"Tabletop.Events returned HTTP {exc.code}. The import stopped.") from exc
    except (OSError, HTTPException, UnicodeError, json.JSONDecodeError) as exc:
        raise ValueError("Could not read the public catalog. Check the connection and try again.") from exc


def pages(fetch, path, params):
    seen = set()
    expected = None
    page = 1
    while True:
        result = fetch(path, dict(params, _items_per_page=100, _page_number=page))
        items, paging = result.get("items"), result.get("paging", {})
        total = paging.get("total_items")
        total_pages = paging.get("total_pages")
        if (not isinstance(items, list) or type(total) is not int or type(total_pages) is not int
                or ticket_count(paging.get("page_number")) != page or total < 0
                or (expected is not None and expected != (total, total_pages))):
            raise ValueError("Inconsistent catalog pages. Please try a fresh import.")
        expected = total, total_pages
        for item in items:
            key = item.get("id") if isinstance(item, dict) else None
            if not isinstance(key, str) or not key or key in seen:
                raise ValueError("Missing or repeated catalog record. Refresh the catalog again.")
            seen.add(key)
            yield item
        if page >= total_pages:
            if len(seen) != total:
                raise ValueError("The catalog download was incomplete.")
            return
        if not items:
            raise ValueError("Empty page in an incomplete download.")
        page += 1


def normalize_event(row, edition, convention_id, types):
    event_id = str(row.get("event_number", ""))
    uri = urlsplit(row.get("view_uri") or "").path
    title = (row.get("name") or "").strip()
    if (not title or not event_id.isdigit() or row.get("convention_id") != convention_id
            or uri != f"/conventions/{edition}/schedule/{event_id}"):
        raise ValueError("An event has a missing or mismatched identity.")
    try:
        start = datetime.fromisoformat(row["start_date"])
        if start.tzinfo is None:
            start = start.replace(tzinfo=timezone.utc)
        duration = int(row["duration"])
        if not 1 <= duration <= 10080:
            raise ValueError("Invalid duration")
        event_type = types[row["type_id"]]
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError(f"Event {event_id} has an invalid time, duration or event type.") from exc
    age = row.get("age_range") or ""
    room = "; ".join(row.get("multi_rooms") or []) or row.get("room_name")
    space = "; ".join(row.get("multi_spaces") or []) or row.get("space_name")
    event = dict(id=event_id, api_id=row["id"], edition=edition, title=title,
                 activity=" ".join(title.casefold().split()), type=event_type,
                 start=start.isoformat(), end=(start + timedelta(minutes=duration)).isoformat(),
                 day=(start.astimezone(ZONE) - timedelta(hours=4)).date().isoformat(), duration=duration,
                 host=", ".join(h["name"] for h in row.get("hosts", []) if h.get("name")),
                 location=" · ".join(filter(None, [room, space])),
                 description=row.get("long_description") or row.get("description") or "",
                 price=str(row["price"]) if row.get("price") is not None else "",
                 age_range=AGE_LABELS.get(age, age))
    for key in ("max_quantity", "unreserved_quantity", "available_quantity", "taken_count", "reserved_tickets", "wait_count"):
        event[key] = ticket_count(row.get(key))
    return event


def fetch_catalog(value):
    edition = edition_slug(value)
    if not _import_lock.acquire(blocking=False):
        raise ValueError("A catalog import is already running. Try again after it finishes.")
    try:
        conventions = pages(read_page, "convention", {"query": edition.replace("-", " ")})
        match = next((c for c in conventions if c.get("view_uri") == "/conventions/" + edition), None)
        if not match or not re.fullmatch(r"[a-zA-Z0-9-]+", match["id"]):
            raise ValueError("Could not find that public convention. Check the convention URL.")
        root = "convention/" + match["id"]
        types = {t["id"]: t["name"] for t in pages(read_page, root + "/eventtypes", {})}
        rows = pages(read_page, root + "/events", {"is_scheduled": 1, "is_cancelled": 0, "_include": ["hosts", "multi_spaces"],
                                                   "_order_by": "event_number", "_sort_order": "asc"})
        events = [normalize_event(row, edition, match["id"], types) for row in rows
                  if row.get("published_to_schedule") and row.get("is_scheduled") and not row.get("is_cancelled")]
        if not events or len(events) != len({e["id"] for e in events}):
            raise ValueError("The catalog is empty or contains duplicate event numbers.")
        return events
    finally:
        _import_lock.release()
