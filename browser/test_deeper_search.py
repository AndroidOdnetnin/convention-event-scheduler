import unittest
from test_time_rules import event
from test_visits import config
from visit_planner import plan,validate_visit
from day_rules import defaults

class OptionalVisitTests(unittest.TestCase):
 def run_plan(self,rows,c):return plan(rows,{'hall'},15,True,defaults(),{'hall':c},{})
 def test_no_target_uses_maximum_without_sacrificing_activity(self):
  rows=[event('h','hall',(14,'09:00'),(14,'12:00')),event('g','game',(14,'10:00'),(14,'11:00'))]
  p=self.run_plan(rows,config(minimum=15,maximum=60,duration=None))
  self.assertIn('g',p['ids']);self.assertEqual(p['visits'][0]['duration'],45)
 def test_minimum_only_fills_source_window(self):
  p=self.run_plan([event('h','hall',(14,'09:00'),(14,'12:00'))],config(minimum=15,maximum=None,duration=None))
  self.assertEqual(p['visits'][0]['duration'],180)
 def test_no_max_with_target_still_prefers_target(self):
  p=self.run_plan([event('h','hall',(14,'09:00'),(14,'12:00'))],config(minimum=15,maximum=None,duration=30))
  self.assertEqual(p['visits'][0]['duration'],30)
 def test_invalid_optional_limits(self):
  for c in [config(maximum=0),config(duration=0),config(minimum=61,maximum=60)]:
   with self.assertRaises(ValueError):validate_visit(c)

class ImprovementTests(unittest.TestCase):
 def test_comparison_reports_first_better_rule(self):
  from improvement import compare
  a={'quality_key':[0,0,0,-2,0,0,0,0,0,0,0,0],'ids':[],'meals':[]}
  b=dict(a,quality_key=[0,0,0,-3,0,0,0,0,0,0,0,0])
  self.assertEqual(compare(a,b,[])['reason'],'More Activities')
  self.assertFalse(compare(b,a,[])['better'])
 def test_apply_is_revision_checked_and_undoable(self):
  import tempfile,time,copy
  from pathlib import Path
  from app import Store
  from live import LiveSession
  from test_app import export
  from improvement import Improvement
  with tempfile.TemporaryDirectory() as d:
   store=Store(Path(d)/'test.db');store.import_csv(export('1'));store.generate_schedule(15,True);live=LiveSession(store)
   before=live.state();candidate=copy.deepcopy(before['schedule']);candidate['quality_key'][6]-=1
   def calculate(*args,**kw):return copy.deepcopy(candidate)
   engine=Improvement(live,calculator=calculate,budgets=(.1,.2,.3));job=engine.start({'revision':before['revision']})
   for _ in range(100):
    if engine.status()['status']!='running':break
    time.sleep(.005)
   self.assertEqual(store.state()['schedule'],before['schedule'])
   done=engine.status();self.assertTrue(done['comparison']['better'])
   after=engine.apply({'revision':before['revision'],'job_id':job['job_id']})
   self.assertEqual(after['undo_count'],1)
   restored=live.change('undo',{'revision':after['revision']});self.assertEqual(restored['schedule']['quality_key'],before['schedule']['quality_key'])
   with self.assertRaises(ValueError):engine.apply({'revision':before['revision'],'job_id':job['job_id']})
 def test_search_check_interrupts(self):
  from scheduler import generate
  def stop():raise TimeoutError()
  with self.assertRaises(TimeoutError):generate([event('g','g',(14,'09:00'),(14,'10:00'))],set(),check=stop)


class SearchLifecycleTests(unittest.TestCase):
 def setUp(self):
  import tempfile
  from pathlib import Path
  from app import Store
  from live import LiveSession
  from test_app import export
  self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
  self.store=Store(Path(self.temp.name)/'test.db');self.store.import_csv(export('1'));self.store.generate_schedule(15,True)
  self.live=LiveSession(self.store);self.before=self.live.state()
 def wait(self,engine):
  import time
  for _ in range(200):
   status=engine.status()
   if status['status']!='running':return status
   time.sleep(.005)
  self.fail('Search did not stop')
 def test_levels_keep_best_and_refuse_further_searches(self):
  import copy
  from improvement import Improvement
  widths=[]
  def calculate(state,**kw):
   widths.append(kw['max_states']);p=copy.deepcopy(state['schedule']);p['quality_key'][6]+=1
   return p # Worse candidate must never replace incumbent.
  engine=Improvement(self.live,calculate,budgets=(1,1,1))
  for i in range(3):
   engine.start({'revision':self.before['revision']});done=self.wait(engine)
   self.assertEqual(done['level'],i+1);self.assertFalse(done['comparison']['better'])
  self.assertEqual(widths,[768,1024,1536,2048,3072,4096]);self.assertIsNone(done['next_budget'])
  with self.assertRaises(ValueError):engine.start({'revision':self.before['revision']})
 def test_timeout_keeps_only_complete_pass(self):
  from improvement import Improvement
  def calculate(*args,**kw):raise TimeoutError()
  engine=Improvement(self.live,calculate);engine.start({'revision':self.before['revision']})
  done=self.wait(engine);self.assertEqual(done['status'],'budget_reached');self.assertEqual(done['completed_passes'],0)
  self.assertFalse(done['comparison']['better']);self.assertEqual(self.store.state()['schedule'],self.before['schedule'])
 def test_cancel_and_edit_invalidate_running_work(self):
  import threading,time
  from improvement import Improvement
  entered=threading.Event();ended=threading.Event()
  def calculate(*args,**kw):
   entered.set()
   try:
    while True:kw['check']();time.sleep(.001)
   finally:ended.set()
  engine=Improvement(self.live,calculate);self.live.improvement=engine
  job=engine.start({'revision':self.before['revision']});self.assertTrue(entered.wait(1))
  engine.cancel({'job_id':job['job_id']});self.assertTrue(ended.wait(1));self.assertEqual(engine.status()['status'],'cancelled')
  self.assertEqual(self.store.state()['schedule'],self.before['schedule'])
  entered.clear();ended.clear();engine.start({'revision':self.before['revision']});self.assertTrue(entered.wait(1))
  after=self.live.change('settings',{'revision':self.before['revision'],'gap_minutes':10,'avoid_repeats':True})
  self.assertTrue(ended.wait(1));self.assertEqual(engine.status()['level'],0);self.assertEqual(engine.status()['status'],'idle')
  with self.assertRaises(ValueError):engine.apply({'revision':after['revision'],'job_id':job['job_id']})
 def test_registered_session_stays_locked_in_deeper_search(self):
  from scheduler import generate
  rows=[event('locked','game',(14,'09:00'),(14,'11:00')),event('other','other',(14,'09:00'),(14,'10:00'))]
  rows[0]['registered']=True
  result=generate(rows,set(),max_states=1024)
  self.assertEqual(result['ids'],['locked'])

if __name__=='__main__':unittest.main()
