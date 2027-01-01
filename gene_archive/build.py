"""`gene build <site>`: family_tree.json + site.json + sources/ + content/ → a static site.

The result (default <site>/_site) can be published on any static hosting (GitHub Pages,
Netlify, an nginx folder) or served together with comments by `gene serve`.
"""
import hashlib
import html
import json
import re
import shutil
import subprocess
import tempfile
from html.parser import HTMLParser
from pathlib import Path

from . import config, discovery, ged_export, localize, privacy, stats, locking
from .backup import _digest
from .messages import m
from .validate import validate

ENGINE = Path(__file__).resolve().parent / "engine"


class BuildError(Exception):
    pass


def sha(data, n=10):
    return hashlib.sha1(data if isinstance(data, bytes) else data.encode()).hexdigest()[:n]


# --- images -------------------------------------------------------------------------------------
def make_thumb(src, dest, size, cache, transpose=True, **save):
    """A JPEG preview; cached in <site>/.cache/thumbs by file content, so only new photos are resized.
    Without Pillow the original file is used as its own preview."""
    try:
        from PIL import Image, ImageOps
    except ImportError:
        shutil.copy2(src, dest.with_suffix(Path(src).suffix))
        return dest.with_suffix(Path(src).suffix)
    cache.mkdir(parents=True, exist_ok=True)
    key = sha(Path(src).read_bytes() + repr((size, transpose, sorted(save.items()))).encode(), 20)
    out = cache / (key + ".jpg")
    if not out.exists():
        with Image.open(src) as im:
            if transpose:
                im = ImageOps.exif_transpose(im)
            im = im.convert("RGB")
            im.thumbnail((size, size))
            tmp = out.with_suffix(".tmp")
            im.save(tmp, "JPEG", **save)
            tmp.replace(out)
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(out, dest)
    return dest


def pdf_preview(pdf, page, cache):
    """An image of one PDF page (needs pdftoppm from poppler-utils); None when unavailable."""
    cache.mkdir(parents=True, exist_ok=True)
    key = sha(Path(pdf).read_bytes(), 16) + f"-p{page}"
    out = cache / (key + ".jpg")
    if not out.exists():
        try:
            subprocess.run(["pdftoppm", "-f", str(page), "-l", str(page), "-singlefile", "-jpeg", "-jpegopt", "quality=85",
                            "-scale-to", "900", str(pdf), str(cache / key)], check=True, capture_output=True)
        except (OSError, subprocess.CalledProcessError):
            return None
    return out


# --- story place tags -----------------------------------------------------------------------------
def tag_story_places(text, patterns):
    """Marks story blocks with the numbers of the places they mention: data-pl="0,3".

    Translated editions keep these marks, so the "By place" filter works in every language."""
    if not patterns:
        return text
    places = [re.compile(rx, re.I) for _, rx in patterns]
    line_start = [0]
    for ln in text.split("\n"):
        line_start.append(line_start[-1] + len(ln) + 1)

    class Blocks(HTMLParser):
        def __init__(self):
            super().__init__(convert_charrefs=True)
            self.stack, self.open, self.found = [], None, []

        def handle_starttag(self, tag, attrs):
            parent = self.stack[-1] if self.stack else None
            grand = self.stack[-2] if len(self.stack) > 1 else None
            if tag in ("br", "img", "hr", "meta", "link", "input", "source", "wbr"):
                return
            is_block = self.open is None and (
                (tag in ("p", "figure") and parent and parent[0] == "section") or
                (tag == "li" and parent and parent[0] == "ul" and grand and grand[0] == "section"))
            self.stack.append((tag, dict(attrs)))
            if is_block:
                line, col = self.getpos()
                self.open = {"depth": len(self.stack), "at": line_start[line - 1] + col, "tag": tag, "text": []}

        def handle_endtag(self, tag):
            while self.stack:
                t, _ = self.stack.pop()
                if self.open and len(self.stack) < self.open["depth"]:
                    self.found.append(self.open); self.open = None
                if t == tag:
                    break

        def handle_data(self, data):
            if self.open:
                self.open["text"].append(data)

    parser = Blocks()
    parser.feed(text)
    parser.close()
    for b in sorted(parser.found, key=lambda b: -b["at"]):
        hits = [str(i) for i, rx in enumerate(places) if rx.search("".join(b["text"]))]
        if hits:
            pos = b["at"] + 1 + len(b["tag"])
            text = text[:pos] + ' data-pl="' + ",".join(hits) + '"' + text[pos:]
    return text


# --- template -----------------------------------------------------------------------------------
def fill_index(template, cfg, has_story, has_news, has_help, has_places=False):
    esc = lambda s: html.escape(str(s), quote=True)
    contact = ""
    c = cfg.get("contact") or {}
    if c.get("email"):
        label = c.get("label") or "Написать нам"
        contact = (f'\n    <a class="mail-link" href="mailto:{esc(c["email"])}" title="{esc(label)}" aria-label="{esc(label)}">'
                   '<svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="1.8" '
                   'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="3" y="5.5" width="18" height="13" rx="2">'
                   '</rect><path d="m3.5 7 8.5 6 8.5-6"></path></svg></a>')
    more = []
    if has_news:
        more.append('<a href="news.html">Что нового</a>')
    if has_help:
        more.append('<a href="help.html">Как пользоваться</a>')
    more.append('<a href="#/stats" data-view-link="stats">Архив в цифрах</a>')
    more.append('<a href="people/">Указатель людей</a>')
    if has_places:
        more.append('<a href="places/">Указатель мест</a>')
    for link in cfg.get("links") or []:
        more.append(f'<a href="{esc(link["href"])}">{esc(link["label"])}</a>')
    if c.get("email"):
        more.append(f'<a class="more-mail" href="mailto:{esc(c["email"])}">{esc(c.get("label") or "Написать нам")}<small>{esc(c["email"])}</small></a>')
    more.append('<a class="more-engine" href="https://github.com/igormel81/gene_archive" rel="noopener">gene-archive</a>')
    prefetch = ("<!--gene:root-->\nwindow.genePrefetch = { data: fetch('data.json', { credentials: 'same-origin' })"
                + (", comments: fetch(window.GENE_ROOT + 'api/comments', { credentials: 'same-origin' })" if cfg["comments"] else "")
                + " };")
    values = {
        "lang": "ru", "title": esc(cfg["title"]), "description": esc(cfg["description"]), "brand": esc(cfg["short_title"]),
        "prefetch": prefetch, "contact": contact, "more_links": "\n        ".join(more),
        "news_tab": '\n    <a role="tab" class="tab tab-news" href="news.html">Что нового</a>' if has_news else "",
        "story_tab": '<button role="tab" data-view="story">История</button>' if has_story else "",
        "scripts": '<!--gene:scripts-->\n<script src="vendor/leaflet/leaflet.js"></script>',
    }
    out = re.sub(r"\{\{(\w+)\}\}", lambda mm: values[mm[1]], template)
    if cfg.get("head_html"):
        out = out.replace("</head>", cfg["head_html"] + "\n</head>", 1)
    return out


# --- main ---------------------------------------------------------------------------------------
def load_site(site_dir):
    site_dir = Path(site_dir)
    tree = site_dir / "family_tree.json"
    if not tree.exists():
        raise BuildError(m(f"{tree} not found (start with `gene init` or `gene import tree.ged`)",
                           f"нет файла {tree} (начните с `gene init` или `gene import tree.ged`)"))
    cfg = config.load(site_dir)
    data = json.loads(tree.read_text(encoding="utf-8"))
    for p in data.get("people", []):
        if "relation" not in p and "relation_to_igor" in p:   # older name of the field
            p["relation"] = p.pop("relation_to_igor")
    return cfg, data


def public_data(cfg, raw):
    """Data as published: hidden documents removed, living people reduced to their names."""
    data = privacy.without_hidden(raw)
    root = cfg["root_person"] or data["root_person_id"]
    living = set()
    if cfg["privacy"].get("hide_living", True):
        living = privacy.living_people(data, root, int(cfg["privacy"].get("living_years", 100)))
        data = privacy.redact(data, living)
        data = privacy.public_journals(data, living)
        if living:
            data = privacy.filter_media(data, privacy.private_files(raw, data).get)
    return data, living


def resource_matches(res, source):
    """Was this document found in this archive or database: listed by number, its url on the
    resource's site, or of a kind the resource stands for (the family's own papers)."""
    if source["id"] in res.get("source_ids", []) or source.get("kind") in res.get("kinds", []):
        return True
    url = re.sub(r"^https?://(www\.)?", "", source.get("url") or "")
    host = url.split("/")[0]
    return any(url.startswith(d) or ("/" not in d and host.endswith("." + d)) for d in res.get("domains", []))


def research_resources(data, sources):
    """Archive → Sources: the archives and databases searched, with the documents found there and the
    research-log entries about them. The matching rules (domains, kinds, log_match) stay in the build."""
    log = data.get("research_log", [])
    out = []
    for r in data.get("research_resources", []):
        pat = re.compile(r["log_match"], re.I) if r.get("log_match") else None
        out.append({
            "id": r["id"], "section": r.get("section", ""), "name": r["name"], "url": r.get("url", ""),
            "about": r.get("about", ""), "found": r.get("found", ""),
            "source_ids": sorted({s["id"] for s in sources if resource_matches(r, s)}, key=lambda x: int(x[1:])),
            "log": [n for n, e in enumerate(log) if pat and pat.search(" ".join(str(e.get(k) or "") for k in ("action", "result", "scope")))],
        })
    return out


class PublicationMedia:
    """Keep private scans private across aliases, file copies and backup restores."""

    def __init__(self, site_dir, raw, data, warnings=None, preview_source=None):
        self.site_dir = site_dir
        self.warnings = warnings
        self.preview_source = preview_source
        # The temporary snapshot copies hard links as separate files. Compare
        # their identities in the original folder while its lock is held.
        self.original = preview_source or site_dir
        manifest = site_dir / "sources" / "restored" / "manifest.json"
        self.restorations = json.loads(manifest.read_text(encoding="utf-8")) if manifest.exists() else []
        self.files = {}
        self.identities = {}
        self.by_size = {}
        self.private_hashes = {}
        self.digests = {}
        for rel, sid in privacy.private_files(raw, data, self.restorations).items():
            self._protect(rel, sid)
        if self.files:
            self._protect_restorations(raw)
        self.data = privacy.filter_media(data, self.excluded) if self.files else data

    def _protect(self, rel, sid):
        self.files[rel] = sid
        path = self.original / rel
        if not path.is_file():
            return
        stat = path.stat()
        key = (stat.st_dev, stat.st_ino)
        if stat.st_size and key not in self.identities:
            self.by_size.setdefault(stat.st_size, []).append((path, key, sid))
        self.identities[key] = sid

    def _protect_restorations(self, raw):
        # A second card for a private scan can have its own restored files.
        originals = {s["id"]: s["file"] for s in raw["sources"] if s.get("file")}
        pending = [r for r in self.restorations if r.get("source_id") in originals]
        while pending:
            remaining = []
            for entry in pending:
                sid = self.excluded(originals[entry["source_id"]])
                if not sid:
                    remaining.append(entry)
                    continue
                for field in ("bw", "color"):
                    if entry.get(field):
                        self._protect(entry[field], sid)
            if len(remaining) == len(pending):
                break
            pending = remaining  # another card may use a newly excluded restoration

    def _digest(self, path, key):
        if key not in self.digests:
            self.digests[key] = _digest(path)
        return self.digests[key]

    def excluded(self, rel):
        if rel in self.files:
            return self.files[rel]
        path = self.original / rel
        if not self.identities or not path.is_file():
            return None
        stat = path.stat()
        key = (stat.st_dev, stat.st_ino)
        if key in self.identities:
            return self.identities[key]

        # A restore can turn hard links into independent files. Hash only
        # nonempty files with a size match, once per physical file per build.
        pending = self.by_size.get(stat.st_size)
        if pending is None:
            return None
        for other, identity, sid in pending:
            self.private_hashes[self._digest(other, identity)] = sid
        pending.clear()
        return self.private_hashes.get(self._digest(path, key))

    def manual_link(self, rel):
        # Keep custom content intact. A preview can list the conflicts for the owner.
        sid = self.excluded(rel)
        if not sid:
            return True
        message = m(f"Publication blocked: content/media links to private document {sid}: {rel}",
                    f"Публикация остановлена: в content/media есть ссылка на закрытый документ {sid}: {rel}")
        if self.preview_source is None:
            raise BuildError(message)
        self.warnings.append(message)
        return False

    def ignore(self, folder, names):
        prefix = Path(folder).relative_to(self.site_dir)
        return [name for name in names if not self.manual_link((prefix / name).as_posix())]


def build(site_dir, out=None, base_url=None, *, _preview_source=None):
    site_dir = Path(site_dir).resolve()
    out = Path(out).resolve() if out else site_dir / "_site"
    if site_dir == out or site_dir.is_relative_to(out) or out.is_file():
        raise BuildError("Output must not replace the source folder, its ancestors or an input file")
    reserved = ('sources', 'content', 'translations', 'assets', 'img', 'geo', 'web', '.git', '.gene-state', '.cache')
    if any(out.is_relative_to(site_dir / name) for name in reserved):
        raise BuildError("Output overlaps an input/resource directory")
    if not (site_dir / "family_tree.json").is_file():
        load_site(site_dir)
    with locking.site_lock(site_dir), locking.output_lock(out):
        cfg, raw = load_site(site_dir)
        paths = [site_dir / str(s[k]) for s in raw.get('sources', []) for k in ('file', 'back') if s.get(k)]
        if any(p.resolve().is_relative_to(out) for p in paths):
            raise BuildError("Output contains an input document")
        if (out / 'family_tree.json').exists() or (out / 'site.json').exists():
            raise BuildError('Output contains source archive files')
        if out.is_dir() and any(out.iterdir()) and not ((out / '.gene-archive-output').is_file() or
                ((out / 'data.json').is_file() and (out / 'app.js').is_file())):
            raise BuildError('Output is a nonempty directory not recognised as a generated site')
        out.parent.mkdir(parents=True, exist_ok=True)
        tmp = Path(tempfile.mkdtemp(prefix='.' + out.name + '-build-', dir=out.parent))
        try:
            return _build(site_dir, out, base_url, tmp, _preview_source)
        finally:
            if tmp.exists():
                shutil.rmtree(tmp)


def _build(site_dir, out, base_url, tmp, preview_source=None):
    site_dir = Path(site_dir).resolve()
    out = Path(out).resolve() if out else site_dir / "_site"
    cfg, raw = load_site(site_dir)
    if base_url is not None:   # e.g. the GitHub Pages address, known only when publishing
        cfg["base_url"] = base_url if not base_url or base_url.endswith("/") else base_url + "/"
    errors, warnings = validate(raw, site_dir, cfg)
    if errors:
        raise BuildError(m("family_tree.json has errors (see `gene validate`):\n  ", "в family_tree.json ошибки (подробно: `gene validate`):\n  ")
                         + "\n  ".join(errors[:30]))
    data, living = public_data(cfg, raw)
    known = {s["id"] for s in data["sources"]}
    merged = {s["id"]: s["merged_into"] for s in raw["sources"] if s.get("merged_into") in known and not s.get("hidden")}
    media = PublicationMedia(site_dir, raw, data, warnings, preview_source)
    data = media.data
    root = cfg["root_person"] or data["root_person_id"]
    cache = site_dir / ".cache"

    web = ENGINE / "web"
    for name in ("app.js", "app.css", "languages.js"):
        shutil.copy2(web / name, tmp / name)
    shutil.copytree(web / "vendor", tmp / "vendor")
    content = site_dir / "content"
    story = (content / "story.html").read_text(encoding="utf-8") if (content / "story.html").exists() else ""
    bios = (content / "bios.html").read_text(encoding="utf-8") if (content / "bios.html").exists() else ""
    news = (content / "news.html").read_text(encoding="utf-8") if (content / "news.html").exists() else ""
    help_page = content / "help.html" if (content / "help.html").exists() else ENGINE / "help.html"   # your own help replaces the engine's
    if story:
        story = tag_story_places(story, (cfg.get("story") or {}).get("places", []))
        (tmp / "story.html").write_text(story, encoding="utf-8")
    if bios:
        (tmp / "bios.html").write_text(bios, encoding="utf-8")
    for folder in ("img", "geo"):
        if (site_dir / folder).is_dir():
            shutil.copytree(site_dir / folder, tmp / folder, ignore=media.ignore)
    template = (web / "index.html").read_text(encoding="utf-8")
    (tmp / "index.html").write_text(fill_index(template, cfg, bool(story), bool(news), help_page.exists(), bool(data.get("places"))), encoding="utf-8")

    # documents, previews, restored copies
    sources = [{k: v for k, v in s.items() if k not in ("email_subject", "email_date", "email_message_id")} for s in data["sources"]]
    (tmp / "sources" / "thumbs").mkdir(parents=True)
    used_names = set()
    for s in sources:
        for k in ("file", "back"):
            if s.get(k):
                dest = tmp / s[k]
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(site_dir / s[k], dest)
        f = s.get("file", "")
        stem = Path(f).stem
        while stem in used_names:
            stem += "-" + s["id"]
        used_names.add(stem)
        if f.lower().endswith((".jpg", ".jpeg", ".png", ".webp")):
            thumb = make_thumb(site_dir / f, tmp / "sources" / "thumbs" / (stem + ".jpg"), 360, cache / "thumbs", quality=80)
            s["thumb"] = str(thumb.relative_to(tmp)).replace("\\", "/")
        elif f.lower().endswith(".pdf"):
            prev = pdf_preview(site_dir / f, int(s.get("preview_page") or 1), cache / "pdf-previews")
            if prev:
                thumb = make_thumb(prev, tmp / "sources" / "thumbs" / (stem + ".jpg"), 360, cache / "thumbs", transpose=False, quality=80)
                s["thumb"] = str(thumb.relative_to(tmp)).replace("\\", "/")
    for pl in data.get("places", []):
        for md in pl.get("media", []):
            if md.get("file") and not (tmp / md["file"]).exists():
                (tmp / md["file"]).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(site_dir / md["file"], tmp / md["file"])
    # files referenced from the story / bios / news pages
    for rel in set(re.findall(r'(?:src|href)="((?:sources|img)/[^"?#]+)"', story + bios + news)):
        if not media.manual_link(rel):
            continue
        src = site_dir / rel
        if not src.is_file():
            raise BuildError(m(f"content page refers to a missing file: {rel}", f"страница content/ ссылается на отсутствующий файл: {rel}"))
        if not (tmp / rel).exists():
            (tmp / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, tmp / rel)
    restored = []
    for r in media.restorations:
        if r.get("skipped") or r.get("source_id") not in known:
            continue
        item = {k: r.get(k) for k in ("source_id", "method", "caveats", "date")}
        for v in ("bw", "color"):
            rel = r.get(v)
            if rel and not media.excluded(rel) and (site_dir / rel).is_file():
                (tmp / rel).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(site_dir / rel, tmp / rel)
                thumb = make_thumb(site_dir / rel, tmp / "sources" / "thumbs" / (Path(rel).stem + ".jpg"), 960,
                                   cache / "thumbs", quality=80, optimize=True, progressive=True)
                item[v], item[v + "_thumb"] = rel, str(thumb.relative_to(tmp)).replace("\\", "/")
        if item.get("bw") or item.get("color"):
            restored.append(item)

    people = data["people"]
    site = config.public(cfg)
    if story:
        site["v_story"] = sha(story)
    if bios:
        site["v_bios"] = sha(bios)
    payload = {
        "site": site,
        "snapshot_date": __import__("datetime").date.today().isoformat(),
        "root_person_id": root,
        "start_focus": cfg["start_person"] or root,
        "merged_sources": merged,
        "counts": {"named_people": sum(1 for x in people if not x.get("placeholder")),
                   "possible_relatives": sum(1 for x in people if not x.get("placeholder") and x.get("research_status") == "unlinked_candidate"),
                   "unnamed_placeholders": sum(1 for x in people if x.get("placeholder") and not x.get("group")),
                   "families": len(data["families"])},
        "people": people,
        "families": data["families"],
        "sources": sources,
        "corrections": data.get("corrections", []),
        "leads": data.get("research_leads", []),
        "branches": cfg["branches"],
        "places": data.get("places", []),
        "place_groups": data.get("place_groups", []),
        "place_routes": data.get("place_routes", []),
        "questions": [q for q in cfg["questions"] if q.get("person") not in living],
        "unmatched_profiles": data.get("unmatched_profiles"),
        "research_log": data.get("research_log", []),
        "research_resources": research_resources(data, sources),
        "coverage": data.get("coverage", []),
        "archive_requests": data.get("archive_requests", []),
        "stats": stats.archive_stats(data, [(k, ids) for k, ids in discovery.Pages(tmp, data, cfg, living, False, False).surname_groups()
                                           if len(ids) >= cfg["min_surname_page"]], living, restored),
        "surnames": data.get("surnames", {}),
        "surname_pages": {k: discovery.slugify(k) for k, ids in discovery.Pages(tmp, data, cfg, living, False, False).surname_groups()
                          if len(ids) >= cfg["min_surname_page"]},
        "restored": restored,
        "bios": re.findall(r'<article class="bio" id="bio-(I\d+)"', bios),
    }
    (tmp / "data.json").write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    (tmp / "family_tree.ged").write_text(ged_export.build(data, cfg["title"], version=cfg["gedcom_version"]), encoding="utf-8")

    pages = discovery.Pages(tmp, data, cfg, living, bool(story), bool(news))
    pages.build(story, news, help_page.read_text(encoding="utf-8") if help_page.exists() else "")
    pages.share_pages(site_dir, restored, bios)
    indexed = pages.finish()

    versions = {"i18n": sha("".join(sorted(p.read_text(encoding="utf-8") for p in (ENGINE / "i18n").glob("*.json"))))}
    report = localize.build_locales(tmp, cfg, site_dir, versions)

    # cache-busting versions for the shared scripts and styles
    for page in [tmp / "index.html"] + [tmp / lang / "index.html" for lang in cfg["languages"][1:]]:
        text = page.read_text(encoding="utf-8")
        for name in ("app.js", "app.css"):
            v = sha((tmp / name).read_bytes())
            text = re.sub(r'((?:src|href)="(?:\.\./)?' + re.escape(name) + r')"', r'\1?v=' + v + '"', text)
        page.write_text(text, encoding="utf-8")

    (tmp / '.gene-archive-output').write_text('gene-archive\n', encoding='utf-8')
    old = None
    if out.exists():
        old = Path(tempfile.mkdtemp(prefix='.' + out.name + '-old-', dir=out.parent))
        old.rmdir()
        out.rename(old)
    try:
        tmp.rename(out)
    except BaseException:
        if old is not None:
            old.rename(out)
        raise
    if old is not None:
        shutil.rmtree(old)
    return {"out": out, "people": len(people), "living": len(living), "families": len(data["families"]),
            "sources": len(sources), "indexed": indexed, "warnings": warnings, "missing_translations": report}
