import json
import shutil
import tempfile
import unittest
from pathlib import Path
from zipfile import ZipFile

from gene_archive.bundle import BuildError, bundle


class BundleTest(unittest.TestCase):
    def test_public_site_and_excluded_file(self):
        with tempfile.TemporaryDirectory() as work:
            folder = Path(work) / 'example'
            shutil.copytree(Path(__file__).resolve().parents[1] / 'example', folder)
            (folder / 'personal.txt').write_text('private')
            data_file = folder / 'family_tree.json'
            data = json.loads(data_file.read_text())
            rel = 'sources/unlisted.txt'
            (folder / rel).write_text('private document')
            data['sources'].append({'id': 'S9999', 'title': 'Hidden', 'kind': 'family_document',
                                    'hidden': True, 'file': rel})
            data_file.write_text(json.dumps(data))
            out = Path(work) / 'site.zip'
            bundle(folder, out, 'https://example.net/family/')
            with ZipFile(out) as archive:
                files = set(archive.namelist())
                self.assertTrue({'index.html', 'data.json', 'uk/index.html', 'family_tree.ged'} <= files)
                self.assertFalse({'family_tree.json', 'site.json', 'personal.txt', rel} & files)
                self.assertIn(b'https://example.net/family/', archive.read('sitemap.xml'))
            with self.assertRaises(BuildError):
                bundle(folder, out)
            with (folder / 'content/story.html').open('a') as f:
                f.write(f'<a href="{rel}">Document</a>')
            blocked = Path(work) / 'blocked.zip'
            with self.assertRaisesRegex(BuildError, 'S9999'):
                bundle(folder, blocked)
            self.assertFalse(blocked.exists())
