import copy,tempfile,unittest
from pathlib import Path
from scheduler import generate
from session_limits import defaults,validate,effective

def event(id,start=9,hours=1,day=14,**extra):
 return dict(id=id,group_id=extra.pop('group_id',id),title=id,start=f'2027-01-{day:02d}T{start:02d}:00:00-06:00',end=f'2027-01-{day:02d}T{start+hours:02d}:00:00-06:00',registered=False,present=True,**extra)

def rules(count=None,length=None,mode='soft'):
 r=defaults()
 if count is not None:r['daily']['count']={'mode':mode,'value':count}
 if length is not None:r['daily']['length']={'mode':mode,'value':length}
 return r

class SessionLimitTests(unittest.TestCase):
 def test_validation_and_independent_overrides(self):
  r=rules(3,120);r['overrides']['2027-01-17']={'length':{'mode':'hard','value':60}}
  r=validate(r);self.assertEqual(effective(r,'2027-01-17')['count']['value'],3)
  self.assertEqual(effective(r,'2027-01-17')['length']['value'],60)
  for bad in [True,-1,1.2,None]:
   with self.assertRaises(ValueError):validate(rules(count=bad)) if bad is not None else validate({'daily':{},'overrides':{}})
 def test_soft_count_beats_ordinary_count_but_priorities_can_exceed(self):
  es=[event('a'),event('b',11),event('c',13)]
  self.assertEqual(len(generate(es,set(),session_limits=rules(2))['ids']),2)
  p=generate(es,{'a','b','c'},session_limits=rules(2));self.assertEqual(len(p['ids']),3)
  self.assertTrue(any(w['code']=='SOFT_SESSION_COUNT' for w in p['warnings']))
 def test_hard_count_blocks_priorities_and_zero_is_allowed(self):
  es=[event('a'),event('b',11)]
  p=generate(es,{'a','b'},session_limits=rules(1,mode='hard'))
  self.assertEqual(len(p['ids']),1);self.assertIn('session',next(iter(p['reasons'].values())).lower())
  self.assertEqual(generate(es,set(),session_limits=rules(0,mode='hard'))['ids'],[])
 def test_duration_soft_and_hard_and_exact_boundary(self):
  es=[event('long',hours=3),event('short',13,hours=2)]
  self.assertEqual(generate(es,set(),session_limits=rules(length=120))['ids'],['short'])
  self.assertEqual(generate(es,{'long'},session_limits=rules(length=120))['ids'],['long','short'])
  p=generate(es,{'long'},session_limits=rules(length=120,mode='hard'))
  self.assertEqual(p['ids'],['short']);self.assertIn('length',p['reasons']['long'].lower())
 def test_priority_chooses_compliant_occurrence_on_another_day(self):
  es=[event('long',hours=3,group_id='game'),event('short',day=15,group_id='game')]
  self.assertEqual(generate(es,{'game'},session_limits=rules(length=120))['ids'],['short'])
 def test_per_day_limits_and_no_limit_override(self):
  r=rules(0,60,mode='hard');r['overrides']['2027-01-17']={'count':{'mode':'none','value':3},'length':{'mode':'hard','value':120}}
  es=[event('thu'),event('sun',hours=2,day=17),event('too-long',13,3,17)]
  self.assertEqual(generate(es,set(),session_limits=r)['ids'],['sun'])
 def test_registered_sessions_stay_and_use_capacity(self):
  a=event('lock',hours=3);a['registered']=True
  p=generate([a,event('extra',13)],{'extra'},session_limits=rules(1,60,'hard'))
  self.assertEqual(p['ids'],['lock']);self.assertTrue(p['incomplete'])
  self.assertTrue(any(w['code']=='SESSION_LIMIT_REGISTRATION' for w in p['warnings']))
 def test_exempt_visits_and_tasks_including_registered_visits(self):
  v=event('visit',hours=3,visit=True);v['registered']=True
  es=[v,event('task',13,hours=3,deadline_task=True),event('session',17)]
  p=generate(es,set(),session_limits=rules(0,30,'hard'))
  self.assertEqual(p['ids'],['visit','task'])
 def test_bounded_search_keeps_capacity_for_later_priority(self):
  es=[event('a'+str(i),9+i) for i in range(7)]+[event('priority',18)]
  p=generate(es,{'priority'},0,False,max_states=2,session_limits=rules(1,mode='hard'))
  self.assertEqual(p['ids'],['priority'])
 def test_later_priority_does_not_keep_extra_ordinary_sessions(self):
  es=[event('a'),event('b',11),event('priority',13)]
  p=generate(es,{'priority'},session_limits=rules(1))
  self.assertEqual(p['ids'],['priority'])

class SessionLimitIntegrationTests(unittest.TestCase):
 def test_live_undo_and_new_duplicate_plans(self):
  from app import Store
  from plans import PlanLibrary
  from test_app import export
  with tempfile.TemporaryDirectory() as folder:
   store=Store(Path(folder)/'prototype.db');store.import_csv(export('1'));store.generate_schedule(15,True)
   library=PlanLibrary(store);before=library.state()
   changed=library.command('session-limits',dict(plan_id='original',revision=before['revision'],session_limits=rules(0,mode='hard')))
   self.assertEqual(changed['schedule']['ids'],[]);self.assertEqual(changed['undo_count'],1)
   duplicate=library.command('plan-create',dict(plan_id='original',revision=changed['revision'],name='Copy',mode='duplicate'))
   self.assertEqual(duplicate['session_limits'],changed['session_limits'])
   fresh=library.command('plan-create',dict(plan_id='original',revision=changed['revision'],name='Fresh',mode='new'))
   self.assertEqual(fresh['session_limits'],defaults())
   undone=library.command('undo',dict(plan_id='original',revision=changed['revision']))
   self.assertEqual(undone['session_limits'],defaults());self.assertEqual(undone['schedule']['ids'],before['schedule']['ids'])
 def test_comparison_names_new_criteria_and_legacy_keys(self):
  from improvement import compare
  a={'quality_key':[0,0,0,1,0,-4,0,0,0,0,0,0,0,0],'ids':[]}
  b=dict(a,quality_key=[0,0,0,0,0,-3,0,0,0,0,0,0,0,0])
  self.assertEqual(compare(a,b,[])['reason'],'Fewer Sessions Above Soft Daily Limits')
  old={'quality_key':[0,0,0,-2,0,0,0,0,0,0,0,0],'ids':[]}
  new=dict(old,quality_key=[0,0,0,0,0,-3,0,0,0,0,0,0,0,0])
  self.assertEqual(compare(old,new,[])['reason'],'More Activities')
 def test_overnight_session_counts_on_start_convention_day(self):
  e=event('night',23);e['end']='2027-01-15T01:00:00-06:00'
  r=rules(0,mode='hard');r['overrides']['2027-01-14']={'count':{'mode':'hard','value':1}}
  self.assertEqual(generate([e],set(),session_limits=r)['ids'],['night'])
 def test_guest_and_family_priorities_override_only_soft_length(self):
  e=event('guest',hours=3,session_keys=['guest:1'],family_keys=['family:1'])
  for key in ('guest:1','family:1'):
   self.assertEqual(generate([e],{key},session_limits=rules(length=60))['ids'],['guest'])
   self.assertEqual(generate([e],{key},session_limits=rules(length=60,mode='hard'))['ids'],[])
 def test_missing_quality_is_not_an_improvement(self):
  from improvement import compare
  self.assertFalse(compare({'quality_key':[0]*14},{},[])['better'])
 def test_default_limits_preserve_legacy_search_fingerprint(self):
  from search_progress import fingerprint
  state={'revision':1,'schedule':{},'events':[]}
  self.assertEqual(fingerprint(state),fingerprint(dict(state,session_limits=defaults())))
  self.assertNotEqual(fingerprint(state),fingerprint(dict(state,session_limits=rules(3))))
 def test_full_pipeline_exempts_visits_tasks_and_reminders(self):
  from deadline_planner import plan
  from test_visits import config
  es=[event('visit',hours=3),event('task',13,hours=3),event('reminder',17)]
  cfg={'visit':config(gap_minutes=0),'task':dict(mode='deadline',behavior='task',reminder_time=None,deadline_time=None,earliest_time=None,task_minutes=30),'reminder':dict(mode='deadline',behavior='reminder',reminder_time=None,deadline_time=None,earliest_time=None,task_minutes=30)}
  from day_rules import defaults as time_defaults
  times=time_defaults();times['daily']['lunch']['enabled']=True
  result=plan(es,{'visit','task'},0,True,times,cfg,{},session_limits=rules(0,1,'hard'))
  self.assertEqual(len(result['meals']),1)
  self.assertTrue(result['visits']);self.assertTrue(result['tasks']);self.assertTrue(result['reminders'])
  self.assertTrue(all(c==0 for c in result['session_counts'].values()))

if __name__=='__main__':unittest.main()
