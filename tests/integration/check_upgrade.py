"""Rehearse a 0.9.0 backup and a current restore on two disposable sites."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import tempfile

from gene_archive import backup
from gene_archive.editor import Accounts


def check(old, folder, archive, dest):
    env = dict(os.environ, PYTHONPATH=str(old))
    state = folder / '.gene-state'
    state.mkdir(exist_ok=True)
    with sqlite3.connect(state / 'comments.db') as db:
        db.execute('CREATE TABLE comments(id INTEGER PRIMARY KEY, text TEXT)')
        db.execute('INSERT INTO comments VALUES(1, ?)', ('Fictional comment',))
    subprocess.run([sys.executable, '-m', 'gene_archive.cli', 'backup', str(folder), '-o', str(archive)],
                   cwd=old, env=env, check=True)
    backup.restore(archive, check=True)
    backup.restore(archive, dest)
    assert json.loads((folder / 'family_tree.json').read_text()) == json.loads((dest / 'family_tree.json').read_text())
    for file in (folder / 'sources').rglob('*'):
        if file.is_file():
            assert hashlib.sha256(file.read_bytes()).digest() == hashlib.sha256((dest / file.relative_to(folder)).read_bytes()).digest()
    with sqlite3.connect(dest / '.gene-state/comments.db') as db:
        assert db.execute('SELECT id,text FROM comments').fetchall() == [(1, 'Fictional comment')]
    Accounts(dest / '.gene-state')
    assert (dest / '_site/index.html').is_file()


if __name__ == '__main__':
    old = Path(sys.argv[1]).resolve()
    repo = Path(__file__).resolve().parents[2]
    with tempfile.TemporaryDirectory() as work:
        root = Path(work)
        for name in ('example', 'imported'):
            folder = root / name
            if name == 'example':
                shutil.copytree(old / 'example', folder)
            else:
                subprocess.run([sys.executable, '-m', 'gene_archive.cli', 'import',
                                str(repo / 'tests/fixtures/gedcom/remarriage.ged'), str(folder)],
                               env=dict(os.environ, PYTHONPATH=str(old)), cwd=old, check=True)
                for page in (12, 13):
                    shutil.copyfile(old / 'example/sources/harper-wedding-1884.jpg', folder / f'sources/page-{page}.jpg')
            check(old, folder, root / (name + '.tar.gz'), root / (name + '-restored'))
            print(name, 'restored')
