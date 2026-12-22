import unittest,tempfile
from pathlib import Path
from app import Store
from live import LiveSession
from test_app import export
from test_time_rules import event
from scheduler import generate

class WaitlistStorageTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
  self.store=Store(Path(self.tmp.name)/'prototype.db');self.store.import_csv(export('1','2'));self.live=LiveSession(self.store)
 def change(self,action,**kw):return self.live.change(action,dict(revision=self.live.state()['revision'],**kw))
 def test_import_clears_capacity_but_preserves_membership_and_undo(self):
  self.change('availability',id='1',mode='full')
  self.change('waitlist',id='1',mode='strict')
  self.change('import',csv=export('1','2'))
  e=self.live.state()['events'][0];self.assertEqual(e['availability_mode'],'imported');self.assertTrue(e['waitlisted'])
  restored=self.change('undo');self.assertEqual(restored['events'][0]['availability_mode'],'full')
 def test_failed_import_keeps_capacity_and_missing_waitlist_survives(self):
  self.change('availability',id='1',mode='full');self.change('waitlist',id='1',mode='strict')
  with self.assertRaises(ValueError):self.change('import',csv='invalid')
  self.assertEqual(self.live.state()['events'][0]['availability_mode'],'full')
  s=self.change('import',csv=export('2'));self.assertEqual(s['waitlists'],{'1':'strict'})
  self.assertTrue(any(e['id']=='1' and not e['present'] for e in s['events']))

class WaitlistScheduleTests(unittest.TestCase):
 def rows(self):
  return [event('a','a',(14,'09:00'),(14,'10:00')),event('b','b',(14,'09:00'),(14,'10:00'))]
 def test_strict_hold_excludes_priority_but_not_registration(self):
  a,b=self.rows();hold=dict(a,waitlist_mode='strict')
  p=generate([b],{'b'},0,waitlist_holds=[hold]);self.assertEqual(p['ids'],[])
  b['registered']=True;p=generate([b],{'b'},0,waitlist_holds=[hold]);self.assertEqual(p['ids'],['b']);self.assertTrue(p['waitlist_conflicts'])
 def test_alternative_only_allows_explicit_priority(self):
  a,b=self.rows();hold=dict(a,waitlist_mode='priority')
  self.assertEqual(generate([b],set(),0,waitlist_holds=[hold])['ids'],[])
  p=generate([b],{'b'},0,waitlist_holds=[hold]);self.assertEqual(p['ids'],['b']);self.assertEqual(p['activity_count'],1)
 def test_preference_wins_regardless_of_wait_count(self):
  a,b=self.rows();a.update(wait_count=2,preference_score=100);b.update(wait_count=0,preference_score=0)
  self.assertEqual(generate([a,b],set(),0)['ids'],['a'])
 def test_most_activities_beats_wait_count(self):
  a,b=self.rows();a['end']='2026-01-14T11:00:00-06:00';a['wait_count']=0
  b['wait_count']=2;c=event('c','c',(14,'10:00'),(14,'11:00'));c['wait_count']=2
  self.assertEqual(generate([a,b,c],set(),0)['ids'],['b','c'])

class WaitlistIntegrationTests(WaitlistStorageTests):
 def test_waitlist_not_attendance_or_fulfilled_priority(self):
  self.change('waitlist',id='1',mode='strict')
  g=self.live.state()['events'][0]['group_id']
  s=self.change('priority',group_id=g,priority=True)
  self.assertEqual(s['schedule']['ids'],[]);self.assertEqual(s['schedule']['activity_count'],0)
  self.assertEqual([e['id'] for e in s['schedule']['waitlist_holds']],['1'])
  self.assertIn('waitlist',s['schedule']['reasons'][g].lower())
 def test_capacity_does_not_release_waitlist_reservation(self):
  self.change('waitlist',id='1',mode='strict');s=self.change('availability',id='1',mode='full')
  self.assertEqual(len(s['schedule']['waitlist_holds']),1);self.assertEqual(s['schedule']['ids'],[])
 def test_registration_supersedes_hold_without_erasing_record(self):
  self.change('waitlist',id='1',mode='strict');s=self.change('register',id='1',registered=True)
  self.assertEqual(s['schedule']['waitlist_holds'],[]);self.assertIn('1',s['schedule']['ids']);self.assertIn('1',s['waitlists'])
 def test_new_plan_clears_personal_capacity_and_waitlists(self):
  from plan_defaults import clear_personal_choices
  self.change('waitlist',id='1',mode='strict');self.change('availability',id='1',mode='full')
  clear_personal_choices(self.store);s=self.store.state()
  self.assertEqual(s['waitlists'],{});self.assertEqual(s['events'][0]['availability_mode'],'imported')
 def test_invalid_waitlist_mode_does_not_mutate(self):
  before=self.live.state()
  with self.assertRaises(ValueError):self.change('waitlist',id='1',mode='invalid')
  self.assertEqual(self.live.state(),before)

class WaitlistEdgeTests(unittest.TestCase):
 def test_unknown_count_does_not_penalize_a_session(self):
  a,b=WaitlistScheduleTests().rows();a['wait_count']=None;b['wait_count']=2
  self.assertEqual(generate([a,b],set(),0)['ids'],['a'])
 def test_priority_can_outweigh_wait_count(self):
  a,b=WaitlistScheduleTests().rows();a['wait_count']=10;b['wait_count']=0
  self.assertEqual(generate([a,b],{'a'},0)['ids'],['a'])
 def test_gap_protected_and_waitlist_conflicts_visible(self):
  a,b=WaitlistScheduleTests().rows();b.update(start='2026-01-14T10:00:00-06:00',end='2026-01-14T11:00:00-06:00')
  self.assertEqual(generate([b],set(),15,waitlist_holds=[a])['ids'],[])
 def test_waitlist_blocks_meal(self):
  from day_rules import defaults
  h=event('h','h',(14,'12:00'),(14,'13:00'));rules=defaults();rules['daily']['lunch'].update(enabled=True,start='12:00',end='13:00',minutes=60)
  p=generate([],set(),0,time_rules=rules,waitlist_holds=[h]);self.assertEqual(p['meals'],[])

 def test_overlapping_waitlists_report_conflict(self):
  a,b=WaitlistScheduleTests().rows()
  p=generate([],set(),0,waitlist_holds=[a,b])
  self.assertTrue(p['waitlist_conflicts'])
 def test_flexible_fillers_do_not_use_reserved_time(self):
  from visit_planner import plan
  from test_visits import config
  from day_rules import defaults
  a=event('a','a',(14,'09:00'),(14,'10:00'),True)
  b=event('b','b',(14,'12:00'),(14,'13:00'),True)
  hall=event('hall','hall',(14,'10:00'),(14,'12:00'))
  hold=event('hold','hold',(14,'10:00'),(14,'12:00'))
  p=plan([a,b,hall],set(),0,True,defaults(),{'hall':config(timing='fill')},{},waitlist_holds=[hold])
  self.assertEqual(p['visits'],[])

class PersistentWaitlistFilterTests(WaitlistStorageTests):
 def setUp(self):
  super().setUp()
  import json
  with self.store.connect() as db:
   for id in ('1','2'):
    e=json.loads(db.execute('SELECT data FROM events WHERE id=?',(id,)).fetchone()[0]);e.update(wait_count=2,max_tickets=4,sold_count=2)
    db.execute('UPDATE events SET data=? WHERE id=?',(json.dumps(e),id))
 def test_filter_excludes_priority_and_undo_restores(self):
  group=self.live.state()['events'][0]['group_id'];self.change('priority',group_id=group,priority=True)
  s=self.change('waitlist-filter',enabled=True)
  self.assertTrue(s['exclude_waitlists']);self.assertEqual(s['schedule']['ids'],[])
  self.assertIn('Exclude Sessions With Waitlists',s['schedule']['reasons'][group])
  s=self.change('undo');self.assertFalse(s['exclude_waitlists']);self.assertTrue(s['schedule']['ids'])
 def test_registration_and_waitlist_hold_survive(self):
  self.change('waitlist',id='1',mode='strict');self.change('register',id='2',registered=True)
  s=self.change('waitlist-filter',enabled=True)
  self.assertIn('2',s['schedule']['ids']);self.assertEqual(s['schedule']['waitlist_holds'][0]['id'],'1')
 def test_persists_across_import_and_new_plan_resets(self):
  from plan_defaults import clear_personal_choices
  self.change('waitlist-filter',enabled=True);s=self.change('import',csv=export('1','2'))
  self.assertTrue(s['exclude_waitlists']);self.assertFalse(any(e['waitlist_excluded'] for e in s['events']))
  self.assertTrue(Store(self.store.path).state()['exclude_waitlists'])
  clear_personal_choices(self.store);self.assertFalse(self.store.state()['exclude_waitlists'])
 def test_flexible_and_deadline_participation_not_excluded(self):
  from test_visits import config
  g=self.live.state()['events'][0]['group_id'];self.change('visit',group_id=g,config=config())
  s=self.change('waitlist-filter',enabled=True);self.assertFalse(any(e['waitlist_excluded'] for e in s['events']))
 def test_requires_boolean(self):
  with self.assertRaises(ValueError):self.change('waitlist-filter',enabled='yes')

 def test_zero_count_stays_eligible(self):
  import json
  with self.store.connect() as db:
   e=json.loads(db.execute("SELECT data FROM events WHERE id='1'").fetchone()[0]);e['wait_count']=0
   db.execute("UPDATE events SET data=? WHERE id='1'",(json.dumps(e),))
  s=self.change('waitlist-filter',enabled=True);self.assertEqual(s['schedule']['ids'],['1'])
 def test_duplicate_retains_rule(self):
  from plans import PlanLibrary
  self.change('waitlist-filter',enabled=True);library=PlanLibrary(self.store)
  s=library.command('plan-create',{'plan_id':'original','revision':library.state()['revision'],'name':'Copy','mode':'duplicate'})
  self.assertTrue(s['exclude_waitlists'])
