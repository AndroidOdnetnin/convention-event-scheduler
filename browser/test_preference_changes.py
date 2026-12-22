import copy,tempfile,unittest
from pathlib import Path
from app import Store
from live import LiveSession
from test_app import export

class PreferenceChangesTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.store=Store(Path(self.tmp.name)/'test.db');self.live=LiveSession(self.store)
        self.change('import',csv=export('1','2'))
        self.group=self.store.state()['events'][0]['group_id']
        self.kind=self.store.state()['events'][0]['type']
    def change(self,action,**values):
        return self.live.change(action,dict(values,revision=self.live.state()['revision']))
    def rows(self):
        state=self.store.state();self.assertIn('preference_changes',state)
        return state['preference_changes']
    def test_activity_reset_inherits_type_and_undo_restores_override(self):
        self.change('preference',scope='types',target=self.kind,level='strongly_prefer')
        self.change('preference',scope='activities',target=self.group,level='prefer')
        row=next(r for r in self.rows() if r['category']=='Activities')
        self.assertIn('Strongly Prefer',row['reset_to']);self.assertIn(self.kind,row['reset_to'])
        self.change(row['action'],**row['payload'])
        self.assertNotIn(self.group,self.store.state()['preferences']['activities'])
        self.assertEqual(self.store.state()['events'][0]['preference_level'],'strongly_prefer')
        self.change('undo');self.assertEqual(self.store.state()['preferences']['activities'][self.group],'prefer')
    def test_explicit_neutral_remains_visible(self):
        self.change('preference',scope='activities',target=self.group,level='neutral')
        self.assertTrue(any(r['value']=='neutral' for r in self.rows()))
    def test_guest_reset_preserves_guest_marker_and_explains_listing(self):
        self.change('session-rule',id='1',scope='title',guest=True,policy='prefer')
        self.change('session-rule',id='1',scope='session',guest=True,policy='none')
        row=next(r for r in self.rows() if r['key']=='session:1:policy')
        self.assertIn('Prefer Guest Sessions',row['reset_to'])
        self.change(row['action'],**row['payload'])
        self.assertEqual(self.store.state()['session_rules']['session']['1'],dict(guest=True,policy=None))
    def test_missing_session_still_reviewable(self):
        self.change('quick-avoid',scope='sessions',target='2',avoid=True)
        self.change('import',csv=export('1'))
        row=next(r for r in self.rows() if r['key']=='avoid:sessions:2')
        self.assertIn('Missing From Latest Import',row['name'])
    def test_family_reset_preserves_mapping_and_other_choices(self):
        config=dict(name='Games',repeat_rule='family',priority=True,preferred_variant='Base',required_variants=[],members={self.group:'Base'},bgg_id='123',variant_bgg_ids={},guest_policy='prefer',tournament=False)
        state=self.change('family',config=config);fid=next(iter(state['families']))
        row=next(r for r in self.rows() if r['key']==f'family:{fid}:preferred_variant')
        self.change(row['action'],**row['payload'])
        family=self.store.state()['families'][fid]
        self.assertIsNone(family['preferred_variant']);self.assertTrue(family['priority'])
        self.assertEqual(family['members'],config['members']);self.assertEqual(family['bgg_id'],'123')

    def test_mixed_age_inheritance_and_independent_avoid(self):
        from preference_changes import build_rows
        self.change('preference',scope='types',target=self.kind,level='strongly_prefer')
        self.change('preference',scope='activities',target=self.group,level='prefer')
        state=self.store.state()
        state['events'][0]['age_range']='Kids Only'
        state['events'][1]['age_range']='Adults'
        state['preferences']['ages']['Kids Only']='avoid'
        row=next(r for r in build_rows(state) if r['category']=='Activities')
        self.assertIn('Avoid',row['reset_to']);self.assertIn('Strongly Prefer',row['reset_to'])
        self.assertIn('Kids Only',row['reset_to']);self.assertIn('Adults',row['reset_to'])
        self.change('preference',scope='types',target=self.kind,level='avoid')
        row=next(r for r in self.rows() if r['category']=='Activities')
        self.change(row['action'],**row['payload'])
        self.assertTrue(all(e['excluded'] for e in self.store.state()['events']))

    def test_duplicate_reset_is_isolated_and_new_plan_has_no_slider_override(self):
        from plans import PlanLibrary
        self.change('preference',scope='activities',target=self.group,level='prefer')
        library=PlanLibrary(self.store);original=library.state()
        duplicate=library.command('plan-create',dict(plan_id='original',revision=original['revision'],name='Copy',mode='duplicate'))
        row=next(r for r in duplicate['preference_changes'] if r['category']=='Activities')
        library.command(row['action'],dict(row['payload'],plan_id=duplicate['plan_id'],revision=duplicate['revision']))
        self.assertEqual(library.state('original')['preferences']['activities'][self.group],'prefer')
        fresh=library.command('plan-create',dict(plan_id='original',revision=original['revision'],name='New',mode='new'))
        self.assertFalse(any(r['editor']=='slider' for r in fresh['preference_changes']))

    def test_variant_comparison_is_a_match_count(self):
        from improvement import compare
        before=dict(quality_key=[0]*14,ids=[])
        before['quality_key'][10]=-1
        after=dict(quality_key=[0]*14,ids=[])
        result=compare(before,after,[])
        self.assertEqual(result['metrics'],[dict(label='Preferred Variant Matches',before=1,after=0,unit='')])

if __name__=='__main__':unittest.main()
