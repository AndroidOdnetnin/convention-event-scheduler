import copy
import tempfile
import unittest
from pathlib import Path
from day_rules import defaults, validate
from scheduler import generate
from test_time_rules import event
from visit_planner import plan
from test_visits import config
from app import Store
from live import LiveSession
from test_app import export

class StartRuleTests(unittest.TestCase):
    def rules(self,mode='hard',start='10:00'):
        r=defaults();r['daily'].update(start_mode=mode,start=start);return r

    def test_legacy_defaults_do_not_restrict_arrival(self):
        r=defaults();r['daily'].pop('start_mode',None);r['daily'].pop('start',None)
        r['overrides']['2026-01-15']=copy.deepcopy(r['daily'])
        result=validate(r)
        self.assertEqual(result['daily']['start_mode'],'none')
        self.assertEqual(result['overrides']['2026-01-15']['start_mode'],'none')
        self.assertNotIn('start_mode',r['daily'])

    def test_hard_start_boundary_priority_and_registration(self):
        rows=[event('early','a',(14,'09:00'),(14,'10:00')),event('on','b',(14,'10:00'),(14,'11:00'))]
        r=self.rules();p=generate(rows,{'a'},0,time_rules=r)
        self.assertEqual(p['ids'],['on']);self.assertIn('start',p['reasons']['a'])
        rows[0]['registered']=True;p=generate(rows,{'a'},0,time_rules=r)
        self.assertEqual(set(p['ids']),{'early','on'})
        self.assertTrue(any(w['code']=='ATTENDANCE_CONFLICT' for w in p['warnings']))

    def test_soft_start_keeps_extra_activity_and_breaks_count_ties(self):
        rows=[event('early','a',(14,'09:00'),(14,'10:00')),event('later','b',(14,'10:00'),(14,'11:00'))]
        p=generate(rows,set(),0,time_rules=self.rules('soft'))
        self.assertEqual(len(p['ids']),2);self.assertTrue(any(w['code']=='SOFT_START' for w in p['warnings']))
        rows[1]['group_id']='a'
        self.assertEqual(generate(rows,set(),0,time_rules=self.rules('soft'))['ids'],['later'])

    def test_override_and_overnight_day_ownership(self):
        r=self.rules(start='23:00');r['overrides']['2026-01-15']=copy.deepcopy(r['daily']);r['overrides']['2026-01-15']['start']='09:00'
        rows=[event('night','a',(15,'00:30'),(15,'01:00')),event('morning','b',(15,'09:00'),(15,'10:00'))]
        self.assertEqual(len(generate(rows,set(),time_rules=r)['ids']),2)

    def test_meals_fit_after_arrival_and_impossible_meals_are_reported(self):
        r=self.rules(start='12:07');r['daily']['lunch']=dict(enabled=True,start='12:00',end='14:00',minutes=60)
        rows=[event('later','a',(14,'15:00'),(14,'16:00'))]
        p=generate(rows,set(),time_rules=r);self.assertIn('12:07',p['meals'][0]['start'])
        r['daily']['start']='13:30';self.assertEqual(len(generate(rows,set(),time_rules=r)['unmet_meals']),1)

    def test_flexible_visit_can_start_at_exact_arrival(self):
        rows=[event('hall','hall',(14,'09:00'),(14,'10:37'))]
        p=plan(rows,{'hall'},15,True,self.rules(start='10:07'),{'hall':config(duration=30)},{})
        self.assertEqual(len(p['visits']),1);self.assertIn('10:07',p['visits'][0]['start'])

    def test_fill_visits_respect_soft_arrival_even_between_locks(self):
        rows=[event('lock','a',(14,'08:00'),(14,'09:00'),True),event('next','b',(14,'13:00'),(14,'14:00'),True),event('hall','hall',(14,'08:00'),(14,'14:00'))]
        p=plan(rows,set(),0,True,self.rules('soft','11:07'),{'hall':config(timing='fill')},{})
        self.assertTrue(p['visits']);self.assertIn('11:07',p['visits'][0]['start'])

    def test_invalid_mode_clock_and_reversed_hard_bounds(self):
        for patch in [dict(start_mode='bad'),dict(start='27:00'),dict(finish_mode='hard',finish='09:00')]:
            r=self.rules();r['daily'].update(patch)
            with self.assertRaises(ValueError):validate(r)

    def test_start_rule_persists_and_undo_restores_plan(self):
        with tempfile.TemporaryDirectory() as directory:
            store=Store(Path(directory)/'test.db');session=LiveSession(store)
            def change(action,**data):return session.change(action,dict(data,revision=session.state()['revision']))
            before=change('import',csv=export('1'))
            after=change('time-rules',time_rules=self.rules(start='18:00'))
            self.assertEqual(after['schedule']['ids'],[])
            self.assertEqual(Store(store.path).state()['time_rules']['daily']['start'],'18:00')
            restored=change('undo');self.assertEqual(restored['schedule']['ids'],before['schedule']['ids'])
            self.assertEqual(restored['time_rules']['daily']['start_mode'],'none')
