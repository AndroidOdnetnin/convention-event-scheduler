import unittest
from visit_planner import plan, validate_visit
from test_time_rules import event
from day_rules import defaults

def config(**changes):
    return dict(dict(mode='flexible',timing='best',duration=30,minimum=15,maximum=60,required_days=[]),**changes)

class VisitTests(unittest.TestCase):
    def test_required_visit_is_short_and_fits_between_games(self):
        rows=[event('hall','hall',(14,'09:00'),(14,'17:00')),event('a','a',(14,'09:00'),(14,'12:00')),event('b','b',(14,'13:00'),(14,'17:00'))]
        p=plan(rows,{'hall'},15,True,defaults(),{'hall':config()}, {})
        self.assertEqual(set(p['ids']),{'a','b'})
        self.assertEqual(len(p['visits']),1)
        self.assertIn('12:15',p['visits'][0]['start'])
        self.assertEqual(p['activity_count'],3)

    def test_fill_free_time_adds_multiple_without_changing_main_score(self):
        rows=[event('hall','hall',(14,'09:00'),(14,'17:00')),
              event('a','a',(14,'10:00'),(14,'11:00')),event('b','b',(14,'12:00'),(14,'13:00')),event('c','c',(14,'15:00'),(14,'16:00'))]
        p=plan(rows,set(),15,True,defaults(),{'hall':config(timing='fill')},{})
        self.assertEqual(p['activity_count'],3)
        self.assertGreaterEqual(len(p['visits']),2)
        for v in p['visits']:
            self.assertTrue(v['extra'])
            self.assertTrue(15<=v['duration']<=60)

    def test_each_required_day_survives_avoid_repeats(self):
        rows=[event('one','hall',(14,'09:00'),(14,'17:00')),event('two','hall',(15,'09:00'),(15,'17:00'))]
        p=plan(rows,set(),15,True,defaults(),{'hall':config(timing='fill',required_days=['2026-01-14','2026-01-15'])},{})
        self.assertEqual({v['day'] for v in p['visits'] if not v['extra']},{'2026-01-14','2026-01-15'})
        self.assertEqual(p['priority_count'],2)

    def test_early_chooses_opening_when_objectives_tie(self):
        p=plan([event('hall','hall',(14,'09:00'),(14,'17:00'))],{'hall'},15,True,defaults(),{'hall':config(timing='early')},{})
        self.assertIn('09:00',p['visits'][0]['start'])

    def test_locked_visit_survives_shortened_window_and_cutoff(self):
        row=event('hall','hall',(14,'12:00'),(14,'13:00'),True)
        rules=defaults();rules['daily'].update(finish_mode='hard',finish='12:00')
        locks={'hall':dict(start='2026-01-14T11:00:00-06:00',end='2026-01-14T11:30:00-06:00')}
        p=plan([row],set(),15,True,rules,{'hall':config()},locks)
        self.assertEqual(p['visits'][0]['start'],locks['hall']['start'])
        self.assertTrue(any(w['code']=='VISIT_WINDOW_CHANGED' for w in p['warnings']))

    def test_missing_required_day_is_visible(self):
        p=plan([event('hall','hall',(14,'09:00'),(14,'17:00'))],set(),15,True,defaults(),{'hall':config(required_days=['2026-01-15'])},{})
        self.assertTrue(p['unmet'])
        self.assertTrue(p['incomplete'])

    def test_meals_remain_when_day_contains_only_a_gap_filling_opportunity(self):
        rules=defaults();rules['daily']['lunch']['enabled']=True
        p=plan([event('hall','hall',(14,'09:00'),(14,'17:00'))],set(),15,True,rules,{'hall':config(timing='fill')},{})
        self.assertEqual(len(p['meals']),1)
        self.assertEqual(p['activity_count'],0)

    def test_invalid_minimum_rejected(self):
        with self.assertRaises(ValueError): validate_visit(config(minimum=90,maximum=30))

if __name__=='__main__':unittest.main()
