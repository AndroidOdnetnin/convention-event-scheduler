import tempfile,unittest,csv,io
from pathlib import Path
from app import Store
from live import LiveSession
from test_app import export
from test_families import family

class QuickAvoidTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.path=Path(self.tmp.name)/'test.db';self.store=Store(self.path)
  rows=list(csv.DictReader(io.StringIO(export('1','2'))));rows[1]['Event Name']='Waterdeep Deluxe'
  out=io.StringIO();w=csv.DictWriter(out,fieldnames=rows[0]);w.writeheader();w.writerows(rows);self.source=out.getvalue();self.store.import_csv(self.source)
  self.live=LiveSession(self.store);self.groups=[e['group_id'] for e in self.live.state()['events']];self.g=self.groups[0]
 def change(self,action,**kw):return self.live.change(action,dict(revision=self.live.state()['revision'],**kw))
 def avoid(self,value,scope='activities',target=None):return self.change('quick-avoid',scope=scope,target=target or self.g,avoid=value)
 def test_explicit_restore_repeated_avoid_and_undo(self):
  self.change('preference',scope='activities',target=self.g,level='strongly_prefer')
  self.avoid(True);self.avoid(True);s=self.avoid(False)
  self.assertEqual(s['preferences']['activities'][self.g],'strongly_prefer')
  self.assertEqual(self.change('undo')['preferences']['activities'][self.g],'avoid')
 def test_inherited_restore_and_legacy_fallback(self):
  self.avoid(True);self.assertNotIn(self.g,self.avoid(False)['preferences']['activities'])
  with self.store.connect() as db:db.execute("DELETE FROM settings WHERE key='quick_avoid'")
  self.store.set_preference('activities',self.g,'avoid')
  with self.store.connect() as db:db.execute("DELETE FROM settings WHERE key='quick_avoid'")
  self.assertNotIn(self.g,self.avoid(False)['preferences']['activities'])
 def test_slider_avoid_remembers_and_new_choice_replaces_memory(self):
  for level in ['prefer','avoid','avoid']:self.change('preference',scope='activities',target=self.g,level=level)
  self.assertEqual(self.avoid(False)['preferences']['activities'][self.g],'prefer')
  self.avoid(True);self.change('preference',scope='activities',target=self.g,level='prefer_less');self.avoid(True)
  self.assertEqual(self.avoid(False)['preferences']['activities'][self.g],'prefer_less')
 def test_family_avoid_preserves_preferences_and_registered_priority(self):
  self.change('family',id=None,config=family(members={self.groups[0]:'Standard',self.groups[1]:'Deluxe'}))
  fid=next(iter(self.live.state()['families']))
  self.change('preference',scope='activities',target=self.g,level='strongly_prefer')
  self.change('priority',group_id=self.groups[1],priority=True);self.change('register',id='1',registered=True)
  s=self.avoid(True,'families',fid)
  self.assertTrue(all(e['excluded'] for e in s['events']));self.assertIn('1',s['schedule']['ids']);self.assertNotIn('2',s['schedule']['ids'])
  self.assertTrue(any(w['code']=='AVOID_REGISTRATION' for w in s['schedule']['warnings']))
  self.assertTrue(all('The Gang' in e['preference_reason'] for e in s['events']))
  self.change('import',csv=self.source);self.assertIn(fid,Store(self.path).state()['quick_avoid']['families'])
  self.avoid(True);s=self.avoid(False,'families',fid)
  self.assertEqual(s['preferences']['activities'][self.g],'avoid');self.assertFalse(next(e for e in s['events'] if e['id']=='2')['excluded'])
 def test_type_avoid_still_applies_after_activity_restored(self):
  self.avoid(True,'types','Board Games');self.avoid(True);s=self.avoid(False)
  self.assertTrue(all(e['excluded'] for e in s['events']))
  self.assertFalse(any(e['excluded'] for e in self.avoid(False,'types','Board Games')['events']))
 def test_session_avoid_only_excludes_one_occurrence_and_persists(self):
  self.store.assign_group('2',self.g,None)
  self.change('preference',scope='activities',target=self.g,level='strongly_prefer')
  s=self.avoid(True,'sessions','1')
  self.assertTrue(next(e for e in s['events'] if e['id']=='1')['excluded'])
  self.assertFalse(next(e for e in s['events'] if e['id']=='2')['excluded'])
  self.assertEqual(s['schedule']['ids'],['2'])
  self.assertEqual(s['preferences']['activities'][self.g],'strongly_prefer')
  self.change('import',csv=self.source);self.assertIn('1',Store(self.path).state()['quick_avoid']['sessions'])
  self.avoid(False,'sessions','1');self.assertIn('1',self.change('undo')['quick_avoid']['sessions'])
 def test_session_rule_does_not_clear_activity_avoid_and_keeps_registration(self):
  self.change('register',id='1',registered=True);self.avoid(True);self.avoid(True,'sessions','1')
  s=self.avoid(False,'sessions','1')
  self.assertTrue(next(e for e in s['events'] if e['id']=='1')['excluded']);self.assertIn('1',s['schedule']['ids'])
  self.avoid(False);s=self.avoid(True,'sessions','1')
  self.assertIn('1',s['schedule']['ids']);self.assertTrue(any(w['code']=='AVOID_REGISTRATION' for w in s['schedule']['warnings']))
  self.assertIn('this session',next(e for e in s['events'] if e['id']=='1')['preference_reason'])
 def test_old_settings_without_sessions_load(self):
  self.avoid(True)
  with self.store.connect() as db:
   import json
   value=json.loads(db.execute("SELECT value FROM settings WHERE key='quick_avoid'").fetchone()[0]);value.pop('sessions',None)
   db.execute("UPDATE settings SET value=? WHERE key='quick_avoid'",(json.dumps(value),))
  self.assertEqual(self.live.state()['quick_avoid']['sessions'],[])
 def test_invalid_commands_leave_state_unchanged(self):
  before=self.live.state()
  for kw in [dict(scope='families',target='missing',avoid=True),dict(scope='activities',target=self.g,avoid='yes'),dict(scope='bad',target=self.g,avoid=True)]:
   with self.assertRaises(ValueError):self.change('quick-avoid',**kw)
  self.assertEqual(before,self.live.state())

if __name__=='__main__':unittest.main()
