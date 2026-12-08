"""Pack a freshly built public site for static hosting."""
import json
import os
import tempfile
import zipfile
from pathlib import Path

from . import locking
from .build import BuildError, build, load_site
from .messages import m


def bundle(folder, destination, base_url=None):
    folder = Path(folder).resolve()
    destination = Path(destination).absolute()
    if destination.suffix.lower() != '.zip':
        raise BuildError(m('Choose a .zip output file', 'Укажите выходной файл .zip'))
    if destination.parent.resolve().is_relative_to(folder) and destination.parent.resolve() != folder:
        raise BuildError(m('Save the ZIP in the project root or outside the project',
                           'Сохраните ZIP в корне проекта или вне проекта'))
    if os.path.lexists(destination):
        raise BuildError(m(f'Output already exists: {destination}', f'Файл уже существует: {destination}'))
    if not (folder / 'family_tree.json').is_file():
        load_site(folder)
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as work:
        site = Path(work) / 'public'
        with locking.site_lock(folder):
            _, raw = load_site(folder)
            build(folder, site, base_url)
            published = json.loads((site / 'data.json').read_text(encoding='utf-8'))
            public_ids = {source['id'] for source in published['sources']}
            for source in raw['sources']:
                if source['id'] in public_ids or (source.get('merged_into') and not source.get('hidden')):
                    continue
                for field in ('file', 'back'):
                    rel = source.get(field)
                    if rel and (site / rel).is_file():
                        raise BuildError(m(f"Excluded document {source['id']} still appears in the site: {rel}",
                                           f"Файл исключённого документа {source['id']} остался в сборке: {rel}"))
        with locking.output_lock(destination):
            if os.path.lexists(destination):
                raise BuildError(m(f'Output already exists: {destination}', f'Файл уже существует: {destination}'))
            with tempfile.TemporaryDirectory(dir=destination.parent) as stage:
                archive = Path(stage) / 'site.zip'
                with zipfile.ZipFile(archive, 'w', compression=zipfile.ZIP_DEFLATED,
                                     strict_timestamps=False) as package:
                    for path in sorted(site.rglob('*')):
                        rel = path.relative_to(site).as_posix()
                        if path.is_file() and rel != '.gene-archive-output':
                            package.write(path, rel)
                os.replace(archive, destination)
    return destination
