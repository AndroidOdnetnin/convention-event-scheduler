import csv
import io
import tempfile
import unittest
from pathlib import Path
from tournaments import annotate, defaults, suggest
from families import annotate as family_annotate
from scheduler import generate
from app import Store
from live import LiveSession
from test_app import export
from test_time_rules import event
from test_families import family


def item(id,title,group=None):
    e=event(id,group or id,(14,'09:00'),(14,'10:00'));e.update(title=title,description='',preference_score=2);return e


def catalog():
    return [item('learn','Learn to Play boop. - WI State Championship Game'),item('champ','The 2027 WI State Championships - boop.'),item('combined','Haunted Inheritance - Learn to Play and Tournament'),dict(item('scenario','Churchill'),description='Using the Tournament Scenario. Brief teach provided.')]


class TournamentTests(unittest.TestCase):
    def test_review_distinguishes_standalone_teaching_and_combined_tournament(self):
        es=catalog();es[0]['description']='Learn the title and enter the official tournament later in the weekend!'
        candidates={c['group_id']:c for c in suggest(es)}
        self.assertEqual(candidates['learn']['suggested'],False)
        self.assertEqual(candidates['champ']['suggested'],True)
        self.assertEqual(candidates['combined']['suggested'],True)
        self.assertEqual(candidates['scenario']['confidence'],'possible')
        self.assertIsNone(candidates['scenario']['suggested'])
        self.assertTrue(candidates['learn']['reasons'])
    def test_dodos_all_rounds_counted_without_merging(self):
        es=[item(str(i),'Dodos Riding Dinos Tournament - '+('1st Round' if i<6 else 'Semi Final' if i<8 else 'FINAL ROUND'),'first' if i<6 else 'semi' if i<8 else 'final') for i in range(9)]
        cs=suggest(es);self.assertEqual(sum(c['session_count'] for c in cs),9);self.assertTrue(all(c['suggested'] for c in cs));self.assertEqual(len(cs),3)
    def test_description_mentions_do_not_label_automatically(self):
        es=annotate(catalog(),defaults(),{})
        self.assertFalse(any(e['tournament'] for e in es));self.assertFalse(any(e.get('excluded',False) for e in es))
    def test_mixed_family_explicit_teaching_override(self):
        f={'f':family(members={'learn':'Standard','champ':'Standard'},preferred_variant=None,tournament=True)}
        settings=defaults();settings['activities']['learn']=False
        es=annotate(family_annotate(catalog()[:2],f),settings,f)
        self.assertFalse(es[0]['excluded']);self.assertTrue(es[1]['tournament_excluded'])
        self.assertEqual(generate(es,{'champ'},0)['ids'],['learn'])
    def test_explicit_activity_tournament_without_family(self):
        settings=defaults();settings['activities']['champ']=True
        e=annotate(catalog(),settings,{})[1];self.assertTrue(e['excluded']);self.assertIn('Avoid Tournaments',e['preference_reason'])
    def test_turn_off_tournaments_preserves_other_avoid(self):
        settings=defaults();settings.update(avoid=False,activities={'champ':True});es=catalog();es[1]['excluded']=True
        e=annotate(es,settings,{})[1];self.assertTrue(e['excluded']);self.assertFalse(e['tournament_excluded'])
    def test_registration_stays_locked_and_priority_explained(self):
        settings=defaults();settings['activities']['champ']=True;es=catalog()[:2]
        p=generate(annotate(es,settings,{}),{'champ'},0);self.assertIn('Avoid Tournaments',p['reasons']['champ'])
        es[1]['registered']=True;p=generate(annotate(es,settings,{}),{'champ'},0)
        self.assertIn('champ',p['ids']);self.assertTrue(p['warnings']);self.assertFalse(p['unmet'])
    def test_mixed_activity_group_requires_review(self):
        es=catalog()[:2]
        for e in es:e['group_id']='mixed'
        c=suggest(es)[0];self.assertIsNone(c['suggested']);self.assertEqual(c['confidence'],'possible');self.assertEqual(c['session_count'],2)
    def test_family_and_guest_priorities_cannot_override_tournament_avoidance(self):
        from session_rules import annotate as guest_annotate
        f={'f':family(members={'champ':'Standard'},preferred_variant='Standard',tournament=True,guest_policy='prioritize')}
        es=family_annotate(catalog()[:2],f)
        es=guest_annotate(es,{'session':{'champ':{'guest':True,'policy':None}},'title':{}},f)
        es=annotate(es,defaults(),f);p=generate(es,{'family:f','guest-family:f'},0)
        self.assertEqual(set(p['unmet']),{'family:f','guest-family:f'});self.assertNotIn('champ',p['ids'])
    def test_full_review_uses_current_source_titles(self):
        es=catalog();es[1]['present']=False
        self.assertNotIn('champ',{c['group_id'] for c in suggest(es)})
    def test_import_save_reload_undo(self):
        with tempfile.TemporaryDirectory() as d:
            s=Store(Path(d)/'plan.db');s.import_csv(export('1','2'));live=LiveSession(s);g=live.state()['events'][0]['group_id']
            before=live.state();st=live.change('tournaments',dict(revision=before['revision'],avoid=True,changes=[dict(group_id=g,value=True)]))
            self.assertEqual(st['undo_count'],1);self.assertTrue(all(e['tournament_excluded'] for e in st['events']))
            self.assertEqual(Store(s.path).state()['tournaments'],st['tournaments'])
            st=live.change('undo',dict(revision=st['revision']));self.assertEqual(st['tournaments'],before['tournaments'])
            s.set_tournaments(True,[dict(group_id=g,value=True)]);s.import_csv(export('1','2','3'));self.assertTrue(all(e['tournament'] for e in s.state()['events']))
    def test_bad_batch_is_atomic(self):
        with tempfile.TemporaryDirectory() as d:
            s=Store(Path(d)/'plan.db');s.import_csv(export('1'));st=s.state();g=st['events'][0]['group_id']
            with self.assertRaises(ValueError):s.set_tournaments(True,[dict(group_id=g,value=True),dict(group_id='missing',value=True)])
            self.assertEqual(s.state()['tournaments'],st['tournaments']);self.assertEqual(s.state()['revision'],st['revision'])
    def test_family_save_override_and_undo(self):
        with tempfile.TemporaryDirectory() as d:
            s=Store(Path(d)/'plan.db');s.import_csv(export('1'));live=LiveSession(s);st=live.state();g=st['events'][0]['group_id']
            f=family(members={g:'Standard'},preferred_variant=None,tournament=True)
            st=live.change('family',dict(revision=st['revision'],id=None,config=f,tournament_changes=[dict(group_id=g,value=False)]))
            self.assertEqual(st['undo_count'],1);self.assertFalse(st['events'][0]['tournament'])
            st=live.change('undo',dict(revision=st['revision']));self.assertFalse(st['families']);self.assertFalse(st['tournaments']['activities'])

if __name__=='__main__':unittest.main()
