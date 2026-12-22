import tempfile
import unittest
from pathlib import Path
from app import Store
from test_app import export


class GroupTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.path=Path(self.temp.name)/'test.db'
        self.store=Store(self.path)
        self.store.import_csv(export('1','2'))

    def tearDown(self):
        self.temp.cleanup()

    def test_group_assignment_and_priority_survive_refresh_and_restart(self):
        self.store.assign_group('1', name='Different Experience')
        group=next(e for e in self.store.state()['events'] if e['id']=='1')['group_id']
        self.store.prioritize(group, True)
        self.store.import_csv(export('1','2').replace('Waterdeep','Renamed Source'))
        saved=Store(self.path).state()
        one=next(e for e in saved['events'] if e['id']=='1')
        self.assertEqual(one['group_id'],group)
        self.assertTrue(next(g for g in saved['groups'] if g['id']==group)['priority'])
        self.store.assign_group('2', group_id=group)
        self.assertEqual(len({e['group_id'] for e in self.store.state()['events']}),1)

    def test_generation_is_saved_and_edits_make_it_stale(self):
        state=self.store.generate_schedule(15,True)
        self.assertEqual(len(state['schedule']['ids']),1)
        self.assertFalse(state['schedule_stale'])
        self.store.register('2',True)
        self.assertTrue(Store(self.path).state()['schedule_stale'])
        state=self.store.generate_schedule(15,True)
        self.assertEqual(state['schedule']['ids'],['2'])
        self.assertFalse(state['schedule_stale'])

    def test_invalid_group_changes_do_not_modify_data(self):
        before=self.store.state()
        with self.assertRaises(ValueError): self.store.assign_group('1',group_id='missing')
        with self.assertRaises(ValueError): self.store.assign_group('missing',name='New')
        self.assertEqual(before,self.store.state())

    def test_moving_all_sessions_does_not_silently_drop_priority(self):
        old=self.store.state()['events'][0]['group_id']
        self.store.prioritize(old,True)
        self.store.assign_group('1',name='Replacement')
        new=next(e for e in self.store.state()['events'] if e['id']=='1')['group_id']
        self.store.assign_group('2',group_id=new)
        state=self.store.generate_schedule(15,True)
        self.assertIn(old,state['schedule']['unmet'])
        self.assertTrue(next(g for g in state['groups'] if g['id']==old)['priority'])

if __name__=='__main__': unittest.main()
