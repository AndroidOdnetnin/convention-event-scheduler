import tempfile
import unittest
from pathlib import Path

from app import Store
from day_rules import defaults
from families import annotate as family_events
from improvement import compare
from live import LiveSession
from plans import PlanLibrary
from proposal_swaps import catalog_alternatives, ProposalReview
from schedule_build import calculate
from session_rules import annotate as guest_events
from test_app import export
from test_time_rules import event


def listing(id, group, title=None, day=14):
    e = event(id, group, (day,'09:00'), (day,'10:00'))
    e.update(title=title or id, preference_score=2)
    return e


def state_for(events, families=None, policy='prefer', enabled=False):
    families = families or {}
    rules = {'session': {'guest': {'guest': True, 'policy': policy}}, 'title': {}}
    return dict(events=guest_events(family_events(events,families),rules,families),
                favor_guest_sessions=enabled, revision=1, families=families, groups=[], session_rules=rules,
                time_rules=defaults(), visit_configs={}, visit_locks={})


class GuestRankingTests(unittest.TestCase):
    def test_unrelated_guest_only_changes_count_and_swaps_work_both_ways(self):
        a, b = listing('a','unrelated'), listing('guest','game')
        state = state_for([a,b])
        plan = calculate(state)
        self.assertEqual(plan['ids'], ['a'])
        self.assertEqual(plan['quality_key'][9], 0)
        self.assertIn('guest',catalog_alternatives(state,plan)['a'])
        review = ProposalReview(plan)
        review.choose(state,'a','guest')
        self.assertIn('a',catalog_alternatives(state,review.candidate)['guest'])
        report = compare(plan,review.candidate,state['events'])
        self.assertFalse(report['better'])
        self.assertEqual(report['guest_attendance'], {'before':0,'after':1})
        on = dict(state,favor_guest_sessions=True)
        preferred = calculate(on)
        self.assertEqual(preferred['ids'],['guest'])
        self.assertNotIn('a',catalog_alternatives(on,preferred)['guest'])

    def test_same_family_guest_beats_deluxe_and_standard_can_be_chosen_manually(self):
        family = dict(name='The Gang', repeat_rule='family', priority=False, preferred_variant='Deluxe',
                      required_variants=[], members={'one':'Standard','two':'Deluxe','three':'Standard'},
                      guest_policy='prefer')
        events = [listing('ordinary','one'),listing('deluxe','two'),listing('guest','three',day=15)]
        state = state_for(events,{'gang':family},policy=None)
        plan = calculate(state)
        self.assertEqual(plan['ids'],['guest'])
        self.assertEqual(plan['quality_key'][9],0)
        events[2] = listing('guest','three')
        state = state_for(events,{'gang':family},policy=None)
        plan = calculate(state)
        self.assertIn('ordinary',catalog_alternatives(state,plan)['guest'])
        self.assertNotIn('deluxe',catalog_alternatives(state,plan)['guest'])
        inactive = state_for(events,{'gang':dict(family,guest_policy='none')},policy=None)
        self.assertEqual(calculate(inactive)['ids'],['deluxe'])

    def test_same_activity_without_family_and_explicit_priority(self):
        events=[listing('ordinary','game'),listing('guest','game')]
        preferred=state_for(events)
        self.assertEqual(calculate(preferred)['ids'],['guest'])
        priority=state_for(events,policy='prioritize')
        plan=calculate(priority)
        self.assertEqual(plan['priority_count'],1)
        self.assertNotIn('ordinary',catalog_alternatives(priority,plan)['guest'])

    def test_improvement_respects_guest_over_variant_for_the_same_game_only(self):
        family = dict(name='The Gang', repeat_rule='family', priority=False, preferred_variant='Deluxe',
                      required_variants=[], members={'one':'Standard','two':'Deluxe'}, guest_policy='prefer')
        state = state_for([listing('guest','one'),listing('deluxe','two')],{'gang':family},policy=None)
        guest,deluxe = [calculate(dict(state,events=[event])) for event in state['events']]
        self.assertTrue(compare(deluxe,guest,state['events'])['better'])
        self.assertFalse(compare(guest,deluxe,state['events'])['better'])
        # The same variant score change for a different game still uses normal variant ranking.
        unrelated = [dict(state['events'][0], family_id='another-family'), state['events'][1]]
        self.assertFalse(compare(deluxe,guest,unrelated)['better'])

    def test_per_plan_setting_persists_duplicates_and_undo(self):
        with tempfile.TemporaryDirectory() as tmp:
            store=Store(Path(tmp)/'prototype.db')
            store.import_csv(export('1','2'))
            store.generate_schedule(15,True)
            library=PlanLibrary(store)
            def command(action, **payload):
                return library.command(action,dict(plan_id='original',revision=store.state()['revision'],**payload))
            self.assertIs(store.state().get('favor_guest_sessions'),True)
            changed=command('favor-guest-sessions',enabled=False)
            self.assertFalse(Store(store.path).state()['favor_guest_sessions'])
            self.assertEqual(changed['undo_count'],1)
            duplicate=command('plan-create',name='Copy',mode='duplicate')
            self.assertFalse(duplicate['favor_guest_sessions'])
            fresh=command('plan-create',name='New',mode='new')
            self.assertTrue(fresh['favor_guest_sessions'])
            self.assertTrue(command('undo')['favor_guest_sessions'])
