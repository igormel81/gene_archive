"""Verify whole compressed backups and the private inventory used for migrations."""
import contextlib
import gzip
import io
import json
from pathlib import Path
import sqlite3
import tarfile
import tempfile
import unittest
from unittest.mock import patch

from gene_archive import backup, cli
from gene_archive.editor import Accounts


class BackupIntegrity(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)
        self.site = self.root / 'site'
        self.archive = self.root / 'archive.tar.gz'
        self.destination = self.root / 'restored'
        self.state = self.site / '.gene-state'
        with contextlib.redirect_stdout(io.StringIO()):
            cli.main(['init', str(self.site), '--lang', 'en'])

    def test_incomplete_or_corrupt_gzip_never_publishes(self):
        backup.create(self.site, self.archive)
        original = self.archive.read_bytes()
        damaged_crc = bytearray(original)
        damaged_crc[-8] ^= 1
        for case, data in (
            ('truncated payload', original[:len(original) // 2]),
            ('missing trailer', original[:-8]),
            ('wrong checksum', damaged_crc),
            ('trailing data', original + gzip.compress(b'unexpected payload')),
        ):
            with self.subTest(case=case):
                self.archive.write_bytes(data)
                with self.assertRaises(backup.BackupError):
                    backup.restore(self.archive, self.destination)
                with self.assertRaises(backup.BackupError):
                    backup.restore(self.archive, check=True)
                self.assertFalse(self.destination.exists())

    def test_manifest_is_included_in_size_limit_at_creation(self):
        backup.create(self.site, self.archive)
        with tarfile.open(self.archive) as tar:
            size = sum(member.size for member in tar if member.name != 'manifest.json')
        other = self.root / 'other.tar.gz'
        with patch.object(backup, 'MAX_BYTES', size):
            with self.assertRaises(backup.BackupError):
                backup.create(self.site, other)
            self.assertFalse(other.exists())

    def test_missing_server_tables_are_detected_before_publication(self):
        self.state.mkdir(exist_ok=True)
        for name, table in [('comments.db', 'comments'), ('editor.db', 'users')]:
            with self.subTest(name=name):
                path = self.state / name
                path.touch()
                with self.assertRaisesRegex(backup.BackupError, 'missing table ' + table):
                    backup.create(self.site, self.archive)
                self.assertFalse(self.archive.exists())
                path.unlink()

    def test_legacy_backup_with_valid_checksums_and_empty_database_is_rejected(self):
        self.state.mkdir(exist_ok=True)
        (self.state / 'comments.db').touch()
        # A previous writer only checked SQLite page integrity.
        with patch.object(backup, 'STATE_TABLES', {}):
            backup.create(self.site, self.archive)
        with self.assertRaisesRegex(backup.BackupError, 'missing table comments'):
            backup.restore(self.archive, self.destination)
        self.assertFalse(self.destination.exists())

    def test_private_counts_survive_copy_and_restore(self):
        path = self.site / 'family_tree.json'
        tree = json.loads(path.read_text())
        tree['sources'].append({'id': 'S1', 'title': 'Private', 'kind': 'family_photo', 'hidden': True})
        path.write_text(json.dumps(tree))
        accounts = Accounts(self.state)
        accounts.add_user('editor')
        with contextlib.closing(sqlite3.connect(self.state / 'comments.db')) as db:
            db.execute('PRAGMA journal_mode=WAL')
            db.execute('CREATE TABLE comments(text TEXT)')
            db.execute("INSERT INTO comments VALUES ('private comment')")
            db.commit()
            created = backup.create(self.site, self.archive)
        expected = {'comments': 1, 'users': 1, 'proposals': 0, 'audit': 1}
        self.assertEqual(created['state_records'], expected)
        for result in (backup.restore(self.archive, check=True), backup.restore(self.archive, self.destination)):
            self.assertEqual(result['state_records'], expected)
            for key in ('people', 'families', 'sources'):
                self.assertEqual(result[key], len(tree[key]))
            self.assertNotIn('private comment', json.dumps(result))
