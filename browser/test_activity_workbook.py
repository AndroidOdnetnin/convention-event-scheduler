import tempfile
import unittest
from pathlib import Path
from app import Store
from live import LiveSession
from test_app import export


class ActivityWorkbookTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.store = Store(Path(self.temp.name)/'plan.db')
        self.store.import_csv(export('1','2'))
        self.store.generate_schedule(15,True)
        self.live = LiveSession(self.store)
        self.group = self.live.state()['events'][0]['group_id']

    def submit(self, rows):
        return self.live.change('activity-mappings',dict(edition='sample',revision=self.live.state()['revision'],rows=rows))

    def test_noop_and_reimport_do_not_replace_preferences_or_add_undo(self):
        self.assertEqual(self.submit([])['undo_count'],0)
        row=dict(id=self.group,name='Waterdeep',before={'base':'','base_id':'','guest':False,'expansion':'','expansion_id':''},
                 after={'base':'Lords of Waterdeep','base_id':'110327','guest':True,'expansion':'Scoundrels of Skullport','expansion_id':'134342'})
        state=self.submit([row])
        family=next(iter(state['families'].values()))
        self.assertEqual(family['bgg_id'],'110327')
        self.assertEqual(family['variant_bgg_ids']['Scoundrels of Skullport'],'134342')
        self.assertTrue(all(e['convention_guest'] for e in state['events']))
        self.assertEqual(self.submit([row])['undo_count'],1)
        undone=self.live.change('undo',dict(revision=state['revision']))
        self.assertFalse(undone['families'])

    def test_add_activity_then_attach_real_occurrence_and_detect_conflict(self):
        row=dict(id='',name='Later Listing',before={},after={'base':'Later Game','base_id':'123','tournament':True})
        state=self.submit([row])
        self.assertEqual(len(state['events']),2)
        added=next(g for g in state['groups'] if g['name']=='Later Listing')
        self.assertEqual(self.submit([row])['undo_count'],1)
        self.store.import_csv(export('1','2','3').replace('3,Waterdeep','3,Later Listing'))
        e=next(e for e in self.store.state()['events'] if e['id']=='3')
        self.assertEqual(e['group_id'],added['id'])
        self.assertTrue(e['tournament'])
        bad=dict(id=self.group,name='Waterdeep',before={'guest':True},after={'guest':None})
        with self.assertRaises(ValueError):self.submit([bad])


    def test_shared_game_id_survives_expansion_only_edit_to_another_member(self):
        changes = [
            dict(id=self.group, name='Waterdeep', before={'base':'', 'base_id':''},
                 after={'base':'Waterdeep', 'base_id':'101'}),
            dict(id='', name='Guest Listing', before={}, after={'base':'Waterdeep', 'base_id':'101'}),
        ]
        first = self.submit(changes)
        guest = next(g['id'] for g in first['groups'] if g['name']=='Guest Listing')
        corrected = dict(id=self.group, name='Waterdeep', before={'base_id':'101'}, after={'base_id':'202'})
        expansion = dict(id=guest, name='Guest Listing', before={'expansion':''}, after={'expansion':'Expansion'})
        updated = self.submit([corrected, expansion])
        self.assertEqual(next(iter(updated['families'].values()))['bgg_id'],'202')
        conflict = dict(id=guest, name='Guest Listing', before={'base_id':'101'}, after={'base_id':'303'})
        with self.assertRaisesRegex(ValueError,'changed in the planner'):
            self.submit([conflict])
        self.assertEqual(self.live.state()['revision'],updated['revision'])
