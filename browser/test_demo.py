"""Exercise the walkthrough without a browser, network, or saved plan."""
import tempfile
import unittest
from pathlib import Path

from demo import build_demo


class DemoTests(unittest.TestCase):
    def test_demo_starts_with_the_shared_morning_example_and_one_booking(self):
        with tempfile.TemporaryDirectory() as folder:
            store = build_demo(Path(folder))
            state = store.state()
            self.assertEqual([e["id"] for e in state["events"] if e["registered"]], ["104"])
            self.assertEqual(set(state["schedule"]["ids"]) & {"101","102","103","104"},
                             {"101","103","104"})
            revised = store.generate_schedule(16, True)
            self.assertIn("104", revised["schedule"]["ids"])
            self.assertFalse({"101", "103"} <= set(revised["schedule"]["ids"]))

    def test_demo_wont_replace_an_existing_plan(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)
            build_demo(path)
            with self.assertRaises(FileExistsError):
                build_demo(path)
