"""Small, fictional schedules. Run with python -m unittest discover -s tests."""
from datetime import datetime, timedelta
from itertools import combinations
from random import Random
import unittest

from con_planner import Event, weighted_interval_scheduling, _csv_cell


def event(label, minute, duration, weight):
    start = datetime(2026, 2, 14, 9) + timedelta(minutes=minute)
    end = start + timedelta(minutes=duration)
    return Event({}, label, label, start, end, start, end, weight)


class SchedulerTests(unittest.TestCase):
    def test_short_sessions_win_with_exactly_the_required_gap(self):
        first = event("A", 0, 60, 5)
        long = event("B", 0, 120, 8)
        last = event("C", 75, 45, 5)
        self.assertEqual(weighted_interval_scheduling([first, long, last], 15), [first, last])
        self.assertEqual(weighted_interval_scheduling([first, long, last], 16), [long])

    def test_empty_input(self):
        self.assertEqual(weighted_interval_scheduling([], 15), [])

    def test_small_examples_match_exhaustive_search(self):
        rng = Random(984)
        for _ in range(160):
            events = [event(str(i), rng.randrange(23)*15, rng.randrange(1, 9)*15, rng.randrange(1, 20))
                      for i in range(rng.randrange(2, 10))]
            events.sort(key=lambda item: item.start_local)
            gap = rng.choice([0, 5, 10, 15, 25])
            def valid(plan):
                return all(a.end_local + timedelta(minutes=gap) <= b.start_local
                           for a, b in zip(plan, plan[1:]))
            def score(plan):
                return sum(item.priority for item in plan)
            expected = max(score(plan) for count in range(len(events)+1)
                           for plan in combinations(events, count) if valid(plan))
            chosen = weighted_interval_scheduling(events, gap)
            self.assertTrue(valid(chosen))
            self.assertEqual(score(chosen), expected)

    def test_export_escapes_formula_prefixes(self):
        self.assertEqual(_csv_cell("  =1+1"), "'  =1+1")
        self.assertEqual(_csv_cell("A + B"), "A + B")
