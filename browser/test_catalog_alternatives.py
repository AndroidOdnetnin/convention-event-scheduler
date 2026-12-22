import copy
import tempfile
import unittest
from pathlib import Path

from app import Store
from day_rules import defaults
from live import LiveSession
from plans import PlanLibrary
from scheduler import generate
from session_limits import defaults as session_defaults
from test_app import export
from test_time_rules import event


def game(id, start, end, day=14):
    return event(id, id, (day, start), (day, end))


class SlotTests(unittest.TestCase):
    def setUp(self):
        self.old = game('old', '10:00', '11:00')
        self.alt = game('alt', '10:15', '11:30')
        self.left = game('left', '08:45', '09:45')
        self.right = game('right', '11:45', '12:45')
        self.right['registered'] = True
        self.rules = defaults()
        self.limits = session_defaults()

    def compare(self, others=None, **extra):
        from proposal_swaps import catalog_alternatives
        others = [self.left, self.right] if others is None else others
        plan = generate([self.old, *others], set(), 15, True, time_rules=self.rules, session_limits=self.limits)
        plan.update(extra)
        state = dict(events=[self.old, self.alt, *others], visit_configs={}, session_rules={}, groups=[],
                     families={}, schedule=plan, time_rules=self.rules, session_limits=self.limits)
        return plan, catalog_alternatives(state, plan)

    def test_different_window_matches_the_solver_without_moving_neighbors(self):
        plan, options = self.compare()
        self.assertIn('alt', options['old'])
        other = generate([self.alt,self.left,self.right],set(),15,True,time_rules=self.rules)
        self.assertEqual(other['quality_key'], plan['quality_key'])
        self.assertNotIn('right', options)

    def test_gap_order_day_and_meal_or_visit_protection(self):
        for alt,changes in [
            (game('alt','09:52','10:35'), {}),
            (game('alt','13:15','14:15'), {}),
            (game('alt','10:15','11:30',15), {}),
            (self.alt, dict(meals=[dict(game('meal','11:05','11:35'), meal=True)])),
            (self.alt, dict(visits=[dict(game('visit','11:35','11:45'), visit=True, gap_minutes=10)])),
            (self.alt, dict(waitlist_holds=[dict(game('hold','11:32','11:40'), waitlist_mode='strict')]))]:
            with self.subTest(alt=alt, changes=changes):
                self.alt=alt
                self.assertNotIn('alt', self.compare(**changes)[1].get('old',[]))

    def test_hard_and_soft_limits_and_worst_daily_cutoff(self):
        for mode in ['hard','soft']:
            self.limits['daily']['length']={'mode':mode,'value':60}
            self.assertNotIn('alt',self.compare()[1].get('old',[]))
        self.limits = session_defaults()
        self.rules['daily'].update(finish_mode='soft', finish='11:10')
        self.assertNotIn('alt',self.compare(others=[self.left])[1].get('old',[]))
        # A later locked registration already determines the day's soft penalty.
        self.assertIn('alt', self.compare()[1]['old'])
        self.rules['daily']['finish_mode']='hard'
        self.assertNotIn('alt', self.compare()[1].get('old',[]))

    def test_custom_visit_buffer_between_two_fixed_sessions(self):
        # The fixed sessions are only ten minutes apart. A scheduled visit
        # between them uses a zero-minute buffer on both transitions.
        self.left = game('left','09:00','09:50')
        visit = dict(game('visit','09:50','10:00'), visit=True, gap_minutes=0)
        self.alt = game('alt','10:01','11:20')
        plan, _ = self.compare(others=[self.right])
        plan['ids'].insert(0,self.left['id'])
        plan['visits']=[visit]
        from proposal_swaps import catalog_alternatives
        state=dict(events=[self.left,self.old,self.alt,self.right], visit_configs={}, families={}, groups=[], session_rules={})
        self.assertIn('alt',catalog_alternatives(state,plan)['old'])


class CatalogActionTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store=Store(Path(self.tmp.name)/'prototype.db')
        self.store.import_csv(export('1','2','3').replace('2,Waterdeep','2,New Game')
                              .replace('3,Waterdeep','3,Third Game'))
        self.store.generate_schedule(15,True)
        self.library=PlanLibrary(self.store)
        self.state=self.library.state('original')
        self.original=self.state['schedule']['ids'][0]
        self.targets=[e['id'] for e in self.state['events'] if e['id']!=self.original]

    def test_active_swap_is_persistent_and_one_undo_with_stale_request_rejected(self):
        command=dict(plan_id='original',revision=self.state['revision'],from_id=self.original,to_id=self.targets[0])
        self.assertIn(self.targets[0],self.state['alternatives'][self.original])
        changed=self.library.command('swap-session',command)
        self.assertEqual(changed['schedule']['ids'],[self.targets[0]])
        self.assertEqual(changed['schedule']['quality_key'],self.state['schedule']['quality_key'])
        self.assertEqual(changed['undo_count'],1)
        self.assertEqual(self.store.state()['schedule'],changed['schedule'])
        with self.assertRaises(ValueError): self.library.command('swap-session',command)
        undo=self.library.command('undo',dict(plan_id='original',revision=changed['revision']))
        self.assertEqual(undo['schedule']['ids'],[self.original])

    def test_unchanged_proposal_slot_supports_chained_catalog_choices_and_recovery(self):
        import threading
        from improvement import Improvement
        live=self.library.session('original')
        engine=live.improvement
        engine.status()
        engine.best=copy.deepcopy(self.state['schedule'])
        engine.best['quality_key'][5]-=1
        engine.job=dict(id='run',status='finished',budget=10,completed=1,mode='quick',cancel=threading.Event())
        source=self.original
        for target in self.targets:
            info=engine.status()
            self.assertIn(target,info['alternatives'][source])
            engine.swap(dict(revision=info['revision'],job_id=info['job_id'],review_id=info['review_id'],
                             from_id=source,to_id=target))
            source=target
        fresh=Improvement(live)
        info=fresh.status()
        self.assertEqual(info['comparison']['added'][0]['id'],source)
        self.assertEqual(live.state()['schedule']['ids'],[self.original])
        applied=fresh.apply(dict(revision=info['revision'],job_id=info['job_id'],review_id=info['review_id']))
        self.assertEqual(applied['schedule']['ids'],[source])
