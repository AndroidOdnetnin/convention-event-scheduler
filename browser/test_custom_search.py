import copy,json,tempfile,time,unittest
from pathlib import Path

class PolicyTests(unittest.TestCase):
 def test_custom_budget_validation(self):
  from search_policy import custom_budget
  for value in (1,1800,28800,86400):self.assertEqual(custom_budget(value),value)
  for value in (None,0,-1,True,1.5,'30',86401):
   with self.assertRaises(ValueError):custom_budget(value)
 def test_passes_widen_then_diversify_under_ceiling(self):
  from search_policy import custom_pass
  first=[custom_pass(i) for i in range(5)]
  self.assertEqual([p[0] for p in first],[512,1024,2048,4096,8192])
  later=[custom_pass(i) for i in range(5,105)]
  self.assertTrue(all(w<=8192 for w,s in later));self.assertEqual(len({s for w,s in later}),100)

class ProgressTests(unittest.TestCase):
 def test_fingerprint_ignores_runtime_but_detects_rules(self):
  from search_progress import fingerprint
  a={'revision':2,'events':[],'schedule':{'gap_minutes':15,'avoid_repeats':True,'ids':['a']},'undo_count':1}
  b=copy.deepcopy(a);b.update(revision=9,undo_count=3);b['schedule']['ids']=['b']
  self.assertEqual(fingerprint(a),fingerprint(b))
  b['schedule']['gap_minutes']=0;self.assertNotEqual(fingerprint(a),fingerprint(b))
 def test_atomic_roundtrip_and_corruption(self):
  from search_progress import save,load
  with tempfile.TemporaryDirectory() as d:
   p=Path(d)/'search.json';save(p,{'fingerprint':'a','best':{'ids':['x']}})
   self.assertEqual(load(p)['best']['ids'],['x']);self.assertFalse(p.with_suffix('.tmp').exists())
   p.write_text('{');self.assertIsNone(load(p))

class DiversityTests(unittest.TestCase):
 def test_diversity_preserves_elite_and_changes_explored_tail(self):
  import random
  from search_policy import retain
  buckets=[[str(i) for i in range(20)]]
  self.assertEqual(retain(buckets,4,None),['0','1','2','3'])
  a=retain(buckets,4,random.Random(1));b=retain(buckets,4,random.Random(2))
  self.assertEqual(a[:2],['0','1']);self.assertEqual(len(set(a)),4);self.assertNotEqual(a,b)
  self.assertEqual(a,retain(buckets,4,random.Random(1)))
 def test_seeded_search_retains_registered_session(self):
  from scheduler import generate
  from test_time_rules import event
  rows=[event('lock','l',(14,'09:00'),(14,'11:00')),event('other','o',(14,'09:00'),(14,'10:00'))]
  rows[0]['registered']=True
  p=generate(rows,set(),max_states=4,exploration_seed=12)
  self.assertEqual(p['ids'],['lock']);self.assertEqual(p['search_diagnostics']['seed'],12)

class CustomLifecycleTests(unittest.TestCase):
 def setUp(self):
  from app import Store
  from live import LiveSession
  from test_app import export
  self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
  self.store=Store(Path(self.temp.name)/'prototype.db');self.store.import_csv(export('1'));self.store.generate_schedule(15,True)
  self.live=LiveSession(self.store);self.state=self.live.state()
 def wait(self,engine):
  for _ in range(400):
   status=engine.status()
   if status['status']!='running':return status
   time.sleep(.005)
  self.fail('Worker did not stop')
 def test_custom_runs_many_distinct_passes_and_recovers_best(self):
  from improvement import Improvement
  calls=[]
  def calculate(state,**kw):
   calls.append((kw['max_states'],kw.get('exploration_seed')))
   p=copy.deepcopy(state['schedule']);p['quality_key'][6]-=1;p['search_diagnostics']['discarded']=1
   if len(calls)==9:raise TimeoutError()
   return p
  engine=Improvement(self.live,calculate);engine.level=3;engine.revision=self.state['revision'];engine.best=copy.deepcopy(self.state['schedule'])
  job=engine.start({'revision':self.state['revision'],'custom_seconds':28800});done=self.wait(engine)
  self.assertEqual(done['mode'],'custom');self.assertEqual(done['completed_passes'],8);self.assertTrue(done['comparison']['better'])
  self.assertEqual(len(set(calls)),9);self.assertEqual(self.store.state()['schedule'],self.state['schedule'])
  from live import LiveSession
  recovered=LiveSession(self.store);status=recovered.improvement.status()
  self.assertEqual(status['status'],'recovered');self.assertTrue(status['comparison']['better']);self.assertEqual(status['custom_cursor'],8)
  applied=recovered.improvement.apply({'revision':self.state['revision'],'job_id':status['job_id']})
  self.assertEqual(applied['undo_count'],1)
  undone=recovered.change('undo',{'revision':applied['revision']});self.assertEqual(undone['schedule']['quality_key'],self.state['schedule']['quality_key'])
  self.assertEqual(LiveSession(self.store).improvement.status()['status'],'idle')
 def test_stop_retains_completed_candidate_and_does_not_apply(self):
  from improvement import Improvement
  import threading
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
  engine=Improvement(self.live,calculate);job=engine.start({'revision':self.state['revision'],'custom_seconds':1800})
  self.assertTrue(entered.wait(1));status=engine.cancel({'job_id':job['job_id']});self.assertTrue(ended.wait(1))
  self.assertEqual(status['status'],'cancelled');self.assertTrue(status['comparison']['better']);self.assertEqual(self.store.state()['schedule'],self.state['schedule'])
 def test_no_pruning_finishes_early_without_claiming_optimality(self):
  from improvement import Improvement
  engine=Improvement(self.live,lambda state,**kw:copy.deepcopy(state['schedule']))
  engine.start({'revision':self.state['revision'],'custom_seconds':28800});done=self.wait(engine)
  self.assertEqual(done['completed_passes'],1);self.assertEqual(done['status'],'finished');self.assertIn('not proven',done['message'])
 def test_bad_budget_does_not_start_job(self):
  engine=self.live.improvement
  for value in (0,True,'30',86401):
   with self.assertRaises(ValueError):engine.start({'revision':self.state['revision'],'custom_seconds':value})
  self.assertEqual(engine.status()['status'],'idle')
 def test_changed_inputs_do_not_restore_candidate(self):
  from improvement import Improvement
  engine=Improvement(self.live);engine.status();engine.persist()
  self.store.prioritize(self.state['groups'][0]['id'],True)
  from live import LiveSession
  status=LiveSession(self.store).improvement.status()
  self.assertEqual(status['status'],'idle');self.assertFalse(status.get('comparison',{}).get('better',False))
 def test_save_error_is_visible_without_changing_active_plan(self):
  from unittest.mock import patch
  engine=self.live.improvement;engine.status()
  with patch('improvement.save_progress',side_effect=OSError('disk full')):engine.persist()
  self.assertIn('could not',engine.status()['save_message'].lower());self.assertEqual(self.store.state()['schedule'],self.state['schedule'])

 def test_real_short_budget_expires_and_preserves_active_plan(self):
  from improvement import Improvement
  def calculate(state,**kw):
   time.sleep(.02);kw['check']();p=copy.deepcopy(state['schedule']);p['search_diagnostics']['discarded']=1;return p
  engine=Improvement(self.live,calculate);start=time.monotonic()
  engine.start({'revision':self.state['revision'],'custom_seconds':1});done=self.wait(engine)
  self.assertEqual(done['status'],'budget_reached');self.assertLess(time.monotonic()-start,2)
  self.assertGreater(done['completed_passes'],5);self.assertEqual(done['remaining'],0)
  self.assertEqual(self.store.state()['schedule'],self.state['schedule'])
 def test_corrupt_checkpoint_is_ignored_visibly(self):
  engine=self.live.improvement;engine.progress_path.write_text('{broken')
  status=engine.status();self.assertEqual(status['status'],'idle');self.assertIn('ignored',status['save_message'])
 def test_old_worker_cannot_publish_after_new_inputs(self):
  import threading
  from improvement import Improvement
  entered=threading.Event();release=threading.Event();finished=threading.Event()
  def calculate(state,**kw):
   entered.set();release.wait(2);p=copy.deepcopy(state['schedule']);p['quality_key'][6]-=100
   finished.set();return p
  engine=Improvement(self.live,calculate);self.live.improvement=engine
  engine.start({'revision':self.state['revision'],'custom_seconds':30});self.assertTrue(entered.wait(1))
  after=self.live.change('settings',{'revision':self.state['revision'],'gap_minutes':10,'avoid_repeats':True})
  release.set();self.assertTrue(finished.wait(1))
  status=engine.status();self.assertEqual(status['status'],'idle');self.assertFalse(status['comparison']['better'])
  self.assertFalse(engine.progress_path.exists());self.assertEqual(self.store.state()['schedule'],after['schedule'])

 def test_valid_json_with_malformed_metadata_is_ignored(self):
  from search_progress import save,fingerprint
  engine=self.live.improvement
  for patch in ({'job':['broken']},{'job':{'budget':float('inf')}},{'best':[]}):
   record=dict(fingerprint=fingerprint(self.state),revision=self.state['revision'],best=self.state['schedule'],job={})
   record.update(patch)
   # Deliberately write malformed data, bypassing the safe writer's NaN guard.
   record['version']=1;engine.progress_path.write_text(json.dumps(record))
   from improvement import Improvement
   fresh=Improvement(self.live);status=fresh.status()
   self.assertEqual(status['status'],'idle');self.assertIn('ignored',status['save_message'])

if __name__=='__main__':unittest.main()
