import tempfile
import unittest
from pathlib import Path
from session_rules import annotate, priorities
from families import annotate as annotate_families
from scheduler import generate
from test_time_rules import event
from test_app import export
from app import Store
from live import LiveSession


def rows():
    a=event('ordinary','deluxe',(14,'09:00'),(14,'10:00'))
    b=event('guest','standard',(14,'09:00'),(14,'12:00'))
    c=event('other','other',(14,'10:00'),(14,'12:00'))
    for e in (a,b,c):e['preference_score']=2
    b['title']='Game with Guest'
    return [a,b,c]


def family(policy='prefer'):
    return {'f':dict(name='Game',repeat_rule='family',priority=False,preferred_variant='Deluxe',required_variants=[],members={'deluxe':'Deluxe','standard':'Standard'},guest_policy=policy)}


def rules(policy=None):
    return {'session':{},'title':{'game with guest':{'guest':True,'policy':policy}}}


def solve(es,r=None,f=None):
    r=rules() if r is None else r;f=family() if f is None else f
    es=annotate(annotate_families(es,f),r,f)
    return generate(es,priorities(r,f)[0],0)


class GuestTests(unittest.TestCase):
    def test_guest_preferred_before_deluxe(self):
        self.assertEqual(solve(rows()[:2])['ids'],['guest'])
    def test_more_activities_beats_soft_guest_preference(self):
        self.assertEqual(solve(rows())['ids'],['ordinary','other'])
    def test_family_no_preference_restores_deluxe(self):
        self.assertEqual(solve(rows()[:2],f=family('none'))['ids'],['ordinary'])
    def test_family_priority_beats_count(self):
        self.assertEqual(solve(rows(),f=family('prioritize'))['ids'],['guest'])
    def test_session_override_beats_family_default(self):
        self.assertEqual(solve(rows(),rules('prioritize'),family('none'))['ids'],['guest'])
        self.assertEqual(solve(rows()[:2],rules('none'))['ids'],['ordinary'])
    def test_best_guest_placement(self):
        es=rows();later=event('later','standard',(14,'13:00'),(14,'14:00'));later['title']='Game with Guest';es.append(later)
        self.assertEqual(solve(es,f=family('prioritize'))['ids'],['other','later'])
    def test_ordinary_registration_cannot_satisfy_guest_priority(self):
        es=rows();es[0]['registered']=True;p=solve(es,f=family('prioritize'))
        self.assertIn('ordinary',p['ids']);self.assertTrue(p['unmet'])
    def test_avoid_and_registered_guest(self):
        es=rows();es[1]['excluded']=True
        self.assertNotIn('guest',solve(es,f=family('prioritize'))['ids'])
        es[1]['registered']=True;p=solve(es,f=family('prioritize'));self.assertIn('guest',p['ids']);self.assertFalse(p['unmet'])
    def test_title_refresh_and_direct_unmark(self):
        es=rows();es[1]['title']='  GAME  with Guest ';es[1]['id']='new'
        self.assertTrue(annotate(es,rules(),{})[1]['convention_guest'])
        r=rules();r['session']['new']={'guest':False,'policy':None}
        self.assertFalse(annotate(es,r,{})[1]['convention_guest'])
    def test_missing_family_guest_priority_is_explained(self):
        self.assertTrue(solve(rows()[:1],f=family('prioritize'))['unmet'])
    def test_reminder_only_explanation(self):
        from deadline_planner import plan
        from test_deadlines import config
        f=family('prioritize');es=annotate(annotate_families(rows(),f),rules(),f)
        p=plan(es,priorities(rules(),f)[0],0,True,None,{'standard':config()}, {})
        self.assertIn('Reminder Only',p['reasons']['guest-family:f'])
    def test_explicit_no_preference_is_not_reset_when_marking_again(self):
        with tempfile.TemporaryDirectory() as d:
            s=Store(Path(d)/'plan.db');s.import_csv(export('1','2'));g=s.state()['groups'][0]['id']
            f=family('none')['f'];f['members']={g:'Standard'};f['preferred_variant']=None;s.set_family(None,f)
            s.set_session_rule('1','session',True,None)
            self.assertEqual(s.state()['events'][0]['guest_policy'],'none')
            s.set_session_rule('1','session',False,None);s.set_session_rule('1','session',True,None)
            self.assertEqual(s.state()['events'][0]['session_score'],0)
    def test_failed_family_guest_batch_restores_all_changes(self):
        with tempfile.TemporaryDirectory() as d:
            s=Store(Path(d)/'plan.db');s.import_csv(export('1','2'));live=LiveSession(s);st=live.state();g=st['groups'][0]['id']
            f=family()['f'];f['members']={g:'Standard'};f['preferred_variant']=None
            with self.assertRaises(ValueError):live.change('family',dict(revision=st['revision'],id=None,config=f,guest_changes=[dict(id='1',scope='session',guest=True),dict(id='2',scope='invalid',guest=True)]))
            self.assertEqual(live.state()['session_rules'],st['session_rules']);self.assertEqual(live.state()['revision'],st['revision']);self.assertEqual(live.state()['undo_count'],0)
    def test_live_save_reload_and_undo(self):
        with tempfile.TemporaryDirectory() as d:
            s=Store(Path(d)/'plan.db');s.import_csv(export('1','2'));live=LiveSession(s)
            st=live.change('session-rule',dict(revision=live.state()['revision'],id='1',scope='title',guest=True,policy=None))
            self.assertEqual(st['undo_count'],1);self.assertTrue(all(e['convention_guest'] for e in st['events']))
            self.assertTrue(all(e['session_score']==1 for e in st['events']))
            self.assertEqual(Store(s.path).state()['session_rules'],st['session_rules'])
            st=live.change('undo',dict(revision=st['revision']));self.assertFalse(st['session_rules']['title'])
    def test_family_save_guest_changes_is_one_undo(self):
        with tempfile.TemporaryDirectory() as d:
            s=Store(Path(d)/'plan.db');s.import_csv(export('1','2'));live=LiveSession(s);st=live.state();g=st['groups'][0]['id']
            f=family('none')['f'];f['members']={g:'Standard'};f['preferred_variant']=None
            st=live.change('family',dict(revision=st['revision'],id=None,config=f,guest_changes=[dict(id='1',scope='session',guest=True,policy=None)]))
            self.assertEqual(st['undo_count'],1);self.assertEqual(st['events'][0]['session_score'],0)
            self.assertTrue(st['events'][0]['convention_guest']);self.assertFalse(st['events'][1]['convention_guest'])
            st=live.change('undo',dict(revision=st['revision']));self.assertFalse(st['families']);self.assertFalse(st['session_rules']['session'])

if __name__=='__main__':unittest.main()
