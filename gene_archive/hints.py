"""Research hints: what is missing or looks wrong in the data — a to-do list for the next search.

Not errors (`gene validate` finds those): the data is valid, but a person has no dates, a date
has no document, a mother is 61 at a birth, a document is not referenced by anyone…

    gene hints <folder> [--json]          and the "Checks" tab of the online editor

Each hint is {"code", "kind", "id", "params"}; texts for people are in HINTS (ru/en) here and
in the editor's dictionary. `estimate_birth` suggests a birth date for a person without one
(params: date — a GEDCOM date to write with status "estimated", basis, year — what it rests on).
"""
import collections
import re
import unicodedata

from .ged_import import convert_date

SRC_IN_TEXT = re.compile(r"\bS\d+\b")
# order = importance: impossible facts first, then gaps
CODES = ("born_after_mother_death", "born_after_father_death", "parent_young", "parent_old", "married_young",
         "long_life", "possible_duplicate", "unconnected", "no_documents", "event_no_source", "no_dates", "estimate_birth",
         "family_no_source", "no_sex", "unused_source", "place_no_coords")
HINTS = {   # code → (English, Russian) with {name}, {other}, {age}, {event}
    "born_after_mother_death": ("{name} was born after the death of the mother, {other}", "{name} родился(ась) после смерти матери — {other}"),
    "born_after_father_death": ("{name} was born more than a year after the death of the father, {other}", "{name} родился(ась) больше чем через год после смерти отца — {other}"),
    "parent_young": ("{other} was {age} at the birth of {name}", "{other} — {age} лет при рождении ребёнка: {name}"),
    "parent_old": ("{other} was {age} at the birth of {name}", "{other} — {age} лет при рождении ребёнка: {name}"),
    "married_young": ("{name} married at {age}", "{name}: брак в {age} лет"),
    "long_life": ("{name} lived {age} years — check the dates", "{name}: прожил(а) {age} лет — проверьте даты"),
    "possible_duplicate": ("Possible duplicate of {other_id} — {name} and {other} ({dates})",
                           "Возможный дубль {other_id} — {name} и {other} ({dates})"),
    "unconnected": ("{name} is not connected to the tree", "{name} не связан(а) с древом"),
    "no_documents": ("{name}: not a single document", "{name}: нет ни одного документа"),
    "event_no_source": ("{name}: {event} date without a document", "{name}: дата события «{event}» без документа"),
    "no_dates": ("{name}: no dates of birth or death", "{name}: нет дат рождения и смерти"),
    "family_no_source": ("{name}: the family has no document", "{name}: у семьи нет документа"),
    "no_sex": ("{name}: sex not set", "{name}: не указан пол"),
    "unused_source": ("{name}: nobody refers to this document", "{name}: на документ никто не ссылается"),
    "place_no_coords": ("{name}: no coordinates for the map", "{name}: нет координат для карты"),
    "estimate_birth": ("{name}: no birth date — estimate {date}: {note}", "{name}: нет даты рождения — оценка {date}: {note}"),
}
EVENTS = {"birth": ("birth", "рождение"), "death": ("death", "смерть"), "marriage": ("marriage", "брак")}
# estimate_birth: how the estimate was made → the note to write next to it (English, Russian)
BASIS = {
    "child": ("estimate from the birth year of the eldest child ({year}) minus 27", "оценка по году рождения старшего ребёнка ({year}) минус 27 лет"),
    "spouse": ("estimate from the spouse's birth year ({year}), ±8 years", "оценка по году рождения супруга ({year}), ±8 лет"),
    "siblings": ("estimate from the birth years of brothers and sisters ({year}), ±8 years", "оценка по годам рождения братьев и сестёр ({year}), ±8 лет"),
    "parents": ("estimate from the parents' birth years ({year}): 18 to 45 years later", "оценка по годам рождения родителей ({year}): через 18–45 лет"),
}
LIVING_AFTER = 1935   # an estimate later than this would make the person one of the living: no suggestion


def estimate_birth(pid, people, fams, parents):
    """A suggested birth date for a person without one, from the closest relatives with known years:
    the eldest child (−27), the spouse (±8), brothers and sisters (±8), the parents (+18…+45).
    Returns (gedcom date, basis, years used) or None."""
    yr = lambda x: year(people[x].get("birth"), True) if x in people else None   # noqa: E731
    kids = [c for f in fams if pid in f.get("partners", []) for c in f.get("children", [])
            if c not in f.get("probable_children", [])]
    ys = sorted(y for y in map(yr, kids) if y)
    if ys:
        return f"ABT {ys[0] - 27}", "child", str(ys[0])
    ys = sorted({y for f in fams if pid in f.get("partners", []) for x in f["partners"] if x != pid for y in [yr(x)] if y})
    if ys:
        return f"BET {ys[0] - 8} AND {ys[0] + 8}", "spouse", str(ys[0])
    own = [f for f in parents.get(pid, []) if pid in f.get("children", []) and pid not in f.get("probable_children", [])]
    ys = sorted(y for f in own for x in f.get("children", []) if x != pid and x not in f.get("probable_children", []) for y in [yr(x)] if y)
    if ys:
        return f"BET {ys[0] - 8} AND {ys[-1] + 8}", "siblings", f"{ys[0]}–{ys[-1]}" if ys[0] != ys[-1] else str(ys[0])
    ys = sorted(y for f in own for x in f.get("partners", []) for y in [yr(x)] if y)
    if ys and ys[-1] + 18 <= ys[0] + 45:
        return f"BET {ys[-1] + 18} AND {ys[0] + 45}", "parents", ", ".join(map(str, ys))
    return None


def year(ev, exact=False):
    """The year of an event; with exact=True only for dates that are not 'before/after/between'."""
    d = str((ev or {}).get("date") or "")
    if exact and d.startswith(("BEF", "AFT", "BET", "FROM")):
        return None
    m = re.search(r"\d{4}", d)
    return int(m[0]) if m else None


def _refs(obj, out):
    """Every S## mentioned anywhere in obj (lists of ids and texts)."""
    if isinstance(obj, dict):
        for v in obj.values():
            _refs(v, out)
    elif isinstance(obj, list):
        for v in obj:
            _refs(v, out)
    elif isinstance(obj, str):
        out.update(SRC_IN_TEXT.findall(obj))


def _name_key(value):
    value = unicodedata.normalize("NFC", value or "").casefold().replace("ё", "е")
    value = " ".join(value.split())
    if value in ("unknown", "неизвестно", "неизвестный", "неизвестная", "nn") or sum(c.isalpha() for c in value) < 2:
        return ""
    return value


def _recorded_date(event):
    if not event or event.get("status") in ("estimated", "probable", "calculated_from_age", "uncertain_family_report"):
        return None
    date = convert_date(str(event.get("date") or ""))
    return date if date and date[0].isdigit() else None


def _duplicate_pairs(people):
    """Compare each candidate with one representative, even for many repeated imports."""
    groups = collections.defaultdict(lambda: collections.defaultdict(list))
    for pid, person in people.items():
        if person.get("placeholder") or person.get("research_status") == "unlinked_candidate":
            continue
        given = _name_key(person.get("given_names"))
        surname = _name_key(person.get("surname"))
        if not given or not surname:
            continue
        birth = person.get("birth") or {}
        death = person.get("death") or {}
        born, died = _recorded_date(birth), _recorded_date(death)
        if not born or (death.get("date") and not died):
            continue
        if len(born) < 10 and not died:
            continue
        key = (born, given, surname, person.get("sex", "U"), person.get("living") is True,
               birth.get("style"), death.get("style"))
        groups[key][died].append(pid)

    for (born, *_), by_death in groups.items():
        # If death is omitted, compare with dated records only when they agree.
        if None in by_death and len(by_death) == 2:
            first, second = by_death.values()
            yield first[0], second[0], born
        for died, ids in by_death.items():
            dates = f"{born} – {died}" if died else born
            for other in ids[1:]:
                yield ids[0], other, dates


def hints(data):
    people = {p["id"]: p for p in data.get("people", [])}
    fams = data.get("families", [])
    out = []

    def add(code, kind, rid, **params):
        out.append({"code": code, "kind": kind, "id": rid, "params": params})

    name = lambda pid: people[pid].get("display_name") or pid   # noqa: E731
    for pid, other, dates in _duplicate_pairs(people):
        add("possible_duplicate", "people", pid, name=name(pid), other_id=other, other=name(other), dates=dates)
    parents = collections.defaultdict(list)
    partners_of = collections.defaultdict(list)
    for f in fams:
        for partner in f.get("partners", []):
            partners_of[partner].append(f)
        for c in f.get("children", []) + f.get("adopted_children", []):
            parents[c].append(f)

    for pid, p in people.items():
        if p.get("placeholder"):
            continue
        b, d = year(p.get("birth"), True), year(p.get("death"), True)
        if not (p.get("birth") or {}).get("date") and not (p.get("death") or {}).get("date"):
            add("no_dates", "people", pid, name=name(pid))
        if not any((e or {}).get("date") for e in [p.get("birth")] + list(p.get("birth_alternatives") or [])) \
                and p.get("living") is not True and p.get("research_status") != "unlinked_candidate":
            est = estimate_birth(pid, people, partners_of[pid], parents)
            nums = [int(x) for x in re.findall(r"\d{4}", est[0])] if est else []
            if est and sum(nums) / len(nums) <= LIVING_AFTER:
                add("estimate_birth", "people", pid, name=name(pid), date=est[0], basis=est[1], year=est[2])
        if p.get("sex") not in ("M", "F"):
            add("no_sex", "people", pid, name=name(pid))
        refs = set()
        _refs({k: v for k, v in p.items() if k != "id"}, refs)
        if not refs:
            add("no_documents", "people", pid, name=name(pid))
        else:
            for ev in ("birth", "death"):
                e = p.get(ev) or {}
                if e.get("date") and not e.get("source_ids"):
                    add("event_no_source", "people", pid, name=name(pid), event=ev)
        if b and d and d - b > 105:
            add("long_life", "people", pid, name=name(pid), age=d - b)
        for f in parents.get(pid, []):
            if pid in f.get("adopted_children", []):
                continue
            for par in f.get("partners", []):
                q = people.get(par)
                if not q or not b:
                    continue
                qb, qd = year(q.get("birth"), True), year(q.get("death"), True)
                if qd and q.get("sex") == "F" and b > qd:
                    add("born_after_mother_death", "people", pid, name=name(pid), other=name(par))
                if qd and q.get("sex") == "M" and b > qd + 1:
                    add("born_after_father_death", "people", pid, name=name(pid), other=name(par))
                if qb:
                    age = b - qb
                    if age < 14:
                        add("parent_young", "people", par, name=name(pid), other=name(par), age=age)
                    elif age > (55 if q.get("sex") == "F" else 75):
                        add("parent_old", "people", par, name=name(pid), other=name(par), age=age)

    for f in fams:
        partners = [x for x in f.get("partners", []) if x in people]
        m = year(f.get("marriage"), True)
        for x in partners:
            xb = year(people[x].get("birth"), True)
            if m and xb and m - xb < 15:
                add("married_young", "people", x, name=name(x), age=m - xb)
        if (partners or f.get("children")) and not f.get("source_ids") and not (f.get("marriage") or {}).get("source_ids"):
            title = " + ".join(name(x) for x in partners) or f["id"]
            add("family_no_source", "families", f["id"], name=title)

    # people the root cannot reach through families
    root = data.get("root_person_id")
    if root in people:
        seen, todo = {root}, [root]
        links = collections.defaultdict(set)
        for f in fams:
            group = f.get("partners", []) + f.get("children", []) + f.get("adopted_children", [])
            # A star preserves reachability without a quadratic clique of siblings.
            for x in group[1:]:
                links[group[0]].add(x)
                links[x].add(group[0])
        while todo:
            for y in links[todo.pop()]:
                if y not in seen:
                    seen.add(y)
                    todo.append(y)
        for pid, p in people.items():
            if pid not in seen and not p.get("placeholder") and p.get("research_status") != "unlinked_candidate":
                add("unconnected", "people", pid, name=name(pid))

    used = set()
    _refs({k: v for k, v in data.items() if k not in ("sources", "corrections", "research_log")}, used)
    for s in data.get("sources", []):
        _refs([s.get("scope"), s.get("merged_into")], used)
    for s in data.get("sources", []):
        if s["id"] not in used and not s.get("hidden") and not s.get("merged_into"):
            add("unused_source", "sources", s["id"], name=s.get("title") or s["id"])
    for pl in data.get("places", []):
        if "lat" not in pl:
            add("place_no_coords", "places", pl.get("slug"), name=pl.get("name") or pl.get("slug"))

    rank = {c: i for i, c in enumerate(CODES)}
    out.sort(key=lambda h: rank[h["code"]])
    return out


def text(h, lang="en"):
    en, ru = HINTS[h["code"]]
    params = dict(h["params"])
    if "event" in params:
        params["event"] = EVENTS[params["event"]][1 if lang == "ru" else 0]
    if "basis" in params:
        params["note"] = note(h, lang)
    return (ru if lang == "ru" else en).format(**params)


def note(h, lang="en"):
    """For estimate_birth: the explanation to write into the date's note."""
    en, ru = BASIS[h["params"]["basis"]]
    return (ru if lang == "ru" else en).format(**h["params"])
