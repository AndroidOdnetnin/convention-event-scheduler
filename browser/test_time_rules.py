import copy
import unittest
from scheduler import generate
from day_rules import defaults, validate
def event(id, group, start, end, registered=False):
    return dict(id=id,group_id=group,title=id,present=True,registered=registered,
                start=f'2026-01-{start[0]:02d}T{start[1]}:00-06:00',
                end=f'2026-01-{end[0]:02d}T{end[1]}:00-06:00')


class TimeRuleTests(unittest.TestCase):
    def rules(self, **values):
        rules=defaults()
        rules['daily'].update(values)
        return rules

    def test_hard_midnight_blocks_priority_and_preserves_registration(self):
        rows=[event('early','a',(14,'22:00'),(14,'23:00')),
              event('late','b',(15,'00:15'),(15,'01:00'))]
        rules=self.rules(finish_mode='hard',finish='00:00')
        plan=generate(rows,{'b'},time_rules=rules)
        self.assertNotIn('late',plan['ids'])
        self.assertIn('cutoff',plan['reasons']['b'])
        rows[1]['registered']=True
        plan=generate(rows,{'b'},time_rules=rules)
        self.assertIn('late',plan['ids'])
        self.assertTrue(any(w['code']=='ATTENDANCE_CONFLICT' for w in plan['warnings']))

    def test_soft_cutoff_favors_extra_activity_then_less_lateness(self):
        rows=[event('early','a',(14,'22:00'),(14,'23:00')),
              event('late','b',(15,'00:15'),(15,'01:00'))]
        plan=generate(rows,set(),time_rules=self.rules(finish_mode='soft',finish='00:00'))
        self.assertEqual(set(plan['ids']),{'early','late'})
        self.assertTrue(any(w['code']=='SOFT_FINISH' for w in plan['warnings']))

    def test_flexible_meal_moves_and_is_not_an_activity_or_padded(self):
        rules=self.rules()
        rules['daily']['lunch']=dict(enabled=True,start='12:00',end='14:00',minutes=60)
        rows=[event('game','a',(14,'11:00'),(14,'13:00')),
              event('next','b',(14,'14:00'),(14,'15:00'))]
        plan=generate(rows,set(),22,time_rules=rules)
        self.assertEqual(set(plan['ids']),{'game','next'})
        self.assertEqual(plan['activity_count'],2)
        self.assertEqual(len(plan['meals']),1)
        self.assertIn('13:00',plan['meals'][0]['start'])
        self.assertFalse(plan['unmet_meals'])

    def test_impossible_meal_retains_lock_and_reports_incomplete(self):
        rules=self.rules()
        rules['daily']['lunch']=dict(enabled=True,start='12:00',end='14:00',minutes=60)
        plan=generate([event('lock','a',(14,'11:00'),(14,'15:00'),True)],set(),time_rules=rules)
        self.assertEqual(plan['ids'],['lock'])
        self.assertEqual(len(plan['unmet_meals']),1)
        self.assertTrue(plan['incomplete'])

    def test_per_day_override_and_whole_meal_obey_hard_finish(self):
        rules=self.rules(finish_mode='hard',finish='13:00')
        rules['daily']['lunch']=dict(enabled=True,start='12:30',end='14:00',minutes=60)
        rules['overrides']['2026-01-15']=copy.deepcopy(rules['daily'])
        rules['overrides']['2026-01-15']['finish']='15:00'
        rows=[event('a','a',(14,'09:00'),(14,'10:00')),event('b','b',(15,'09:00'),(15,'10:00'))]
        plan=generate(rows,set(),time_rules=rules)
        self.assertEqual(len(plan['meals']),1)
        self.assertEqual(plan['meals'][0]['day'],'2026-01-15')
        self.assertEqual(len(plan['unmet_meals']),1)

    def test_invalid_window_rejected(self):
        rules=self.rules()
        rules['daily']['lunch']['minutes']=200
        with self.assertRaises(ValueError): validate(rules)


if __name__=='__main__': unittest.main()
