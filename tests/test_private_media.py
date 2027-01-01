"""One private scan may have several references, including in otherwise public records."""
import contextlib
import io
import json
from pathlib import Path
import tempfile
import unittest
from zipfile import ZipFile

from gene_archive import backup, build, cli, publication
from gene_archive.bundle import bundle


class PrivateMedia(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.site = self.root / "archive"
        with contextlib.redirect_stdout(io.StringIO()):
            cli.main(["init", str(self.site), "--lang", "en"])
        self.tree = self.site / "family_tree.json"
        self.data = json.loads(self.tree.read_text())
        self.front = "sources/S1.txt"
        self.back = "sources/private-back.txt"
        for name in (self.front, self.back):
            (self.site / name).write_text("PRIVATE_BYTES")
        self.data["sources"] = [
            {"id": "S1", "title": "Private scan", "kind": "letter", "hidden": True,
             "file": self.front, "back": self.back},
            {"id": "S2", "title": "Public record", "kind": "letter", "file": self.back, "back": self.front},
        ]
        self.data["places"] = [{"name": "Town", "slug": "town", "media": [
            {"file": self.front, "caption": "PRIVATE_CAPTION"}, {"file": self.back}]}]

    def save(self):
        self.tree.write_text(json.dumps(self.data))

    def test_duplicates_removed_before_publication(self):
        self.save()
        archive = self.root / "public.zip"
        bundle(self.site, archive)
        with ZipFile(archive) as output:
            for name in output.namelist():
                body = output.read(name)
                for marker in (self.front, self.back, "PRIVATE_BYTES", "PRIVATE_CAPTION"):
                    self.assertNotIn(marker.encode(), body, name)
            self.assertIn(b"Public record", output.read("data.json"))
        self.assertEqual(self.data, json.loads(self.tree.read_text()))
        self.assertTrue((self.site / self.front).exists())

    def test_living_only_scan_and_independent_gedcom_export(self):
        self.data["sources"][0].pop("hidden")
        self.data["people"][0].update(living=True, identity_source_ids=["S1"])
        self.save()
        export = self.root / "public.ged"
        with contextlib.redirect_stdout(io.StringIO()):
            cli.main(["gedcom", str(self.site), "-o", str(export)])
        self.assertNotIn(self.back, export.read_text())
        self.assertIn("Public record", export.read_text())
        out = build.build(self.site)["out"]
        self.assertFalse((out / self.front).exists())
        self.assertFalse((out / self.back).exists())

    def test_merged_back_is_public_only_with_its_front(self):
        self.data["sources"][0].update(hidden=False, merged_into="S2")
        self.save()
        out = build.build(self.site)["out"]
        self.assertTrue((out / self.front).is_file())
        self.data["sources"][1]["hidden"] = True
        self.save()
        out = build.build(self.site)["out"]
        self.assertFalse((out / self.front).exists())
        self.assertNotIn("S2", (out / "data.json").read_text())

    def test_alias_and_restoration_do_not_reintroduce_the_scan(self):
        alias = "sources/alias.txt"
        (self.site / alias).hardlink_to(self.site / self.front)
        restored = "sources/restored/colour.txt"
        (self.site / restored).parent.mkdir()
        (self.site / restored).write_text("PRIVATE_RESTORATION")
        (self.site / "sources/restored/manifest.json").write_text(json.dumps([
            {"source_id": "S1", "color": restored},
            {"source_id": "S2", "bw": self.front},
        ]))
        self.data["sources"][1].update(file=alias, back=restored)
        self.save()
        out = build.build(self.site)["out"]
        for flags in ([], ["--full"]):
            export = self.root / "archive.ged"
            with contextlib.redirect_stdout(io.StringIO()):
                cli.main(["gedcom", str(self.site), "-o", str(export), *flags])
            self.assertNotIn(alias, export.read_text())
            self.assertNotIn(restored, export.read_text())
        report = publication.preview(self.site)
        self.assertNotIn(alias, {f["path"] for f in report["files"]})
        self.assertFalse((out / alias).exists())
        self.assertFalse((out / restored).exists())
        self.assertEqual(json.loads((out / "data.json").read_text())["restored"], [])

    def test_restore_cannot_turn_a_private_hard_link_into_a_public_copy(self):
        alias = "sources/alias.txt"
        (self.site / alias).hardlink_to(self.site / self.front)
        # A different document with the same byte count must remain available.
        public = "sources/safe.txt"
        (self.site / public).write_text("VISIBLE_BYTES")
        self.data["sources"][1].update(file=alias, back=public)
        self.save()
        archive = self.root / "backup.tar.gz"
        restored = self.root / "restored"
        backup.create(self.site, archive)
        backup.restore(archive, restored)
        self.assertFalse((restored / alias).samefile(restored / self.front))
        self.assertEqual((restored / alias).read_text(), "PRIVATE_BYTES")
        out = restored / "_site"
        self.assertEqual((out / public).read_text(), "VISIBLE_BYTES")
        self.assertFalse((out / alias).exists())
        self.assertNotIn(alias, (out / "data.json").read_text())
        self.assertNotIn(alias, (out / "family_tree.ged").read_text())

    def test_public_card_cannot_publish_its_own_restoration_of_private_scan(self):
        restored = "sources/restored/independent.txt"
        (self.site / restored).parent.mkdir()
        (self.site / restored).write_text("PRIVATE_RESTORATION")
        (self.site / "sources/restored/manifest.json").write_text(json.dumps([
            {"source_id": "S2", "color": restored},
        ]))
        self.data["sources"][1].update(file=self.front)
        self.data["places"][0]["media"].append({"file": restored})
        self.save()
        out = build.build(self.site)["out"]
        self.assertFalse((out / restored).exists())
        self.assertNotIn(restored, (out / "data.json").read_text())

    def test_private_scan_in_autocopied_folder_blocks_publication(self):
        (self.site / "img").mkdir()
        (self.site / "img/private.txt").write_text("PRIVATE_BYTES")
        self.data["sources"][0]["file"] = "img/private.txt"
        self.save()
        with self.assertRaisesRegex(build.BuildError, "S1"):
            build.build(self.site)
        report = publication.preview(self.site)
        self.assertNotIn("img/private.txt", {f["path"] for f in report["files"]})

    def test_manual_link_blocks_build_and_preserves_previous_site(self):
        self.save()
        out = build.build(self.site)["out"]
        original = (out / "data.json").read_bytes()
        (self.site / "content/story.html").write_text(f'<img src="{self.back}">')
        with self.assertRaisesRegex(build.BuildError, "S1"):
            build.build(self.site)
        self.assertEqual(original, (out / "data.json").read_bytes())
        report = publication.preview(self.site)
        self.assertTrue(any("S1" in w for w in report["warnings"]))
        self.assertNotIn(self.back, {f["path"] for f in report["files"]})
