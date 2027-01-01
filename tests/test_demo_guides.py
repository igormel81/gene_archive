"""The GitHub Pages guide is an addition to the demo, never a build default."""
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET

from gene_archive import build


ROOT = Path(__file__).resolve().parents[1]
GUIDES = ROOT / "example" / "build_guides.py"
LANGUAGES = "ru uk be uz kk ka az lt ro lv ky tg hy tk et en es fr zh pt".split()


class DemoGuides(unittest.TestCase):
    def test_demo_guides(self):
        with tempfile.TemporaryDirectory() as work:
            folder = Path(work) / "example"
            shutil.copytree(ROOT / "example", folder, ignore=shutil.ignore_patterns("_site*", ".cache", ".gene-state"))
            site = build.build(folder)["out"]
            self.assertFalse((site / "guides").exists())
            self.assertNotIn("igoruan.ru/gene/", (site / "index.html").read_text())
            self.assertFalse((site / "build_guides.py").exists())
            original = (site / "data.json").read_bytes()
            sitemap = site / "sitemap.xml"
            before = {item.text for item in ET.parse(sitemap).findall(".//{*}loc")}
            base = "https://example.org/family/"
            for _ in range(2):
                subprocess.run([sys.executable, str(GUIDES), str(site)], check=True)
            self.assertEqual(original, (site / "data.json").read_bytes())
            locations = [item.text for item in ET.parse(sitemap).findall(".//{*}loc")]
            self.assertEqual(len(locations), len(before) + 20)
            self.assertTrue(before.issubset(locations))
            for lang in LANGUAGES:
                with self.subTest(lang=lang):
                    page = (site / "guides" / lang / "index.html").read_text(encoding="utf-8")
                    url = f"{base}guides/{lang}/"
                    self.assertIn(url, locations)
                    self.assertIn(f'<html lang="{lang}">', page)
                    self.assertIn(f'<link rel="canonical" href="{url}">', page)
                    self.assertIn('<meta name="description"', page)
                    self.assertIn('href="https://igoruan.ru/gene/"', page)
                    self.assertIn('href="https://github.com/igormel81/gene_archive"', page)
                    self.assertIn('href="https://github.com/igormel81/genealogy-mcp"', page)
                    self.assertIn('genealogy-mcp/blob/main/docs/field-notes.md', page)
                    self.assertIn('Română (Republica Moldova)', page)
                    self.assertIn(f'hreflang="x-default" href="{base}guides/en/"', page)
                    for other in LANGUAGES:
                        self.assertIn(f'hreflang="{other}" href="{base}guides/{other}/"', page)
                    demo = lang + "/" if lang in ("ru", "uk", "ro", "es", "fr") else ""
                    self.assertIn(f'class="demo" href="../../{demo}"', page)
                    if demo or lang == "en":
                        menu = (site / demo / "index.html").read_text(encoding="utf-8")
                        self.assertEqual(menu.count(f'guides/{lang}/"'), 1)
