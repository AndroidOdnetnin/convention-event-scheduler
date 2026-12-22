import csv
import io
import tempfile
import unittest
from pathlib import Path
from app import Store, parse_export
from live import LiveSession
from test_app import export
from test_visits import config


def ages(*labels):
    rows=list(csv.DictReader(io.StringIO(export(*(str(i+1) for i in range(len(labels)))))))
    out=io.StringIO()
    writer=csv.DictWriter(out,fieldnames=list(rows[0])+['Age Range'])
    writer.writeheader()
    for row,label in zip(rows,labels):
        row['Age Range']=label
        writer.writerow(row)
    return out.getvalue()


class AgeRuleTests(unittest.TestCase):
    def setUp(self):
        folder=tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.store=Store(Path(folder.name)/'test.db')
        self.session=LiveSession(self.store)

    def change(self,action,**payload):
        return self.session.change(action,dict(payload,revision=self.session.state()['revision']))

    def test_default_is_neutral_and_explicit_age_avoid_skips_kids_occurrence(self):
        text=ages('Kids Only (12 and under)','All Ages')
        state=self.change('import',csv=text)
        self.assertEqual(state['schedule']['ids'],['1'])
        state=self.change('preference',scope='ages',target='Kids Only (12 and under)',level='avoid')
        self.assertEqual(state['schedule']['ids'],['2'])
        self.assertEqual(parse_export(text)[0].get('age_range'),'Kids Only (12 and under)')
        self.assertEqual(state['preferences']['ages'],{'Kids Only (12 and under)':'avoid'})

    def test_legacy_kids_exclusion_does_not_override_neutral_default(self):
        with self.store.connect() as db:
            db.execute("INSERT OR REPLACE INTO settings VALUES('exclude_kids_only','true')")
        state=self.change('import',csv=ages('Kids Only (12 and under)'))
        self.assertEqual(state['preferences']['ages'],{})
        self.assertEqual(state['schedule']['ids'],['1'])

    def test_missing_age_can_be_configured(self):
        self.change('import',csv=export('1'))
        state=self.change('preference',scope='ages',target='',level='avoid')
        self.assertEqual(state['schedule']['ids'],[])

    def test_minimum_ages_unknown_and_family_names_are_not_excluded(self):
        for label in ['All Ages','Preteen (8+)','Teen (13+)','Adult (18+)','Legal Drinking Age (21+)','','Family Friendly']:
            with self.subTest(label=label):
                state=self.change('import',csv=ages(label))
                self.assertEqual(state['schedule']['ids'],['1'])
                self.assertEqual(state['events'][0].get('age_range'),label)
        state=self.change('import',csv=export('1'))
        self.assertEqual(state['schedule']['ids'],['1'])
        self.assertEqual(state['events'][0].get('age_range'),'')

    def test_kids_priority_explanation_and_locked_registration_warning(self):
        state=self.change('import',csv=ages('Kids Only (12 and under)'))
        group=state['events'][0]['group_id']
        self.change('preference',scope='ages',target='Kids Only (12 and under)',level='avoid')
        state=self.change('priority',group_id=group,priority=True)
        self.assertEqual(state['schedule']['ids'],[])
        self.assertIn('age-range',state['schedule']['reasons'][group])
        state=self.change('register',id='1',registered=True)
        self.assertEqual(state['schedule']['ids'],['1'])
        self.assertTrue(any(w['code']=='AVOID_REGISTRATION' for w in state['schedule']['warnings']))
        self.assertTrue(state['schedule']['incomplete'])

    def test_toggle_survives_refresh_restart_and_undo(self):
        self.change('import',csv=ages('Kids Only (12 and under)'))
        initial=self.change('preference',scope='ages',target='Kids Only (12 and under)',level='avoid')
        allowed=self.change('preference',scope='ages',target='Kids Only (12 and under)',level='neutral')
        self.assertEqual(allowed['schedule']['ids'],['1'])
        self.change('import',csv=ages('Kids Only (12 and under)'))
        self.assertEqual(Store(self.store.path).state()['preferences']['ages']['Kids Only (12 and under)'],'neutral')
        self.change('undo')
        restored=self.change('undo')
        self.assertEqual(restored['preferences']['ages']['Kids Only (12 and under)'],'avoid')
        self.assertEqual(restored['schedule']['ids'],initial['schedule']['ids'])
        for bad in ['false',0,True]:
            with self.assertRaises(ValueError): self.change('preference',scope='ages',target='Kids Only (12 and under)',level=bad)
        self.assertEqual(self.session.state(),restored)

    def test_refresh_age_change_recalculates_and_undo_restores(self):
        self.change('import',csv=ages('Kids Only (12 and under)'))
        self.change('preference',scope='ages',target='Kids Only (12 and under)',level='avoid')
        before=self.change('import',csv=ages('All Ages'))
        after=self.change('import',csv=ages('Kids Only (12 and under)'))
        self.assertEqual(after['schedule']['ids'],[])
        restored=self.change('undo')
        self.assertEqual(restored['events'],before['events'])
        self.assertEqual(restored['schedule']['ids'],['1'])

    def test_flexible_and_extra_visits_obey_age_rule(self):
        state=self.change('import',csv=ages('Kids Only (12 and under)'))
        group=state['events'][0]['group_id']
        self.change('preference',scope='ages',target='Kids Only (12 and under)',level='avoid')
        self.change('priority',group_id=group,priority=True)
        state=self.change('visit',group_id=group,config=config())
        self.assertEqual(state['schedule']['visits'],[])
        self.assertIn('age-range',state['schedule']['reasons'][group])
        state=self.change('preference',scope='ages',target='Kids Only (12 and under)',level='neutral')
        self.assertEqual(len(state['schedule']['visits']),1)
        from test_time_rules import event
        from day_rules import defaults
        from visit_planner import plan
        rows=[event('a','a',(14,'09:00'),(14,'10:00')),event('b','b',(14,'12:00'),(14,'13:00')),
              dict(event('hall','hall',(14,'09:00'),(14,'17:00')),excluded=True)]
        result=plan(rows,set(),15,True,defaults(),{'hall':config(timing='fill')},{})
        self.assertEqual(result['visits'],[])

    def test_disabling_age_rule_does_not_override_avoid(self):
        state=self.change('import',csv=ages('Kids Only (12 and under)'))
        group=state['events'][0]['group_id']
        self.change('preference',scope='ages',target='Kids Only (12 and under)',level='avoid')
        self.change('preference',scope='activities',target=group,level='avoid')
        state=self.change('preference',scope='ages',target='Kids Only (12 and under)',level='neutral')
        self.assertEqual(state['schedule']['ids'],[])

    def test_old_plan_is_stale_until_recalculated_with_age_rules(self):
        import json
        state=self.change('import',csv=ages('All Ages'))
        old=dict(state['schedule']);old['age_rules_version']=1
        with self.store.connect() as db:
            db.execute("UPDATE settings SET value=? WHERE key='schedule'",(json.dumps(old),))
        self.assertTrue(self.store.state()['schedule_stale'])
        state=self.change('settings',gap_minutes=15,avoid_repeats=True)
        self.assertFalse(state['schedule_stale'])


class AgePreferenceScoringTests(unittest.TestCase):
    def test_soft_scores_combine_and_activity_overrides_but_avoid_wins(self):
        from preferences import annotate, defaults
        settings=defaults()
        settings['types']['Board']='prefer'
        settings['ages']={'Teen (13+)':'strongly_prefer'}
        event=dict(group_id='g',type='Board',age_range='Teen (13+)')
        self.assertEqual(annotate([event],settings)[0]['preference_score'],3)
        settings['activities']['g']='neutral'
        self.assertEqual(annotate([event],settings)[0]['preference_score'],0)
        settings['ages']['Teen (13+)']='avoid'
        result=annotate([event],settings)[0]
        self.assertTrue(result['excluded'])
        self.assertIn('age range',result['preference_reason'])

    def test_legacy_preferences_and_missing_ages_are_neutral(self):
        from preferences import annotate
        result=annotate([dict(group_id='g')],dict(types={},activities={},type_labels={}))
        self.assertEqual(result[0]['age_range'],'')
        self.assertEqual(result[0]['preference_score'],0)

if __name__=='__main__': unittest.main()
