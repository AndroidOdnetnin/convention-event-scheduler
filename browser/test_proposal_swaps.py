import copy
import tempfile
import threading
import unittest
from pathlib import Path

from app import Store
from improvement import Improvement
from live import LiveSession
from test_app import export
from test_time_rules import event


class ProposalSwapTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        store = Store(Path(self.folder.name) / 'test.db')
        store.import_csv(export('1', '2', '3').replace('2,Waterdeep', '2,Flip')
                         .replace('3,Waterdeep', '3,Another'))
        store.generate_schedule(15, True)
        self.live = LiveSession(store)
        self.engine = self.live.improvement
        self.state = self.live.state()
        self.original = self.state['schedule']
        self.old = self.original['ids'][0]
        self.new = next(e['id'] for e in self.state['events'] if e['id'] != self.old)
        self.engine.status()
        self.candidate = copy.deepcopy(self.original)
        self.candidate['ids'] = [self.new]
        # Model an improved result elsewhere in the convention.
        self.candidate['quality_key'][5] -= 1
        self.engine.best = self.candidate
        self.engine.job = dict(id='run', status='finished', budget=10, completed=1, mode='quick', cancel=threading.Event())

    def choose(self, status, source, target):
        return self.engine.swap(dict(job_id='run', revision=self.state['revision'],
                                     review_id=status['review_id'], from_id=source, to_id=target))

    def test_choice_only_edits_review_then_apply_and_undo(self):
        before = self.engine.status()
        self.assertEqual(before['swaps'][0]['to_id'], self.old)
        after = self.choose(before, self.new, self.old)
        self.assertEqual(after['comparison']['added'], [])
        self.assertEqual(after['comparison']['metrics'], before['comparison']['metrics'])
        self.assertEqual(self.live.state()['schedule'], self.original)
        self.assertEqual(self.live.state()['undo_count'], 0)
        with self.assertRaises(ValueError):
            self.choose(before, self.new, self.old)
        restored = self.choose(after, self.old, self.new)
        self.assertEqual(restored['comparison'], before['comparison'])
        selected = self.choose(restored, self.new, self.old)
        with self.assertRaises(ValueError):
            self.engine.apply(dict(job_id='run', revision=self.state['revision'], review_id=before['review_id']))
        applied = self.engine.apply(dict(job_id='run', revision=self.state['revision'], review_id=selected['review_id']))
        self.assertEqual(applied['schedule']['ids'], [self.old])
        self.assertEqual(applied['schedule']['quality_key'], self.candidate['quality_key'])
        self.assertEqual(applied['undo_count'], 1)
        undone = self.live.change('undo', dict(revision=applied['revision']))
        self.assertEqual(undone['schedule']['ids'], self.original['ids'])
        self.assertEqual(undone['schedule']['quality_key'], self.original['quality_key'])

    def test_running_search_keeps_review_and_new_best_across_recovery(self):
        import time
        self.engine.job.update(status='running', started=time.monotonic())
        chosen = self.choose(self.engine.status(), self.new, self.old)
        self.engine.best = dict(self.candidate, quality_key=list(self.candidate['quality_key']))
        self.engine.best['quality_key'][5] -= 1
        self.assertTrue(self.engine.status()['newer_proposal'])
        self.assertEqual(self.engine.status()['review_id'], chosen['review_id'])
        self.engine.persist()
        recovered = Improvement(self.live)
        info = recovered.status()
        self.assertTrue(info['newer_proposal'])
        self.assertEqual(info['comparison']['added'], [])
        latest = recovered.swap(dict(job_id=info['job_id'], revision=info['revision'],
                                     review_id=info['review_id'], latest=True))
        self.assertEqual(latest['comparison']['added'][0]['id'], self.new)
        self.assertFalse(latest['newer_proposal'])

    def test_only_exchange_removed_and_added_eligible_equal_sessions(self):
        from proposal_swaps import equivalent
        events = self.state['events']
        old = next(e for e in events if e['id'] == self.old)
        new = next(e for e in events if e['id'] == self.new)
        self.assertTrue(equivalent(self.state, self.candidate, new, old))
        for changes in [dict(registered=True), dict(present=False), dict(availability='full'),
                        dict(waitlist_active=True), dict(waitlist_excluded=True), dict(excluded=True),
                        dict(start='2027-01-14T10:00:00-06:00'), dict(variant_score=7),
                        dict(preference_score=7), dict(session_score=7)]:
            with self.subTest(changes=changes):
                self.assertFalse(equivalent(self.state, self.candidate, new, dict(old, **changes)))
        for mode in ['flexible', 'deadline']:
            state = dict(self.state, visit_configs={old['group_id']: {'mode': mode}})
            self.assertFalse(equivalent(state, self.candidate, new, old))
        with self.assertRaises(ValueError):
            self.choose(self.engine.status(), self.new, 'not-in-the-active-plan')

    def test_family_repeat_and_identity_of_met_priorities(self):
        from proposal_swaps import equivalent
        old, new = [next(e for e in self.state['events'] if e['id'] == id) for id in (self.old, self.new)]
        later = event('later', 'third', (15, '11:00'), (15, '12:00'))
        family = dict(family_id='f', family_rule='family')
        state = dict(self.state, events=[*self.state['events'], dict(later, **family)])
        candidate = dict(self.candidate, ids=[self.new, 'later'])
        self.assertFalse(equivalent(state, candidate, new, dict(old, **family)))
        state['groups'] = [dict(id=g['id'], priority=True) for g in state['groups']]
        self.assertFalse(equivalent(state, candidate, new, old))

    def test_restoring_last_swap_keeps_other_attendance_when_search_moves_on(self):
        choice = self.choose(self.engine.status(), self.new, self.old)
        newest = copy.deepcopy(self.candidate)
        newest['quality_key'][5] -= 1
        newest['ids'].append(next(e['id'] for e in self.state['events'] if e['id'] not in (self.new, self.old)))
        self.engine.best = newest
        restored = self.choose(choice, self.old, self.new)
        self.assertTrue(restored['newer_proposal'])
        self.assertEqual([e['id'] for e in restored['comparison']['added']], [self.new])

    def test_real_solver_agrees_on_complete_score_and_other_attendance(self):
        from scheduler import generate
        from proposal_swaps import ProposalReview
        from day_rules import defaults
        old = event('old', 'one', (14, '09:00'), (14, '10:00'))
        new = dict(old, id='new', group_id='two')
        rest = event('rest', 'three', (14, '12:00'), (14, '13:00'), registered=True)
        rules = defaults()
        rules['daily'].update(start_mode='soft', start='09:30')
        rules['daily']['lunch'].update(enabled=True, start='10:00', end='11:30', minutes=45)
        a = generate([old,rest], set(), time_rules=rules)
        b = generate([new,rest], set(), time_rules=rules)
        state = dict(self.state, events=[old,new,rest], groups=[], schedule=a)
        review = ProposalReview(b)
        review.choose(state, 'new', 'old')
        self.assertEqual(review.candidate['quality_key'], a['quality_key'])
        self.assertEqual(review.candidate['warnings'], a['warnings'])
        self.assertEqual(review.candidate['meals'], b['meals'])
        self.assertEqual(review.candidate['ids'], ['old','rest'])
