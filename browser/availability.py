"""Availability for a single imported occurrence, including the count's source."""
import re


def ticket_count(value):
    text = str(value).strip() if value is not None else ''
    return int(text) if re.fullmatch(r'[0-9]{1,9}', text) else None


def annotate(events, overrides):
    result = []
    for event in events:
        remaining = event.get("available_quantity")
        source = "API Snapshot"
        if remaining is None:
            maximum, sold = event.get("max_tickets"), event.get("sold_count")
            remaining = max(0, maximum - sold) if maximum and sold is not None else None
            source = "CSV Estimate" if remaining is not None else "Unknown"
        mode = overrides.get(event["id"], "imported")
        if mode == "full":
            status = "full"
        elif mode == "no_registration" or event.get("max_quantity") == 0:
            status = "no_registration"
        elif remaining is None:
            status = "unknown"
        else:
            status = "available" if remaining else "full"
        result.append(dict(event, availability=status, seats_available=remaining,
                           availability_source=source, availability_mode=mode))
    return result
