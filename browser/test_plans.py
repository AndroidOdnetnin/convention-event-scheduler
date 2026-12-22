import copy,json,tempfile,unittest
from pathlib import Path
from app import Store
from test_app import export

class PlanTests(unittest.TestCase):
 def setUp(self):
  self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
  self.store=Store(Path(self.temp.name)/'prototype.db');self.store.import_csv(export('1'));self.store.generate_schedule(15,True)
 def library(self):
  from plans import PlanLibrary
  return PlanLibrary(self.store)
 def test_original_is_not_migrated_or_modified(self):
  before=self.store.state();library=self.library();state=library.state()
  self.assertEqual(state['plan_id'],'original');self.assertEqual(self.store.state(),before)
  self.assertEqual(library.session('original').store.path,self.store.path)
 def test_duplicate_keeps_saved_plan_and_is_independent(self):
  library=self.library();before=library.state()
  other=library.command('plan-create',dict(plan_id='original',revision=before['revision'],name='Friend',mode='duplicate'))
  self.assertNotEqual(other['plan_id'],'original');self.assertEqual(other['schedule'],before['schedule']);self.assertEqual(other['undo_count'],0)
  changed=library.command('settings',dict(plan_id=other['plan_id'],revision=other['revision'],gap_minutes=5,avoid_repeats=False))
  self.assertEqual(changed['schedule']['gap_minutes'],5);self.assertEqual(library.state('original')['schedule'],before['schedule'])
  self.assertEqual(library.state('original')['undo_count'],0);self.assertEqual(changed['undo_count'],1)
 def test_new_plan_clears_personal_but_keeps_setup(self):
  from test_visits import config
  state=self.store.state();gid=state['groups'][0]['id']
  families={'f':dict(name='Example',members={gid:'Deluxe'},bgg_id='123',variant_bgg_ids={'Deluxe':'456'},priority=True,required_variants=['Deluxe'],preferred_variant='Deluxe',repeat_rule='variant',guest_policy='prioritize',tournament=True)}
  with self.store.connect() as db:
   db.execute('UPDATE events SET registered=1');db.execute('UPDATE activity_groups SET priority=1')
   settings={'families':families,'preferences':{'types':{'Board Game':'avoid'},'activities':{gid:'prefer'},'ages':{'Kids Only':'avoid'},'type_labels':{'Board Game':'Games'}},'visit_locks':{'1':{'start':'x','end':'y'}},'visit_configs':{gid:config(timing='early_priority',minimum=15,maximum=None,duration=None,required_days=['2027-01-14'])},'session_rules':{'title':{'example':{'guest':True,'policy':'prioritize'}},'session':{}},'tournaments':{'avoid':True,'activities':{gid:True}},'availability_overrides':{'1':'no_registration'},'different_games':[['a','b']],'dismissed_matches':['reviewed'],'quick_avoid':{'families':['f'],'sessions':['1'],'previous':{}}}
   for key,value in settings.items():db.execute('INSERT OR REPLACE INTO settings VALUES(?,?)',(key,json.dumps(value)))
  library=self.library();before=library.state()
  result=library.command('plan-create',dict(plan_id='original',revision=before['revision'],name='Friend',mode='new'))
  self.assertEqual(self.store.state()['families'],families);self.assertTrue(self.store.state()['events'][0]['registered'])
  self.assertFalse(any(e['registered'] for e in result['events']));self.assertFalse(any(g['priority'] for g in result['groups']))
  for scope in ('types','activities','ages'):self.assertEqual(result['preferences'][scope],{})
  self.assertEqual(result['preferences']['type_labels'],{'Board Game':'Games'})
  f=result['families']['f'];self.assertEqual(f['members'],families['f']['members']);self.assertEqual(f['bgg_id'],'123');self.assertEqual(f['variant_bgg_ids'],{'Deluxe':'456'})
  self.assertFalse(f['priority']);self.assertIsNone(f['preferred_variant']);self.assertEqual(f['required_variants'],[]);self.assertEqual(f['guest_policy'],'none');self.assertEqual(f['repeat_rule'],'default');self.assertTrue(f['tournament'])
  self.assertEqual(result['visit_locks'],{});self.assertEqual(result['visit_configs'][gid]['mode'],'flexible');self.assertEqual(result['visit_configs'][gid]['required_days'],[]);self.assertEqual(result['visit_configs'][gid]['timing'],'best')
  self.assertTrue(result['session_rules']['title']['example']['guest']);self.assertEqual(result['session_rules']['title']['example']['policy'],'none')
  self.assertFalse(result['tournaments']['avoid']);self.assertEqual(result['tournaments']['activities'],{gid:True})
  self.assertEqual(result['different_games'],[['a','b']]);self.assertEqual(result['dismissed_matches'],['reviewed'])
  from day_rules import defaults
  self.assertEqual(result['time_rules'],defaults());self.assertEqual(result['schedule']['gap_minutes'],15);self.assertTrue(result['schedule']['avoid_repeats'])
 def test_names_identity_and_stale_source(self):
  library=self.library();state=library.state()
  for name in ('',' '*3,'x'*101,state['plan_name'].upper()):
   with self.assertRaises(ValueError):library.command('plan-create',dict(plan_id='original',revision=state['revision'],name=name,mode='new'))
  for pid in (None,'../other','missing'):
   with self.assertRaises(ValueError):library.command('settings',dict(plan_id=pid,revision=state['revision'],gap_minutes=0,avoid_repeats=True))
  with self.assertRaises(ValueError):library.command('plan-create',dict(plan_id='original',revision=-1,name='Friend',mode='new'))
  self.assertEqual(len(library.state()['plans']),1)
 def test_selection_and_rename_survive_restart(self):
  library=self.library();state=library.state();other=library.command('plan-create',dict(plan_id='original',revision=state['revision'],name='Friend',mode='duplicate'))
  library.command('plan-rename',dict(plan_id=other['plan_id'],name='Sam'))
  fresh=self.library();self.assertEqual(fresh.state()['plan_id'],other['plan_id']);self.assertEqual(fresh.state()['plan_name'],'Sam')
  original=fresh.command('plan-switch',dict(plan_id=other['plan_id'],target='original'));self.assertEqual(original['plan_id'],'original')
 def test_failed_clone_does_not_publish_or_touch_original(self):
  from unittest.mock import patch
  library=self.library();before=self.store.state()
  with patch.object(Store,'generate_schedule',side_effect=ValueError('solver failure')):
   with self.assertRaises(ValueError):library.command('plan-create',dict(plan_id='original',revision=before['revision'],name='Friend',mode='new'))
  self.assertEqual(len(library.state()['plans']),1);self.assertEqual(self.store.state(),before)

 def test_old_tab_edits_its_named_plan_not_last_selected_plan(self):
  library=self.library();a=library.state();b=library.command('plan-create',dict(plan_id='original',revision=a['revision'],name='Friend',mode='duplicate'))
  changed=library.command('settings',dict(plan_id='original',revision=a['revision'],gap_minutes=20,avoid_repeats=True))
  self.assertEqual(changed['plan_id'],'original');self.assertEqual(library.state()['plan_id'],b['plan_id'])
  self.assertEqual(library.state(b['plan_id'])['schedule'],b['schedule'])
  restored=library.command('undo',dict(plan_id='original',revision=changed['revision']))
  self.assertEqual(restored['schedule']['gap_minutes'],a['schedule']['gap_minutes']);self.assertEqual(library.state(b['plan_id'])['undo_count'],0)
 def test_import_and_search_files_are_independent(self):
  library=self.library();a=library.state();b=library.command('plan-create',dict(plan_id='original',revision=a['revision'],name='Friend',mode='duplicate'))
  library.command('import',dict(plan_id=b['plan_id'],revision=b['revision'],csv=export('2')))
  self.assertEqual([e['id'] for e in library.state('original')['events']],['1'])
  left=library.session('original').improvement;right=library.session(b['plan_id']).improvement
  left.status();right.status();left.persist();right.persist()
  self.assertNotEqual(left.progress_path,right.progress_path);self.assertTrue(left.progress_path.is_file());self.assertTrue(right.progress_path.is_file())
 def test_switch_stops_search_without_resetting_its_candidate(self):
  import threading,time
  from improvement import Improvement
  library=self.library();a=library.state();b=library.command('plan-create',dict(plan_id='original',revision=a['revision'],name='Friend',mode='duplicate'))
  entered=threading.Event();ended=threading.Event();count=0
  def calculate(state,**kw):
   nonlocal count
   count+=1
   if count==1:
    p=copy.deepcopy(state['schedule']);p['quality_key'][6]-=1;p['search_diagnostics']['discarded']=1;return p
   entered.set()
   try:
    while True:kw['check']();time.sleep(.002)
   finally:ended.set()
  session=library.session(b['plan_id']);session.improvement=Improvement(session,calculate)
  library.command('improve-start',dict(plan_id=b['plan_id'],revision=b['revision'],custom_seconds=30));self.assertTrue(entered.wait(1))
  library.command('plan-switch',dict(plan_id=b['plan_id'],target='original'));self.assertTrue(ended.wait(1))
  status=library.search_status(b['plan_id']);self.assertEqual(status['status'],'cancelled');self.assertTrue(status['comparison']['better'])
  self.assertEqual(library.state('original')['schedule'],a['schedule'])
 def test_registry_save_failure_keeps_original_selection(self):
  from unittest.mock import patch
  library=self.library();a=library.state()
  with patch('plans.os.replace',side_effect=OSError('disk full')):
   with self.assertRaises(OSError):library.command('plan-create',dict(plan_id='original',revision=a['revision'],name='Friend',mode='duplicate'))
  self.assertEqual(library.state()['plan_id'],'original');self.assertEqual(len(library.state()['plans']),1)
 def test_corrupt_registry_and_missing_database_fail_closed(self):
  library=self.library();a=library.state();b=library.command('plan-create',dict(plan_id='original',revision=a['revision'],name='Friend',mode='duplicate'))
  library.session(b['plan_id']).store.path.unlink()
  with self.assertRaises(ValueError):self.library().state()
  library.registry_path.write_text('{invalid')
  with self.assertRaises(ValueError):self.library()
  self.assertEqual(self.store.state()['schedule'],a['schedule'])

if __name__=='__main__':unittest.main()
