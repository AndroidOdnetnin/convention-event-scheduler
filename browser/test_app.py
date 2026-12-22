import csv
import io
import tempfile
import unittest
from pathlib import Path

from app import Store, parse_export


def export(*ids, edition='sample'):
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(['Event Number', 'Event Name', 'Event Type', 'Start Date (UTC)', 'Duration (minutes)', 'View URI'])
    for id in ids:
        writer.writerow([id, 'Waterdeep', 'Board Games', '2027-01-14T15:00:00', '60', f'/conventions/{edition}/schedule/{id}'])
    return out.getvalue()


class ImportTests(unittest.TestCase):
    def test_retains_alternative_occurrences(self):
        rows = parse_export(export('1', '2'))
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]['activity'], rows[1]['activity'])
        self.assertNotEqual(rows[0]['id'], rows[1]['id'])

    def test_duplicate_and_invalid_duration_rejected(self):
        with self.assertRaises(ValueError):
            parse_export(export('1', '1'))
        with self.assertRaises(ValueError):
            parse_export(export('1').replace(',60,', ',0,'))

    def test_persistence_and_refresh_keep_missing_registration(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'test.db'
            store = Store(path)
            store.import_csv(export('1', '2'))
            store.register('1', True)
            store.import_csv(export('2'))
            rows = Store(path).state()['events']
            one = next(row for row in rows if row['id'] == '1')
            self.assertTrue(one['registered'])
            self.assertFalse(one['present'])

    def test_wrong_edition_does_not_replace_catalog(self):
        with tempfile.TemporaryDirectory() as folder:
            store = Store(Path(folder) / 'test.db')
            store.import_csv(export('1'))
            with self.assertRaises(ValueError):
                store.import_csv(export('2', edition='other'))
            self.assertEqual([e['id'] for e in store.state()['events']], ['1'])

    def test_unknown_registration_rejected(self):
        with tempfile.TemporaryDirectory() as folder:
            store = Store(Path(folder) / 'test.db')
            with self.assertRaises(ValueError):
                store.register('unknown', True)


if __name__ == '__main__':
    unittest.main()
