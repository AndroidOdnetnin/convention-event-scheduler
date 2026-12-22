import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app import Store
from live import LiveSession
from test_availability import seats
from catalog_import import normalize_event, pages, edition_slug


def occurrence(number=1, **fields):
    row = dict(id="event-" + str(number), event_number=number, name="Game", start_date="2027-01-14 15:00:00",
               duration=60, view_uri=f"/conventions/sample/schedule/{number}", convention_id="cid",
               type_id="board", hosts=[], age_range="teen", max_quantity=3, unreserved_quantity=2,
               available_quantity=0, taken_count=2, reserved_tickets=0, wait_count=2)
    return normalize_event(dict(row, **fields), "sample", "cid", {"board": "Board/Card Game"})


class CatalogImportTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.session = LiveSession(Store(Path(temp.name) / "plan.db"))

    def change(self, action, **payload):
        return self.session.change(action, dict(payload, revision=self.session.state()["revision"]))

    def import_api(self, events):
        with patch("live.fetch_catalog", return_value=events):
            return self.change("import-api", edition="sample")

    def test_api_zero_beats_csv_preserves_choices_and_undo(self):
        initial = self.change("import", csv=seats((3, 2, 2)))
        group = initial["events"][0]["group_id"]
        self.change("priority", group_id=group, priority=True)
        state = self.import_api([occurrence()])
        event = state["events"][0]
        self.assertEqual((event["group_id"], event["seats_available"], event["availability_source"]), (group, 0, "API Snapshot"))
        self.assertEqual(state["schedule"]["unmet"], [group])
        self.assertEqual(state["schedule"]["ids"], [])
        self.assertEqual(self.change("undo")["events"], initial["events"])

    def test_missing_api_quantity_uses_same_event_csv_only(self):
        self.change("import", csv=seats((3, 2, 2)))
        state = self.import_api([occurrence(1, available_quantity=None), occurrence(2, available_quantity=None)])
        by_id = {e["id"]: e for e in state["events"]}
        self.assertEqual((by_id["1"]["seats_available"], by_id["1"]["availability_source"]), (1, "CSV Estimate"))
        self.assertTrue(by_id["1"]["csv_imported_at"])
        self.assertIsNone(by_id["2"]["seats_available"])
        self.assertEqual(by_id["2"]["availability"], "unknown")

    def test_unticketed_and_registered(self):
        self.change("import", csv=seats((3, 2, 2)))
        self.change("register", id="1", registered=True)
        state = self.import_api([occurrence(), occurrence(2, max_quantity=0)])
        self.assertIn("1", state["schedule"]["ids"])
        self.assertEqual(next(e for e in state["events"] if e["id"]=="2")["availability"], "no_registration")

    def test_csv_refresh_preserves_dated_api_zero_and_keeps_both_wait_counts(self):
        api = self.import_api([occurrence()])["events"][0]
        refreshed = self.change("import", csv=seats((3, 1, 4)))["events"][0]
        self.assertEqual(refreshed["available_quantity"], 0)
        self.assertEqual(refreshed["availability"], "full")
        self.assertEqual(refreshed["api_imported_at"], api["api_imported_at"])
        self.assertEqual((refreshed["api_wait_count"], refreshed["csv_wait_count"]), (2, 4))

    def test_catalog_preserves_table_names_and_csv_age_labels(self):
        event = occurrence(space_name="multiple spaces", multi_spaces=["A", "B"],
                           room_name="Oakton", age_range="drinking_age")
        self.assertEqual(event["location"], "Oakton · A; B")
        self.assertEqual(event["age_range"], "Legal Drinking Age (21+)")

    def test_download_failure_retains_catalog_history_and_revision(self):
        before = self.change("import", csv=seats((3, 2, 2)))
        with patch("live.fetch_catalog", side_effect=ValueError("page mismatch")), self.assertRaises(ValueError):
            self.change("import-api", edition="sample")
        self.assertEqual(self.session.state(), before)

    def test_refuse_partial_or_duplicated_catalog(self):
        def fetch(path, params):
            return dict(items=[{"id":"same"}], paging=dict(page_number=params["_page_number"], total_pages=2, total_items=2))
        with self.assertRaises(ValueError):
            list(pages(fetch, "test", {}))

    def test_edition_accepts_only_a_convention_slug_or_url(self):
        self.assertEqual(edition_slug("https://tabletop.events/conventions/sample/"), "sample")
        for invalid in ["https://other.example/conventions/sample", "../sample", "sample?x=y"]:
            with self.assertRaises(ValueError):
                edition_slug(invalid)
