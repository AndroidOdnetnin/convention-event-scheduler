import csv
import io
import tempfile
import unittest
from pathlib import Path
from families import annotate, suggest, priorities, validate_family
from scheduler import generate
from test_time_rules import event
from app import Store
from live import LiveSession
from test_app import export


def family(**changes):
    result=dict(name='The Gang',repeat_rule='family',priority=False,preferred_variant='Deluxe',required_variants=[],members={'standard':'Standard','deluxe':'Deluxe'})
    result.update(changes)
    return result


def solve(rows,f=None,repeats=True):
    families={'f':f or family()}
    return generate(annotate(rows,families),priorities(families)[0],0,repeats)


class FamilyTests(unittest.TestCase):
    def test_strong_groups_all_eight_sessions_but_not_ganges(self):
        names=['The Gang with MANA Oasis','The Gang','The Gang Deluxe','The Gang Deluxe!','Rajas of the Ganges']
        groups=[dict(id=str(i),name=n) for i,n in enumerate(names)]
        events=[dict(id=f'{i}-{j}',group_id=str(i),present=True,registered=False,type='Board Game',description='') for i,n in enumerate(names) for j in range([4,1,1,2,1][i])]
        match=next(m for m in suggest(groups,events) if m['confidence']=='strong')
        self.assertEqual(set(match['groups']),{'0','1','2','3'});self.assertEqual(match['session_count'],8)
        self.assertTrue(match['reasons']);self.assertNotIn('4',match['groups'])

    def test_possible_match_is_not_a_strong_match(self):
        groups=[dict(id='a',name='Castle Adventure'),dict(id='b',name='Castle Adventures')]
        events=[dict(id=g['id'],group_id=g['id'],present=True,registered=False,type='Game',description='') for g in groups]
        self.assertEqual(suggest(groups,events)[0]['confidence'],'possible')

    def test_family_one_session_prefers_deluxe(self):
        rows=[event('s','standard',(14,'09:00'),(14,'10:00')),event('d','deluxe',(14,'11:00'),(14,'12:00'))]
        self.assertEqual(solve(rows)['ids'],['d'])
        self.assertEqual(solve(rows,repeats=False)['ids'],['d'])

    def test_variant_rule_allows_one_each_even_when_convention_avoids_repeats(self):
        rows=[event('s','standard',(14,'09:00'),(14,'10:00')),event('d','deluxe',(14,'11:00'),(14,'12:00')),event('d2','deluxe',(14,'13:00'),(14,'14:00'))]
        p=solve(rows,family(repeat_rule='variant'));self.assertEqual(len(p['ids']),2);self.assertIn('s',p['ids'])
        p=solve(rows,family(repeat_rule='default'),repeats=False);self.assertEqual(len(p['ids']),3)
        p=solve(rows,family(repeat_rule='default'));self.assertEqual(p['ids'],['d'])

    def test_more_activities_beats_preferred_variant(self):
        rows=[event('s','standard',(14,'09:00'),(14,'10:00')),event('d','deluxe',(14,'09:00'),(14,'12:00')),event('other','other',(14,'10:00'),(14,'12:00'))]
        self.assertEqual(set(solve(rows)['ids']),{'s','other'})

    def test_family_and_required_variant_are_satisfied_together(self):
        rows=[event('s','standard',(14,'09:00'),(14,'10:00')),event('d','deluxe',(14,'09:00'),(14,'12:00')),event('other','other',(14,'10:00'),(14,'12:00'))]
        p=solve(rows,family(priority=True,required_variants=['Deluxe']))
        self.assertEqual(p['ids'],['d']);self.assertEqual(p['priority_count'],2);self.assertFalse(p['unmet'])

    def test_avoid_and_locks_override_preference(self):
        s=event('s','standard',(14,'09:00'),(14,'10:00'),True);d=event('d','deluxe',(14,'11:00'),(14,'12:00'))
        self.assertEqual(solve([s,d])['ids'],['s'])
        s['registered']=False;d['excluded']=True
        self.assertEqual(solve([s,d])['ids'],['s'])

    def test_conflicting_family_registrations_stay_with_warning(self):
        rows=[event('s','standard',(14,'09:00'),(14,'10:00'),True),event('d','deluxe',(14,'11:00'),(14,'12:00'),True)]
        p=solve(rows);self.assertEqual(len(p['ids']),2);self.assertTrue(any(w['code']=='FAMILY_REGISTRATIONS' for w in p['warnings']))

    def test_unmet_variant_is_explained(self):
        d=event('d','deluxe',(14,'11:00'),(14,'12:00'));d['excluded']=True
        p=solve([d],family(required_variants=['Deluxe']))
        self.assertEqual(len(p['unmet']),1);self.assertIn('Avoid',next(iter(p['reasons'].values())))

    def test_persistence_refresh_and_undo_do_not_change_groups_or_bookings(self):
        with tempfile.TemporaryDirectory() as folder:
            store=Store(Path(folder)/'test.db')
            rows=list(csv.DictReader(io.StringIO(export('1','2'))));rows[1]['Event Name']='Waterdeep Deluxe'
            out=io.StringIO();w=csv.DictWriter(out,fieldnames=rows[0]);w.writeheader();w.writerows(rows)
            store.import_csv(out.getvalue());store.register('1',True);store.generate_schedule(15,True)
            live=LiveSession(store);before=live.state();members={e['group_id']:('Standard' if e['id']=='1' else 'Deluxe') for e in before['events']}
            config=family(members=members)
            after=live.change('family',dict(id=None,config=config,revision=before['revision']))
            self.assertEqual(after['groups'],before['groups']);self.assertEqual([e['registered'] for e in after['events']],[True,False])
            self.assertEqual(len(after['families']),1);self.assertEqual(Store(store.path).state()['families'],after['families'])
            store.import_csv(out.getvalue());self.assertEqual(store.state()['families'],after['families'])
            restored=live.change('undo',dict(revision=store.state()['revision']))
            self.assertFalse(restored['families']);self.assertEqual(restored['groups'],before['groups'])

    def test_shared_variant_label_caps_distinct_source_groups(self):
        rows=[event('d','deluxe',(14,'09:00'),(14,'10:00')),event('d2','deluxe2',(14,'11:00'),(14,'12:00'))]
        p=solve(rows,family(repeat_rule='variant',members={'deluxe':'Deluxe','deluxe2':'Deluxe'}))
        self.assertEqual(len(p['ids']),1)

    def test_dismiss_restore_and_family_removal_are_undoable(self):
        with tempfile.TemporaryDirectory() as folder:
            store=Store(Path(folder)/'test.db');store.import_csv(export('1'))
            g=store.state()['events'][0]['group_id'];cfg=family(members={g:'Standard'},preferred_variant=None)
            live=LiveSession(store)
            a=live.change('family',dict(id=None,config=cfg,revision=live.state()['revision']))
            id=next(iter(a['families']))
            b=live.change('family',dict(id=id,config=None,revision=a['revision']))
            self.assertFalse(b['families'])
            c=live.change('undo',dict(revision=b['revision']));self.assertEqual(c['families'],a['families'])
            with store.connect() as db:db.execute("INSERT OR REPLACE INTO settings VALUES('dismissed_matches','[\"example\"]')")
            c=live.change('dismiss-match',dict(restore=True,revision=c['revision']))
            self.assertFalse(c['dismissed_matches'])
            c=live.change('undo',dict(revision=c['revision']));self.assertEqual(c['dismissed_matches'],['example'])

    def test_family_priority_requests_fill_visit_without_existing_gap(self):
        from visit_planner import plan
        from test_visits import config
        from day_rules import defaults
        f={'f':family(priority=True)}
        rows=[event('hall','standard',(14,'09:00'),(14,'12:00'))]
        p=plan(annotate(rows,f),priorities(f)[0],15,True,defaults(),{'standard':config(timing='fill')},{})
        self.assertEqual(len(p['visits']),1);self.assertFalse(p['unmet'])

    def test_family_cap_applies_to_flexible_extra_visits(self):
        from visit_planner import plan
        from test_visits import config
        from day_rules import defaults
        rows=[event('s','standard',(14,'08:00'),(14,'09:00'),True),event('hall','deluxe',(14,'09:00'),(14,'17:00')),event('end','end',(14,'16:00'),(14,'17:00'),True)]
        p=plan(annotate(rows,{'f':family()}),set(),15,True,defaults(),{'deluxe':config(timing='fill')},{})
        self.assertFalse(p['visits'])

    def test_bgg_metadata_validation_and_legacy_defaults(self):
        groups=[dict(id='standard'),dict(id='deluxe')]
        old=validate_family(family(),groups,{},None)
        self.assertIsNone(old['bgg_id']);self.assertEqual(old['variant_bgg_ids'],{})
        f=validate_family(family(bgg_id='00123',variant_bgg_ids={'Deluxe':'456'}),groups,{},None)
        self.assertEqual(f['bgg_id'],'123');self.assertEqual(f['variant_bgg_ids'],{'Deluxe':'456'})
        for value in ('https://example.com','-1','0','1.2',True,'1234567890123'):
            with self.subTest(value=value),self.assertRaises(ValueError):validate_family(family(bgg_id=value),groups,{},None)
        with self.assertRaises(ValueError):validate_family(family(variant_bgg_ids={'Unknown':'123'}),groups,{},None)

    def test_bgg_links_persist_and_undo_without_changing_schedule(self):
        with tempfile.TemporaryDirectory() as folder:
            store=Store(Path(folder)/'test.db');store.import_csv(export('1'))
            g=store.state()['events'][0]['group_id'];cfg=family(members={g:'Standard'},preferred_variant=None)
            live=LiveSession(store);a=live.change('family',dict(id=None,config=cfg,revision=live.state()['revision']))
            id=next(iter(a['families']));cfg.update(bgg_id='123',variant_bgg_ids={'Standard':'456'})
            b=live.change('family',dict(id=id,config=cfg,revision=a['revision']))
            self.assertEqual(b['schedule']['ids'],a['schedule']['ids']);self.assertEqual(Store(store.path).state()['families'][id]['bgg_id'],'123')
            c=live.change('undo',dict(revision=b['revision']));self.assertIsNone(c['families'][id]['bgg_id'])

    def test_duplicate_membership_is_rejected(self):
        with tempfile.TemporaryDirectory() as folder:
            store=Store(Path(folder)/'test.db');store.import_csv(export('1'))
            g=store.state()['events'][0]['group_id'];cfg=family(members={g:'Standard'},preferred_variant=None)
            store.set_family(None,cfg)
            with self.assertRaises(ValueError):store.set_family(None,cfg)

if __name__=='__main__':unittest.main()
