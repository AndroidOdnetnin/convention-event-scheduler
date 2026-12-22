import unittest
from preferences import annotate
from visit_planner import plan
from day_rules import defaults
from test_time_rules import event
from test_visits import config

def prefs(types=None,activities=None):
    return dict(types=types or {},activities=activities or {},type_labels={})

def run(rows,preferences,priorities=None,configs=None):
    return plan(annotate(rows,preferences),priorities or set(),0,True,defaults(),configs or {},{})

class PreferenceTests(unittest.TestCase):
    def test_preference_breaks_tie_but_cannot_reduce_activity_count(self):
        rows=[event('long','long',(14,'09:00'),(14,'11:00')),event('a','a',(14,'09:00'),(14,'10:00')),event('b','b',(14,'10:00'),(14,'11:00'))]
        p=prefs(activities={'long':'strongly_prefer','a':'prefer_less','b':'prefer_less'})
        self.assertEqual(set(run(rows,p)['ids']),{'a','b'})
        self.assertEqual(run(rows[:2],p)['ids'],['long'])

    def test_avoid_is_hard_even_when_prioritized(self):
        rows=[dict(event('a','a',(14,'09:00'),(14,'10:00')),type='Miniatures')]
        p=run(rows,prefs(types={'Miniatures':'avoid'},activities={'a':'strongly_prefer'}),{'a'})
        self.assertEqual(p['ids'],[])
        self.assertIn('Avoid',p['reasons']['a'])
        self.assertTrue(p['incomplete'])

    def test_avoided_registration_is_retained_and_warned(self):
        row=event('a','a',(14,'09:00'),(14,'10:00'),True)
        p=run([row],prefs(activities={'a':'avoid'}))
        self.assertEqual(p['ids'],['a'])
        self.assertTrue(any(w['code']=='AVOID_REGISTRATION' for w in p['warnings']))

    def test_neutral_override_and_inherited_levels(self):
        rows=[dict(event('a','a',(14,'09:00'),(14,'10:00')),type='Board Games')]
        self.assertEqual(annotate(rows,prefs(types={'Board Games':'prefer_less'}))[0]['preference_score'],-1)
        self.assertEqual(annotate(rows,prefs(types={'Board Games':'prefer_less'},activities={'a':'neutral'}))[0]['preference_score'],0)
        self.assertTrue(annotate(rows,prefs(types={'Board Games':'prefer'},activities={'a':'avoid'}))[0]['excluded'])

    def test_avoid_excludes_required_and_extra_visits(self):
        rows=[event('hall','hall',(14,'09:00'),(14,'17:00')),event('a','a',(14,'09:00'),(14,'10:00')),event('b','b',(14,'15:00'),(14,'16:00'))]
        p=run(rows,prefs(activities={'hall':'avoid'}),{'hall'},{'hall':config(timing='fill')})
        self.assertFalse(p['visits'])
        self.assertIn('hall',p['unmet'])

    def test_preferred_extra_visit_wins_a_shared_gap(self):
        rows=[event('hall-a','a-hall',(14,'09:00'),(14,'13:00')),event('hall-z','z-hall',(14,'09:00'),(14,'13:00')),event('one','one',(14,'09:00'),(14,'10:00')),event('two','two',(14,'11:00'),(14,'12:00'))]
        p=run(rows,prefs(activities={'z-hall':'strongly_prefer'}),configs={'a-hall':config(timing='fill'),'z-hall':config(timing='fill')})
        self.assertEqual([v['source_id'] for v in p['visits']],['hall-z'])
        self.assertEqual(p['activity_count'],2)

    def test_invalid_level_rejected(self):
        with self.assertRaises(ValueError): annotate([],prefs(types={'Board Games':'maybe'}))

if __name__=='__main__':unittest.main()
