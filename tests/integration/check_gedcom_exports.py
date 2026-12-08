"""Check three upstream fictional exports. Pass the pinned gedcom-samples checkout."""
import sys
from pathlib import Path

from gene_archive.ged_import import decode_gedcom, import_gedcom, parse_gedcom


def check(path):
    records = parse_gedcom(decode_gedcom(path.read_bytes(), []))
    data = import_gedcom(path)
    people = {p["gedcom_id"]: p["id"] for p in data["people"]}
    families = {f["gedcom_id"]: f for f in data["families"]}
    sources = {s["gedcom_id"] for s in data["sources"] if s.get("gedcom_id")}
    assert people.keys() == {r.xref for r in records if r.tag == "INDI"}
    assert families.keys() == {r.xref for r in records if r.tag == "FAM"}
    assert sources == {r.xref for r in records if r.tag == "SOUR"}
    edges = 0
    for rec in records:
        if rec.tag != "FAM":
            continue
        family = families[rec.xref]
        for tag, fields in [("HUSB", ["partners"]), ("WIFE", ["partners"]),
                            ("CHIL", ["children", "adopted_children", "probable_children"])]:
            for node in rec.all(tag):
                if node.pointer in people:
                    assert any(people[node.pointer] in family.get(field, []) for field in fields), (path, rec.xref, node.line)
                    edges += 1
    known = {s["id"] for s in data["sources"]}
    def verify_refs(item):
        if isinstance(item, dict):
            for key, value in item.items():
                if key.endswith("source_ids"):
                    assert set(value) <= known
                else:
                    verify_refs(value)
        elif isinstance(item, list):
            for value in item:
                verify_refs(value)
    verify_refs(data)
    print(path.name, len(people), len(families), edges, len(sources))


if __name__ == "__main__":
    root = Path(sys.argv[1])
    check(root / "basic.ged")
    for title in ("Simpsons+Cartoon+Family+Tree.ged", "Harry+Potter+Family+Tree.ged"):
        check(root / "famous family trees/fictional characters" / title)
