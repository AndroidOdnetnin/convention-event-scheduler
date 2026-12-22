"""Availability is per occurrence, and never erases a recorded commitment."""
import csv
import io
import tempfile
import unittest
from pathlib import Path
from app import Store, parse_export
from live import LiveSession
from test_app import export
from test_visits import config


def seats(*counts):
    rows = list(csv.DictReader(io.StringIO(export(*(str(i+1) for i in range(len(counts)))))))
    out = io.StringIO()
    writer = csv.DictWriter(out, fieldnames=list(rows[0])+['Max Tickets','Sold Count','Wait Count'])
    writer.writeheader()
    for row, (maximum, sold, waiting) in zip(rows, counts):
        row.update({'Max Tickets':maximum, 'Sold Count':sold, 'Wait Count':waiting})
        writer.writerow(row)
    return out.getvalue()


class AvailabilityTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.store = Store(Path(self.temp.name)/'test.db')
        self.session = LiveSession(self.store)

    def change(self, action, **payload):
        return self.session.change(action, dict(payload, revision=self.session.state()['revision']))

    def test_counts_are_imported_and_later_available_occurrence_wins(self):
        text = seats((4,4,2),(4,3,0)).replace('2027-01-14T15:00:00,60,/conventions/sample/schedule/2', '2027-01-14T17:00:00,60,/conventions/sample/schedule/2')
        state = self.change('import', csv=text)
        self.assertEqual(state['schedule']['ids'], ['2'])
        self.assertEqual(parse_export(text)[0].get('wait_count'), 2)
        self.assertEqual(state['events'][1].get('seats_available'), 1)
        group = state['events'][0]['group_id']
        state = self.change('priority', group_id=group, priority=True)
        self.assertEqual(state['schedule']['ids'], ['2'])
        self.assertEqual(state['schedule']['unmet'], [])

    def test_all_full_explains_unmet_priority_and_keeps_registration(self):
        state = self.change('import', csv=seats((4,4,0),(4,5,0)))
        group = state['events'][0]['group_id']
        state = self.change('priority', group_id=group, priority=True)
        self.assertEqual(state['schedule']['ids'], [])
        self.assertIn('full', state['schedule']['reasons'][group].lower())
        state = self.change('register', id='1', registered=True)
        self.assertEqual(state['schedule']['ids'], ['1'])
        self.assertEqual(state['schedule']['unmet'], [])

    def test_zero_missing_and_invalid_counts_are_unknown_and_still_eligible(self):
        for maximum, sold in [(0,0),(0,1),('',0),(4,''),('bad',0),(-1,0),(4,-1),(4,'1.5')]:
            with self.subTest(maximum=maximum, sold=sold):
                state = self.change('import', csv=seats((maximum,sold,0)))
                self.assertEqual(state['events'][0].get('availability'), 'unknown')
                self.assertEqual(state['schedule']['ids'], ['1'])
        state = self.change('import', csv=export('1'))
        self.assertEqual(state['events'][0].get('availability'), 'unknown')

    def test_refresh_undo_and_restart_preserve_snapshot_and_locked_session(self):
        self.change('import', csv=seats((4,3,0),(4,3,0)))
        before = self.change('register', id='1', registered=True)
        refreshed = self.change('import', csv=seats((4,4,1),(4,4,0)))
        self.assertEqual(refreshed['schedule']['ids'], ['1'])
        self.assertEqual(refreshed['events'][0].get('availability'), 'full')
        self.assertEqual(Store(self.store.path).state()['events'], refreshed['events'])
        restored = self.change('undo')
        self.assertEqual(restored['events'], before['events'])
        self.assertEqual(restored['imported_at'], before['imported_at'])
        self.assertEqual(restored['schedule']['ids'], before['schedule']['ids'])

    def test_refresh_switches_suggestion_and_undo_restores_it(self):
        before = self.change('import', csv=seats((4,3,0),(4,4,0)))
        self.assertEqual(before['schedule']['ids'], ['1'])
        refreshed = self.change('import', csv=seats((4,4,0),(4,2,0)))
        self.assertEqual(refreshed['schedule']['ids'], ['2'])
        restored = self.change('undo')
        self.assertEqual(restored['schedule']['ids'], ['1'])
        self.assertEqual(restored['events'], before['events'])

    def test_override_is_per_session_and_can_be_reset(self):
        self.change('import', csv=seats((4,4,0),(4,4,0)))
        state = self.change('availability', id='2', mode='no_registration')
        self.assertEqual(state['schedule']['ids'], ['2'])
        self.assertEqual(state['events'][0]['availability'], 'full')
        state = self.change('availability', id='2', mode='imported')
        self.assertEqual(state['schedule']['ids'], [])

    def test_old_saved_plans_require_refresh_after_upgrade(self):
        import json
        state = self.change('import', csv=export('1'))
        legacy = dict(state['schedule'])
        legacy.pop('availability_version', None)
        with self.store.connect() as db:
            db.execute("UPDATE settings SET value=? WHERE key='schedule'", (json.dumps(legacy),))
        self.assertTrue(self.store.state()['schedule_stale'])
        updated = self.change('settings', gap_minutes=15, avoid_repeats=True)
        self.assertFalse(updated['schedule_stale'])

    def test_no_registration_override_survives_refresh_and_undo(self):
        self.change('import', csv=seats((10,10,0)))
        state = self.change('availability', id='1', mode='no_registration')
        self.assertEqual(state['schedule']['ids'], ['1'])
        self.assertEqual(state['events'][0]['availability'], 'no_registration')
        state = self.change('import', csv=seats((10,10,1)))
        self.assertEqual(Store(self.store.path).state()['events'][0]['availability'], 'no_registration')
        self.change('undo')
        state = self.change('undo')
        self.assertEqual(state['events'][0]['availability'], 'full')
        self.assertEqual(state['schedule']['ids'], [])
        for payload in [dict(id='1',mode='invalid'),dict(id='missing',mode='no_registration')]:
            with self.assertRaises(ValueError): self.change('availability', **payload)
        self.assertEqual(self.session.state(), state)

    def test_flexible_visits_respect_full_status_until_explicit_override(self):
        state = self.change('import', csv=seats((4,4,0)))
        group = state['events'][0]['group_id']
        self.change('priority', group_id=group, priority=True)
        state = self.change('visit', group_id=group, config=config())
        self.assertEqual(state['schedule']['visits'], [])
        self.assertIn('full', state['schedule']['reasons'][group].lower())
        state = self.change('availability', id='1', mode='no_registration')
        self.assertEqual(len(state['schedule']['visits']), 1)
        state = self.change('preference', scope='activities', target=group, level='avoid')
        self.assertEqual(state['schedule']['visits'], [])

    def test_full_filler_cannot_sneak_into_free_time(self):
        from test_time_rules import event
        from day_rules import defaults
        from visit_planner import plan
        rows = [event('a','a',(14,'09:00'),(14,'10:00')),event('b','b',(14,'12:00'),(14,'13:00')),
                dict(event('hall','hall',(14,'09:00'),(14,'17:00')), availability='full')]
        state = plan(rows,set(),15,True,defaults(),{'hall':config(timing='fill')},{})
        self.assertEqual(state['visits'], [])


if __name__ == '__main__': unittest.main()
