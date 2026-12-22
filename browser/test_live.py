import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from app import Store
from live import LiveSession
from test_app import export


class LiveTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.temp.name) / 'test.db')
        self.session = LiveSession(self.store)

    def tearDown(self):
        self.temp.cleanup()

    def change(self, action, **payload):
        return self.session.change(action, dict(payload, revision=self.session.state()['revision']))

    def test_import_registration_settings_and_undo_restore_exact_plan(self):
        imported = self.change('import', csv=export('1', '2'))
        self.assertIsNotNone(imported['schedule'])
        locked = self.change('register', id='2', registered=True)
        self.assertEqual(locked['schedule']['ids'], ['2'])
        changed = self.change('settings', gap_minutes=23, avoid_repeats=False)
        self.assertEqual(changed['schedule']['gap_minutes'], 23)
        restored = self.change('undo')
        self.assertEqual(restored['schedule']['ids'], locked['schedule']['ids'])
        self.assertEqual(restored['schedule']['generated_at'], locked['schedule']['generated_at'])
        self.assertEqual(restored['schedule']['gap_minutes'], 15)
        self.assertGreater(restored['revision'], changed['revision'])
        self.assertFalse(restored['schedule_stale'])
        self.change('undo')
        empty = self.change('undo')
        self.assertEqual(empty['events'], [])
        self.assertFalse(empty['undo_count'])

    def test_failed_solve_rolls_back_edit_and_history(self):
        before = self.change('import', csv=export('1', '2'))
        with patch.object(self.store, 'generate_schedule', side_effect=ValueError('test failure')):
            with self.assertRaises(ValueError): self.change('register', id='2', registered=True)
        self.assertEqual(self.session.state(), before)

    def test_stale_tab_cannot_edit_or_undo(self):
        before = self.change('import', csv=export('1', '2'))
        self.change('register', id='2', registered=True)
        for action, data in [('undo', {}), ('register', dict(id='1', registered=True))]:
            with self.assertRaisesRegex(ValueError, 'Reload'):
                self.session.change(action, dict(data, revision=before['revision']))

    def test_refresh_and_group_undo_restore_source_and_priorities(self):
        before = self.change('import', csv=export('1', '2'))
        group = before['events'][0]['group_id']
        self.change('priority', group_id=group, priority=True)
        prior = self.change('group', id='1', name='Separate')
        self.change('import', csv=export('1').replace('Waterdeep', 'New Title'))
        restored = self.change('undo')
        self.assertEqual(restored['events'], prior['events'])
        self.assertEqual(restored['groups'], prior['groups'])
        restored = self.change('undo')
        self.assertEqual(len({e['group_id'] for e in restored['events']}), 1)
        self.assertTrue(restored['groups'][0]['priority'])

    def test_history_capped_and_restart_keeps_plan_but_clears_history(self):
        self.change('import', csv=export('1'))
        for i in range(102): self.change('settings', gap_minutes=i % 2, avoid_repeats=True)
        before = self.session.state()
        self.assertEqual(before['undo_count'], 100)
        restarted = LiveSession(Store(self.store.path)).state()
        self.assertEqual(restarted['schedule'], before['schedule'])
        self.assertEqual(restarted['undo_count'], 0)

    def test_invalid_settings_preserve_state(self):
        before = self.change('import', csv=export('1'))
        with self.assertRaises(ValueError): self.change('settings', gap_minutes=-1, avoid_repeats=True)
        self.assertEqual(self.session.state(), before)

    def test_time_rules_persist_and_undo_with_their_meals(self):
        import copy
        before=self.change('import',csv=export('1','2'))
        rules=copy.deepcopy(before['time_rules'])
        rules['daily']['lunch']['enabled']=True
        changed=self.change('time-rules',time_rules=rules)
        self.assertEqual(changed['time_rules'],rules)
        self.assertEqual(Store(self.store.path).state()['time_rules'],rules)
        restored=self.change('undo')
        self.assertEqual(restored['time_rules'],before['time_rules'])
        self.assertEqual(restored['schedule']['meals'],before['schedule']['meals'])
        rules['daily']['lunch']['minutes']=999
        with self.assertRaises(ValueError): self.change('time-rules',time_rules=rules)
        self.assertEqual(self.session.state(),restored)

    def test_visit_config_registration_refresh_and_undo(self):
        from test_visits import config
        before=self.change('import',csv=export('1','2'))
        group=before['events'][0]['group_id']
        state=self.change('visit',group_id=group,config=config())
        visit=state['schedule']['visits'][0]
        state=self.change('register',id=visit['source_id'],registered=True,visit_start=visit['start'],visit_minutes=30)
        locked=state['visit_locks'][visit['source_id']]
        with self.assertRaises(ValueError): self.change('visit',group_id=group,config=config(mode='fixed'))
        self.assertEqual(self.session.state(),state)
        refreshed=self.change('import',csv=export('1','2').replace('Waterdeep','New Title'))
        self.assertEqual(refreshed['visit_locks'][visit['source_id']],locked)
        self.assertEqual(Store(self.store.path).state()['visit_configs'],state['visit_configs'])
        self.change('undo')
        undone=self.change('undo')
        self.assertFalse(undone['visit_locks'])
        self.assertFalse(any(e['registered'] for e in undone['events']))

    def test_recorded_fixed_session_cannot_silently_shrink(self):
        from test_visits import config
        self.change('import',csv=export('1'))
        before=self.change('register',id='1',registered=True)
        with self.assertRaises(ValueError): self.change('visit',group_id=before['events'][0]['group_id'],config=config())
        self.assertEqual(before,self.session.state())

    def test_preferences_and_type_labels_survive_refresh_and_undo(self):
        before=self.change('import',csv=export('1','2'))
        group=before['events'][0]['group_id'];source_type=before['events'][0]['type']
        self.change('preference',scope='types',target=source_type,level='prefer_less')
        self.change('preference',scope='activities',target=group,level='strongly_prefer')
        renamed=self.change('type-label',source_type=source_type,label='My Board Games')
        self.assertEqual(renamed['events'][0]['type'],source_type)
        self.assertEqual(renamed['events'][0]['preference_score'],2)
        self.change('import',csv=export('1','2').replace('Waterdeep','Renamed Source'))
        restarted=Store(self.store.path).state()
        self.assertEqual(restarted['preferences'],renamed['preferences'])
        self.change('undo')
        self.change('undo')
        inherited=self.change('undo')
        self.assertEqual(inherited['events'][0]['preference_score'],-1)
        self.assertFalse(inherited['preferences']['type_labels'])
        with self.assertRaises(ValueError): self.change('preference',scope='types',target=source_type,level='invalid')
        self.assertEqual(self.session.state(),inherited)

    def test_avoid_priority_conflict_then_registration_is_preserved(self):
        before=self.change('import',csv=export('1','2'))
        group=before['events'][0]['group_id']
        self.change('priority',group_id=group,priority=True)
        excluded=self.change('preference',scope='activities',target=group,level='avoid')
        self.assertEqual(excluded['schedule']['ids'],[])
        self.assertIn('Avoid',excluded['schedule']['reasons'][group])
        locked=self.change('register',id='1',registered=True)
        self.assertEqual(locked['schedule']['ids'],['1'])
        self.assertTrue(any(w['code']=='AVOID_REGISTRATION' for w in locked['schedule']['warnings']))


if __name__ == '__main__': unittest.main()
