"""Conservative duplicate suggestions for private editor data and the hints CLI."""
import contextlib
import copy
import io
import json
from pathlib import Path
import tempfile
import unittest

from gene_archive import cli, hints


def person(pid, **fields):
    return {'id': pid, 'given_names': 'Пётр Иванович', 'surname': 'Семёнов',
            'display_name': 'Пётр Иванович Семёнов', 'sex': 'M',
            'birth': {'date': '1892-02-29'}, **fields}


def duplicates(*people):
    return [h for h in hints.hints({'people': people}) if h['code'] == 'possible_duplicate']


class DuplicateHints(unittest.TestCase):
    def test_cli_reports_both_ids_across_iso_and_gedcom_without_writing(self):
        people = [person('I1'), person('I2', given_names='  ПЕТР   Иванович', surname='семенов',
                                      birth={'date': '29 FEB 1892'}, death={'date': '1954'})]
        with tempfile.TemporaryDirectory() as work:
            path = Path(work) / 'family_tree.json'
            original = json.dumps({'people': people})
            path.write_text(original)
            args = ['hints', work, '--code', 'possible_duplicate']
            with contextlib.redirect_stdout(io.StringIO()) as output:
                cli.main(args + ['--json'])
            item, = json.loads(output.getvalue())
            self.assertEqual((item['id'], item['params']['other_id']), ('I1', 'I2'))
            self.assertEqual(item['params']['dates'], '1892-02-29')
            self.assertIn('I2', hints.text(item, 'ru'))
            with contextlib.redirect_stdout(io.StringIO()) as output:
                cli.main(args)
            self.assertIn('I1', output.getvalue())
            self.assertIn('I2', output.getvalue())
            self.assertEqual(path.read_text(), original)

    def test_incomplete_dates_require_both_birth_and_death(self):
        a = person('I1', birth={'date': '1892'})
        b = person('I2', birth={'date': '1892'})
        self.assertFalse(duplicates(a, b))
        a['death'] = b['death'] = {'date': '1954'}
        item, = duplicates(a, b)
        self.assertEqual(item['params']['dates'], '1892 – 1954')

    def test_conflicting_or_uncertain_records_are_skipped(self):
        for change in (
            {'placeholder': True}, {'research_status': 'unlinked_candidate'}, {'sex': 'F'},
            {'given_names': 'Пётр Ильич'}, {'surname': 'Другой'},
            {'birth': {'date': '1892-02-29', 'style': 'old'}}, {'birth': {'date': '1892-03-01'}},
            {'death': {'date': '1955'}}, {'living': True},
        ):
            with self.subTest(change=change):
                self.assertFalse(duplicates(person('I1', death={'date': '1954'}), person('I2', **change)))
        for change in (
            {'surname': ''}, {'given_names': '?'}, {'given_names': 'П.'}, {'surname': 'Unknown'},
            {'birth': {'date': 'ABT 29 FEB 1892'}}, {'birth': {'date': '1892-02-29', 'status': 'estimated'}},
            {'birth': {'date': '1891-02-29'}},
        ):
            with self.subTest(change=change):
                self.assertFalse(duplicates(person('I1', **change), person('I2', **change)))

    def test_no_bridge_between_conflicting_death_dates(self):
        self.assertFalse(duplicates(person('I1'), person('I2', death={'date': '1954'}),
                                    person('I3', death={'date': '1977'})))

    def test_repeated_imports_scale_linearly_and_leave_data_untouched(self):
        people = [person('I' + str(i)) for i in range(1000)]
        before = copy.deepcopy(people)
        result = duplicates(*people)
        self.assertEqual(len(result), len(people) - 1)
        self.assertEqual({item['params']['other_id'] for item in result}, {p['id'] for p in people[1:]})
        self.assertEqual(before, people)
