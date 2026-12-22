import unittest
from day_rules import defaults
from test_time_rules import event
from test_visits import config
from visit_planner import plan,validate_visit

class DropInTests(unittest.TestCase):
    def solve(self,rows,cfg,priorities={'hall'},rules=None,locks=None):
        return plan(rows,priorities,15,True,rules or defaults(),{'hall':cfg},locks or {})

    def test_strong_early_window_beats_extra_activity_but_prefer_early_does_not(self):
        rows=[event('hall','hall',(14,'09:00'),(14,'12:00')),event('game','game',(14,'09:00'),(14,'10:00'))]
        soft=self.solve(rows,config(timing='early',gap_minutes=0,arrival_minutes=30))
        strong=self.solve(rows,config(timing='early_priority',gap_minutes=0,arrival_minutes=30))
        self.assertIn('game',soft['ids']);self.assertNotIn('game',strong['ids'])
        self.assertIn('09:00',strong['visits'][0]['start'])
        self.assertFalse(strong['unmet_early'])

    def test_hard_arrival_prevents_early_window_but_late_visit_is_explained(self):
        rules=defaults();rules['daily'].update(start_mode='hard',start='10:00')
        rows=[event('hall','hall',(14,'09:00'),(14,'12:00'))]
        p=self.solve(rows,config(timing='early_priority'),rules=rules)
        self.assertIn('10:00',p['visits'][0]['start'])
        self.assertEqual(len(p['unmet_early']),1)
        self.assertIn('hard attendance',p['unmet_early'][0]['message'])
        self.assertTrue(p['incomplete'])

    def test_exact_window_end_and_zero_buffer_both_sides(self):
        rows=[event('before','a',(14,'08:00'),(14,'09:30'),True),event('hall','hall',(14,'09:00'),(14,'12:00')),event('after','b',(14,'10:00'),(14,'11:00'),True)]
        p=self.solve(rows,config(timing='early_priority',gap_minutes=0,arrival_minutes=30))
        self.assertIn('09:30',p['visits'][0]['start']);self.assertFalse(p['unmet_early'])
        self.assertEqual(set(p['ids']),{'before','after'})

    def test_early_conflicting_registration_is_kept_with_late_visit(self):
        rows=[event('lock','a',(14,'09:00'),(14,'10:00'),True),event('hall','hall',(14,'09:00'),(14,'12:00'))]
        p=self.solve(rows,config(timing='early_priority',gap_minutes=0))
        self.assertEqual(p['ids'],['lock']);self.assertTrue(p['unmet_early'])
        self.assertIn('10:00',p['visits'][0]['start'])

    def test_zero_gap_does_not_remove_normal_event_buffer(self):
        rows=[event('hall','hall',(14,'08:00'),(14,'08:30')),event('a','a',(14,'09:00'),(14,'10:00')),event('b','b',(14,'10:00'),(14,'11:00'))]
        p=self.solve(rows,config(gap_minutes=0))
        self.assertEqual(len(p['ids']),1)

    def test_fill_extra_fits_without_global_buffer(self):
        rows=[event('a','a',(14,'09:00'),(14,'10:00'),True),event('b','b',(14,'10:20'),(14,'11:00'),True),event('hall','hall',(14,'09:00'),(14,'12:00'))]
        p=self.solve(rows,config(timing='fill',gap_minutes=0,minimum=20,maximum=20),priorities=set())
        self.assertEqual(len(p['visits']),1);self.assertEqual(p['visits'][0]['duration'],20)

    def test_legacy_defaults_and_invalid_values(self):
        old=config();normalized=validate_visit(old)
        self.assertEqual(normalized['arrival_minutes'],30);self.assertIsNone(normalized['gap_minutes'])
        self.assertNotIn('gap_minutes',old)
        for patch in [dict(gap_minutes=-1),dict(gap_minutes=True),dict(arrival_minutes=-1),dict(arrival_minutes=1.5)]:
            with self.assertRaises(ValueError):validate_visit(config(**patch))

    def test_settings_persist_and_undo_restores(self):
        import tempfile
        from pathlib import Path
        from app import Store
        from live import LiveSession
        from test_app import export
        with tempfile.TemporaryDirectory() as folder:
            store=Store(Path(folder)/'test.db');session=LiveSession(store)
            def change(action,**data):return session.change(action,dict(data,revision=session.state()['revision']))
            before=change('import',csv=export('1'));group=before['events'][0]['group_id']
            updated=change('visit',group_id=group,config=config(timing='early_priority',arrival_minutes=17,gap_minutes=0,minimum=None))
            self.assertEqual(Store(store.path).state()['visit_configs'][group]['arrival_minutes'],17)
            self.assertEqual(updated['visit_configs'][group]['gap_minutes'],0)
            self.assertIsNone(Store(store.path).state()['visit_configs'][group]['minimum'])
            restored=change('undo');self.assertEqual(restored['visit_configs'],before['visit_configs'])
            self.assertEqual(restored['schedule']['ids'],before['schedule']['ids'])

    def test_avoid_and_full_still_exclude_early_visit(self):
        for field,value in [('excluded',True),('availability','full')]:
            row=dict(event('hall','hall',(14,'09:00'),(14,'12:00')),**{field:value})
            p=self.solve([row],config(timing='early_priority',gap_minutes=0))
            self.assertFalse(p['visits']);self.assertTrue(p['unmet_early'])

    def test_custom_gap_for_two_visits_uses_larger_value(self):
        from transitions import padding
        self.assertEqual(padding(dict(visit=True,gap_minutes=0),dict(visit=True,gap_minutes=10),15),600)

    def test_pruning_preserves_states_ready_for_future_early_visit(self):
        from scheduler import generate
        rows=[event(str(i),str(i),(14,'13:00'),(14,'13:30')) for i in range(12)]
        rows.append(dict(event('visit','hall',(14,'13:00'),(14,'14:00')),visit=True,early_eligible=True,gap_minutes=0))
        rules=defaults();rules['daily']['lunch']=dict(enabled=True,start='12:00',end='14:00',minutes=60)
        p=generate(rows,{'hall'},15,True,max_states=4,time_rules=rules)
        self.assertIn('visit',p['ids'])
        self.assertEqual(len(p['meals']),1)

    def test_optional_minimum_and_maximum(self):
        self.assertIsNone(validate_visit(config(minimum=None))['minimum'])
        self.assertIsNone(validate_visit(config(maximum=None))["maximum"])
        for patch in [dict(maximum=0),dict(minimum=0),dict(minimum=True),dict(minimum=61,maximum=60)]:
            with self.assertRaises(ValueError):validate_visit(config(**patch))

    def test_preferred_duration_shortens_to_opening_window(self):
        rows=[event('hall','hall',(14,'09:00'),(14,'09:07'))]
        p=self.solve(rows,config(duration=60,minimum=None,maximum=60))
        self.assertEqual(p['visits'][0]['duration'],7)

    def test_prefers_full_duration_when_nothing_else_needs_the_time(self):
        rows=[event('hall','hall',(14,'09:00'),(14,'12:00'))]
        p=self.solve(rows,config(duration=60,minimum=None,maximum=90,timing='early_priority'))
        self.assertEqual(p['visits'][0]['duration'],60)
        self.assertIn('09:00',p['visits'][0]['start'])

    def test_shortens_to_fit_another_activity_but_never_below_explicit_minimum(self):
        rows=[event('hall','hall',(14,'09:00'),(14,'10:00')),event('game','game',(14,'09:20'),(14,'10:00'))]
        cfg=config(duration=60,minimum=None,maximum=60,gap_minutes=0,timing='early_priority',arrival_minutes=15)
        p=self.solve(rows,cfg)
        self.assertEqual(p['ids'],['game']);self.assertEqual(p['visits'][0]['duration'],20)
        cfg['minimum']=30;p=self.solve(rows,cfg)
        self.assertEqual(p['ids'],[]);self.assertEqual(p['visits'][0]['duration'],60)

    def test_maximum_caps_preferred_visit_and_empty_minimum_allows_extra(self):
        p=self.solve([event('hall','hall',(14,'09:00'),(14,'12:00'))],config(duration=60,minimum=None,maximum=25))
        self.assertEqual(p['visits'][0]['duration'],25)
        rows=[event('a','a',(14,'09:00'),(14,'10:00'),True),event('b','b',(14,'10:05'),(14,'11:00'),True),event('hall','hall',(14,'09:00'),(14,'12:00'))]
        p=self.solve(rows,config(timing='fill',gap_minutes=0,minimum=None,maximum=60),priorities=set())
        self.assertEqual(p['visits'][0]['duration'],5)
