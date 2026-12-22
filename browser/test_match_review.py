import csv,io,tempfile,unittest
from pathlib import Path
from families import suggest
from app import Store
from live import LiveSession
from test_app import export

class MatchReviewTests(unittest.TestCase):
 def test_blocked_pair_does_not_hide_other_strong_pairs(self):
  groups=[dict(id=str(i),name=n) for i,n in enumerate(['The Gang','The Gang Deluxe','The Gang with Guest'])]
  events=[dict(group_id=g['id'],present=True,registered=False,type='Game',description='') for g in groups]
  matches=suggest(groups,events,[['1','0']])
  self.assertEqual({tuple(m['groups']) for m in matches},{('0','2'),('1','2')})
  self.assertEqual(len(suggest(groups,events)),1)
 def test_pair_persists_restores_independently_and_undoes(self):
  with tempfile.TemporaryDirectory() as d:
   path=Path(d)/'test.db';store=Store(path)
   rows=list(csv.DictReader(io.StringIO(export('1','2'))));rows[1]['Event Name']='Waterdeep Deluxe'
   out=io.StringIO();w=csv.DictWriter(out,fieldnames=rows[0]);w.writeheader();w.writerows(rows);source=out.getvalue();store.import_csv(source)
   live=LiveSession(store);s=live.state();pair=sorted(e['group_id'] for e in s['events']);key=s['family_matches'][0]['key']
   def change(action,**kw):return live.change(action,dict(revision=live.state()['revision'],**kw))
   change('dismiss-match',key=key)
   s=change('different-games',groups=pair)
   self.assertEqual(s['different_games'],[pair]);self.assertFalse(s['family_matches'])
   change('dismiss-match',restore=True)
   self.assertEqual(live.state()['different_games'],[pair])
   change('import',csv=source)
   self.assertEqual(Store(path).state()['different_games'],[pair])
   s=change('different-games',groups=pair,restore=True)
   self.assertFalse(s['different_games']);self.assertTrue(s['family_matches'])
   s=change('undo');self.assertEqual(s['different_games'],[pair])
   for bad in ([pair[0],pair[0]],[pair[0],'unknown'],[pair[0]],'bad'):
    with self.subTest(bad=bad),self.assertRaises(ValueError):change('different-games',groups=bad)
   self.assertEqual(live.state()['different_games'],[pair])
   with self.assertRaises(ValueError):change('different-games',groups=pair,restore='yes')

if __name__=='__main__':unittest.main()
