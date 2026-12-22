import copy
import tempfile
import unittest
from pathlib import Path
from day_rules import defaults
from test_time_rules import event
from test_visits import config as visit_config
from deadline_planner import plan, deadline_times
from app import Store
from live import LiveSession
from test_app import export


def config(**changes):
    return dict(mode='deadline',behavior='reminder',reminder_time=None,deadline_time=None,earliest_time=None,task_minutes=15,**changes) if not changes else dict(config(),**changes)


class DeadlineTests(unittest.TestCase):
    def solve(self,rows,c=None,priorities=(),rules=None,repeats=True):
        return plan(rows,set(priorities),15,repeats,rules or defaults(),{'call':c or config()}, {})

    def test_reminder_defaults_overlap_and_priority_do_not_consume_attendance(self):
        rows=[event('call','call',(16,'22:00'),(16,'23:00')),event('game','g',(16,'21:00'),(16,'23:30'))]
        original=copy.deepcopy(rows)
        p=self.solve(rows,priorities={'call'})
        self.assertEqual(p['ids'],['game']);self.assertEqual(p['activity_count'],1)
        self.assertEqual(p['priority_total'],0);self.assertFalse(p['unmet'])
        r=p['reminders'][0]
        self.assertIn('22:00',r['start']);self.assertEqual(r['start'],r['end']);self.assertIn('23:00',r['deadline'])
        self.assertEqual(rows,original)

    def test_repeats_and_full_reminders_survive_but_avoid_does_not(self):
        a=event('a','call',(16,'22:00'),(16,'23:00'));a['availability']='full'
        b=event('b','call',(17,'12:00'),(17,'13:00'))
        p=self.solve([a,b]);self.assertEqual(len(p['reminders']),2)
        b['excluded']=True;p=self.solve([a,b]);self.assertEqual(len(p['reminders']),1)

    def test_reminder_outside_hard_attendance_and_meal_calendar_retained(self):
        rules=defaults();rules['daily'].update(finish_mode='hard',finish='20:00');rules['daily']['lunch']['enabled']=True
        p=self.solve([event('call','call',(16,'22:00'),(16,'23:00'))],rules=rules)
        self.assertEqual(len(p['reminders']),1);self.assertEqual(len(p['meals']),1)

    def test_midnight_defaults_and_clock_overrides(self):
        e=event('call','call',(16,'23:00'),(17,'01:00'))
        t=deadline_times(e,config(reminder_time='00:00',earliest_time='20:00'))
        self.assertEqual(t['reminder'],'2026-01-17T00:00:00-06:00');self.assertIn('2026-01-16T20:00',t['earliest'])
        self.assertEqual(t['deadline'],'2026-01-17T01:00:00-06:00')

    def test_task_priority_beats_game_and_does_not_count_as_activity(self):
        rows=[event('call','call',(16,'22:00'),(16,'23:00')),event('game','g',(16,'21:00'),(16,'23:30'))]
        c=config(behavior='task')
        optional=self.solve(rows,c);self.assertEqual(optional['ids'],['game']);self.assertFalse(optional['tasks'])
        required=self.solve(rows,c,{'call'});self.assertEqual(required['ids'],[]);self.assertEqual(len(required['tasks']),1)
        self.assertEqual(required['activity_count'],0);self.assertEqual(required['priority_count'],1)

    def test_optional_task_fills_space_once_even_with_repeats_enabled(self):
        rows=[event('call','call',(16,'22:00'),(16,'23:00')),event('game','g',(16,'20:00'),(16,'21:00'))]
        p=self.solve(rows,config(behavior='task'),repeats=False)
        self.assertEqual(p['ids'],['game']);self.assertEqual(len(p['tasks']),1);self.assertEqual(p['activity_count'],1)

    def test_optional_task_does_not_displace_more_preferred_activity(self):
        preferred=event('preferred','p',(16,'21:00'),(16,'23:30'));preferred['preference_score']=2
        neutral=event('neutral','n',(16,'21:00'),(16,'22:00'))
        p=self.solve([preferred,neutral,event('call','call',(16,'22:00'),(16,'23:00'))],config(behavior='task'))
        self.assertEqual(p['ids'],['preferred']);self.assertFalse(p['tasks'])

    def test_import_refresh_moves_default_reminder_and_retains_override(self):
        with tempfile.TemporaryDirectory() as d:
            store=Store(Path(d)/'test.db');store.import_csv(export('1'))
            g=store.state()['events'][0]['group_id'];store.set_visit(g,config())
            store.import_csv(export('1').replace('15:00:00','16:00:00'));s=store.generate_schedule(15,True)
            self.assertIn('10:00',s['schedule']['reminders'][0]['start'])
            store.set_visit(g,config(reminder_time='09:30'))
            store.import_csv(export('1').replace('15:00:00','17:00:00'));s=store.generate_schedule(15,True)
            self.assertIn('09:30',s['schedule']['reminders'][0]['start']);self.assertIn('12:00',s['schedule']['reminders'][0]['deadline'])

    def test_earlier_start_and_exact_deadline_with_buffer(self):
        rows=[event('call','call',(16,'22:00'),(16,'23:00')),event('lock','l',(16,'21:45'),(16,'23:30'),True)]
        c=config(behavior='task',earliest_time='21:00',deadline_time='21:30',reminder_time='21:00',task_minutes=30)
        p=self.solve(rows,c,{'call'});self.assertEqual(p['ids'],['lock'])
        self.assertIn('21:00',p['tasks'][0]['start']);self.assertIn('21:30',p['tasks'][0]['end'])

    def test_locks_hard_limits_and_meals_block_prioritized_task_with_reason(self):
        e=event('call','call',(16,'22:00'),(16,'23:00'))
        c=config(behavior='task',task_minutes=60)
        rules=defaults();rules['daily'].update(finish_mode='hard',finish='22:30')
        p=self.solve([e],c,{'call'},rules);self.assertFalse(p['tasks']);self.assertIn('call',p['reasons'])
        locked=event('lock','l',(16,'21:00'),(16,'23:30'),True)
        p=self.solve([e,locked],c,{'call'});self.assertEqual(p['ids'],['lock']);self.assertFalse(p['tasks']);self.assertTrue(p['unmet'])
        rules=defaults();rules['daily']['dinner']=dict(enabled=True,start='22:00',end='23:00',minutes=60)
        p=self.solve([e],c,{'call'},rules);self.assertEqual(len(p['meals']),1);self.assertFalse(p['tasks'])

    def test_registered_source_is_never_converted_to_marker(self):
        e=event('call','call',(16,'22:00'),(16,'23:00'),True)
        p=self.solve([e]);self.assertEqual(p['ids'],['call']);self.assertFalse(p['reminders'])

    def test_invalid_updated_source_window_warns_instead_of_crashing(self):
        p=self.solve([event('call','call',(16,'22:30'),(16,'23:00'))],config(behavior='task',task_minutes=60),{'call'})
        self.assertFalse(p['tasks']);self.assertTrue(p['warnings']);self.assertTrue(p['unmet'])

    def test_reminder_only_day_keeps_meals_when_another_day_has_flexible_visits(self):
        rules=defaults();rules['daily']['lunch']['enabled']=True;rules['daily']['dinner']['enabled']=True
        rows=[event('call','call',(16,'22:00'),(16,'23:00')),event('hall','hall',(17,'09:00'),(17,'11:00'))]
        p=plan(rows,set(),15,True,rules,{'call':config(),'hall':visit_config()}, {})
        self.assertEqual(len(p['meals']),4);self.assertEqual(len(p['reminders']),1)

    def test_task_and_flexible_visit_do_not_overlap(self):
        rows=[event('call','call',(16,'22:00'),(16,'23:00')),event('hall','hall',(16,'22:00'),(16,'23:00'))]
        p=plan(rows,{'call','hall'},15,True,defaults(),{'call':config(behavior='task',task_minutes=30),'hall':visit_config(duration=30,minimum=30,maximum=30)}, {})
        self.assertEqual(len(p['tasks'])+len(p['visits']),1);self.assertTrue(p['unmet'])

    def test_store_roundtrip_undo_validation_and_registration_guard(self):
        with tempfile.TemporaryDirectory() as d:
            store=Store(Path(d)/'test.db');store.import_csv(export('1'));store.generate_schedule(15,True)
            session=LiveSession(store);before=session.state();g=before['events'][0]['group_id']
            changed=session.change('visit',dict(group_id=g,config=config(),revision=before['revision']))
            self.assertEqual(Store(store.path).state()['visit_configs'][g],config())
            self.assertEqual(changed['events'],before['events']);self.assertEqual(len(changed['schedule']['reminders']),1)
            with self.assertRaises(ValueError): store.register('1',True)
            with self.assertRaises(ValueError): store.set_visit(g,config(behavior='task',task_minutes=90))
            with self.assertRaises(ValueError): store.set_visit(g,config(reminder_time='23:00',deadline_time='08:00'))
            undone=session.change('undo',dict(revision=changed['revision']))
            self.assertEqual(undone['visit_configs'],before['visit_configs']);self.assertEqual(undone['schedule']['ids'],before['schedule']['ids'])
            store.register('1',True)
            with self.assertRaises(ValueError): store.set_visit(g,config())

if __name__=='__main__': unittest.main()
