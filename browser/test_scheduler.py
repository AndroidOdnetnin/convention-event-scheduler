import unittest
from scheduler import generate


def event(id, group, start, end, registered=False, present=True):
    return dict(id=id, group_id=group, start=f'2027-01-{start[0]:02d}T{start[1]}:00+00:00',
                end=f'2027-01-{end[0]:02d}T{end[1]}:00+00:00', registered=registered,
                present=present, title=id)


class SchedulerTests(unittest.TestCase):
    def test_bounded_search_keeps_paths_for_a_later_priority_occurrence(self):
        rows=[event('water-thu','water',(14,'09:00'),(14,'12:00')),
              event('water-fri','water',(15,'09:00'),(15,'12:00')),
              event('short-a','a',(14,'09:00'),(14,'10:00')),
              event('short-b','b',(14,'10:15'),(14,'11:15'))]
        rows += [event('choice-'+str(i),'g-'+str(i),(14,'12:15'),(14,'13:00')) for i in range(20)]
        result=generate(rows,{'water'},15,True,max_states=8)
        self.assertIn('water-fri',result['ids'])
        self.assertEqual(len(result['ids']),4)

    def test_later_occurrence_leaves_room_for_more_activities(self):
        rows = [event('water-thu','water',(14,'09:00'),(14,'12:00')),
                event('water-fri','water',(15,'09:00'),(15,'12:00')),
                event('short-a','a',(14,'09:00'),(14,'10:00')),
                event('short-b','b',(14,'10:15'),(14,'11:15'))]
        result = generate(rows, {'water'}, 15, True)
        self.assertEqual(set(result['ids']), {'water-fri','short-a','short-b'})
        self.assertTrue(result['exhaustive'])
        self.assertEqual(result['unmet'], [])

    def test_locks_survive_conflicts_missing_source_and_repeat_rule(self):
        rows = [event('locked-a','x',(14,'09:00'),(14,'11:00'),True,False),
                event('locked-b','x',(14,'10:00'),(14,'12:00'),True),
                event('blocked','z',(14,'11:30'),(14,'13:00')),
                event('repeat','x',(15,'09:00'),(15,'10:00'))]
        result = generate(rows, set(), 15, True)
        self.assertEqual(set(result['ids']), {'locked-a','locked-b'})
        self.assertTrue(any(d['code']=='LOCK_CONFLICT' for d in result['warnings']))
        self.assertTrue(any(d['code']=='SOURCE_MISSING' for d in result['warnings']))

    def test_free_entry_gap_and_repeats(self):
        rows = [event('a','x',(14,'09:00'),(14,'10:00')),
                event('b','x',(14,'10:22'),(14,'11:00'))]
        self.assertEqual(len(generate(rows,set(),22,False)['ids']),2)
        self.assertEqual(len(generate(rows,set(),23,False)['ids']),1)
        self.assertEqual(len(generate(rows,set(),0,True)['ids']),1)

    def test_required_activity_outweighs_optional_count(self):
        rows = [event('required','r',(14,'09:00'),(14,'12:00')),
                event('short-a','a',(14,'09:00'),(14,'10:00')),
                event('short-b','b',(14,'10:15'),(14,'11:15'))]
        self.assertEqual(generate(rows,{'r'},15,True)['ids'],['required'])

    def test_unmet_priority_is_visible_and_limited_search_honest(self):
        rows = [event('lock','l',(14,'09:00'),(14,'12:00'),True),
                event('required','r',(14,'09:30'),(14,'11:00'))]
        result = generate(rows,{'r'},15,True)
        self.assertEqual(result['unmet'],['r'])
        self.assertIn('registered',result['reasons']['r'].lower())
        alternatives = [event(str(i),str(i),(14,'09:00'),(14,'10:00')) for i in range(6)]
        self.assertFalse(generate(alternatives,set(),15,True,max_states=2)['exhaustive'])

    def test_overnight_overlap_uses_actual_instants(self):
        rows=[event('night','a',(14,'23:00'),(15,'01:00'),True),
              event('early','b',(15,'00:30'),(15,'02:00'))]
        self.assertEqual(generate(rows,set(),15,True)['ids'],['night'])

if __name__=='__main__':
    unittest.main()
