"""gene — command line of gene-archive.

  gene init <folder>               new site from a template (or --example for the demo family)
  gene import tree.ged <folder>    new site from a GEDCOM file (MyHeritage, Gramps, Ancestry, Geni…)
  gene validate <folder>           check family_tree.json and site.json
  gene build <folder> [-o out]     build the static site into <folder>/_site
  gene bundle <folder> -o site.zip   pack a fresh public build for static hosting
  gene serve <folder>              build, then serve the site with comments on http://127.0.0.1:8111
  gene serve <folder> --editor     … and the online editor at /edit/ (accounts: gene users)
  gene users <folder> add NAME [--role admin|editor] | invite NAME | list | role NAME ROLE | disable NAME | enable NAME | passwd NAME
  gene comments <folder> list|approve ID|hide ID|done ID "note"   moderate relatives' comments
  gene gedcom <folder> [-o file.ged] [--version 5.5.1|7.0] [--for geni|public]   GEDCOM for MyHeritage, Ancestry, Gramps…
  gene translations <folder> <lang>   list texts of your site without a translation into <lang>
  gene hints [folder] [--json]     what is missing or looks wrong: a to-do list for the research
  gene backup <folder> -o backup.tar.gz [--state folder]  private backup including server state
  gene restore backup.tar.gz [<new-folder>] [--check]    verify/build before restoration
  gene publish-preview <folder> [--json]                publication decisions and file hashes
  gene apply <folder> [--author NAME] [--build] [--dry-run] < changes.json
                                   changes from scripts and AI assistants, checked and logged like the online editor

Messages are in Russian when the system language is Russian (or GENE_LANG=ru).
"""
import argparse
import json
import shutil
import subprocess
import sqlite3
import tarfile
import sys
import time
from pathlib import Path

from . import __version__
from .messages import m
from .config import UI_LANGUAGES

EXAMPLE = Path(__file__).resolve().parent.parent / "example"
EXAMPLE_URL = "https://codeload.github.com/igormel81/gene_archive/tar.gz/refs/tags/v{version}"
SCHEMAS = "https://raw.githubusercontent.com/igormel81/gene_archive/main/schemas/"


TEMPLATES = Path(__file__).resolve().parent / "templates"


def write_agent_rules(dest, lang):
    """AGENTS.md (read by Codex and others) and CLAUDE.md (read by Claude Code) for AI assistants."""
    if not (dest / "AGENTS.md").exists():
        src = TEMPLATES / ("AGENTS.ru.md" if lang == "ru" else "AGENTS.en.md")
        (dest / "AGENTS.md").write_text(src.read_text(encoding="utf-8"), encoding="utf-8")
    if not (dest / "CLAUDE.md").exists():
        (dest / "CLAUDE.md").write_text("@AGENTS.md\n", encoding="utf-8")


def fetch_example(url, dest):
    """The example/ folder of a release tarball → dest (without its built _site)."""
    import io
    import tarfile
    import urllib.request
    with urllib.request.urlopen(url, timeout=60) as r:
        blob = r.read()
    found = False
    with tarfile.open(fileobj=io.BytesIO(blob), mode="r:gz") as tar:
        for member in tar.getmembers():
            parts = Path(member.name).parts
            if len(parts) < 3 or parts[1] != "example" or parts[2].startswith("_site") or ".." in parts:
                continue
            if not (member.isfile() or member.isdir()):   # no links or devices from an archive
                continue
            target = dest.joinpath(*parts[2:])
            if member.isdir():
                target.mkdir(parents=True, exist_ok=True)
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(tar.extractfile(member).read())
            found = True
    if not found:
        raise ValueError("no example/ folder in the archive")


def cmd_init(args):
    dest = Path(args.folder)
    # hidden folders of editors and git (.git, .vscode, .cursor…) do not count
    if dest.exists() and any(not x.name.startswith(".") for x in dest.iterdir()):
        sys.exit(m(f"{dest} is not empty", f"папка {dest} не пустая"))
    if args.example:
        if EXAMPLE.is_dir():   # a clone of the repository
            shutil.copytree(EXAMPLE, dest, dirs_exist_ok=True, ignore=shutil.ignore_patterns("_site*", ".cache"))
        else:                  # installed from PyPI: the demo family comes from the release of this version
            print(m("Downloading the demo family from GitHub…", "Скачиваю пример с GitHub…"))
            try:
                fetch_example(EXAMPLE_URL.format(version=__version__), dest)
            except (OSError, ValueError) as e:
                sys.exit(m(f"could not download the example ({e}); clone the repository instead: "
                           "git clone https://github.com/igormel81/gene_archive",
                           f"не удалось скачать пример ({e}); склонируйте репозиторий: "
                           "git clone https://github.com/igormel81/gene_archive"))
        write_agent_rules(dest, "en")
        print(m(f"Demo site copied to {dest}. Next: gene serve {dest}", f"Пример скопирован в {dest}. Дальше: gene serve {dest}"))
        return
    lang = args.lang
    (dest / "sources").mkdir(parents=True, exist_ok=True)
    (dest / "content").mkdir(exist_ok=True)
    you = {"ru": ("Иван Петрович", "Иванов", "Иванов Иван Петрович"), "en": ("John", "Smith", "Smith John")}.get(lang, ("John", "Smith", "Smith John"))
    data = {
        "$schema": SCHEMAS + "family_tree.schema.json", "schema_version": "1.0", "root_person_id": "I1",
        "people": [{"id": "I1", "given_names": you[0], "surname": you[1], "display_name": you[2], "sex": "M",
                    "relation": m("compiler of the tree", "составитель древа"), "identity_source_ids": [], "aliases": [], "notes": []}],
        "families": [], "sources": [], "places": [], "place_groups": [], "place_routes": [],
        "research_leads": [], "corrections": [], "research_log": [], "surnames": {},
    }
    (dest / "family_tree.json").write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    title = {"ru": "Семейный архив", "en": "Family archive"}.get(lang, "Family archive")
    site = {"$schema": SCHEMAS + "site.schema.json", "title": title, "description": "", "languages": [lang] + [x for x in ("en", "ru") if x != lang][:1],
            "comments": False, "questions": [], "branches": []}
    (dest / "site.json").write_text(json.dumps(site, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (dest / ".gitignore").write_text("_site/\n_site.*/\n.cache/\n.gene-state/\n", encoding="utf-8")
    write_agent_rules(dest, lang)
    print(m(f"New site in {dest}. Edit family_tree.json and site.json, then: gene serve {dest}\n"
            "How to start the research: docs/research-guide.md",
            f"Новый сайт в {dest}. Заполните family_tree.json и site.json, затем: gene serve {dest}\n"
            "С чего начать поиск: docs/research-guide.ru.md"))


def cmd_import(args):
    from . import ged_import
    dest = Path(args.folder)
    tree = dest / "family_tree.json"
    if tree.exists() and not args.force:
        sys.exit(m(f"{tree} exists (use --force to overwrite)", f"{tree} уже есть (перезаписать: --force)"))
    data, warnings = ged_import.import_gedcom_with_warnings(args.gedcom, root=args.root)
    media_files = list(dict.fromkeys(data.pop("_media_files")))
    data = {"$schema": SCHEMAS + "family_tree.schema.json", **data}
    dest.mkdir(parents=True, exist_ok=True)
    (dest / "sources").mkdir(exist_ok=True)
    tree.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if not (dest / "site.json").exists():
        title = m("Family archive", "Семейный архив")
        (dest / "site.json").write_text(json.dumps({"$schema": SCHEMAS + "site.schema.json", "title": title, "languages": [args.lang] + [x for x in ("en", "ru") if x != args.lang][:1],
                                                    "comments": False}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    write_agent_rules(dest, args.lang)
    if args.json:
        print(json.dumps({
            "people": len(data["people"]), "families": len(data["families"]),
            "sources": len(data["sources"]), "media_files_to_copy": media_files,
            "warnings": warnings,
        }, ensure_ascii=False, indent=2))
        return
    for w in warnings:
        print(m("warning: ", "предупреждение: ") + w)
    print(m(f"{len(data['people'])} people, {len(data['families'])} families, {len(data['sources'])} sources → {tree}",
            f"{len(data['people'])} человек, {len(data['families'])} семей, {len(data['sources'])} источников → {tree}"))


def cmd_validate(args):
    from .build import load_site
    from .validate import validate
    cfg, data = load_site(args.folder)
    errors, warnings = validate(data, Path(args.folder), cfg)
    for w in warnings:
        print(m("warning: ", "предупреждение: ") + w)
    for e in errors:
        print(m("ERROR: ", "ОШИБКА: ") + e)
    print(m(f"{len(errors)} errors, {len(warnings)} warnings", f"ошибок: {len(errors)}, предупреждений: {len(warnings)}"))
    return 1 if errors else 0


def run_build(folder, out=None, base_url=None):
    from .build import BuildError, build
    started = time.time()
    try:
        r = build(folder, out, base_url)
    except BuildError as e:
        sys.exit(str(e))
    missing = {k: v for k, v in r["missing_translations"].items() if v}
    print(m(f"{r['out']}: {r['people']} people ({r['living']} living, details hidden), {r['families']} families, "
            f"{r['sources']} documents; {time.time() - started:.1f} s",
            f"{r['out']}: {r['people']} человек (живых — {r['living']}, сведения скрыты), семей — {r['families']}, "
            f"документов — {r['sources']}; {time.time() - started:.1f} с"))
    for lang, items in missing.items():
        print(m(f"{lang}: {len(items)} texts without a translation (they stay in the original; list: gene translations {folder} {lang})",
                f"{lang}: {len(items)} текстов без перевода (остаются в оригинале; список: gene translations {folder} {lang})"))
    return r


def cmd_build(args):
    run_build(args.folder, args.out, args.base_url)


def cmd_bundle(args):
    from .build import BuildError
    from .bundle import bundle
    try:
        print(bundle(args.folder, args.out, args.base_url))
    except (BuildError, OSError) as exc:
        sys.exit(str(exc))


def cmd_serve(args):
    from .server import Settings, serve
    r = run_build(args.folder, args.out) if not args.no_build else None
    site = Path(args.out) if args.out else (r["out"] if r else Path(args.folder) / "_site")
    pin = args.pin
    cfg = Settings.from_env(site=site, state_dir=args.state or str(Path(args.folder) / ".gene-state"),
                            host=args.host, port=args.port, prefix=args.prefix)
    if pin:
        import hashlib
        cfg.pin_hash = hashlib.sha256(pin.encode()).hexdigest()
    # plain http on this computer: browsers would drop a Secure cookie; behind an HTTPS proxy keep it Secure
    if args.insecure_cookie or (cfg.host in ("127.0.0.1", "localhost") and not cfg.trust_proxy):
        cfg.secure_cookie = False
    if args.moderate:
        cfg.moderate = True
    if args.editor or cfg.editor:   # --editor or GENE_EDITOR=<site folder> (Docker)
        from .editor import Accounts
        cfg.editor = cfg.editor or Path(args.folder).resolve()
        if not Accounts(cfg.state_dir).admins():
            print(m(f"Editor: no administrator yet. Create one: gene users {args.folder} add NAME --role admin",
                    f"Редактор: администратора ещё нет. Создайте: gene users {args.folder} add ИМЯ --role admin"))
    serve(cfg)


def invite_link(folder, token):
    from .config import load
    base = load(folder)["base_url"] or "http://127.0.0.1:8111/"
    return f"{base}edit/#invite={token}"


def cmd_users(args):
    import getpass
    from .editor import Accounts, AccountError
    import os
    acc = Accounts(Path(args.state or os.environ.get("GENE_STATE_DIR") or Path(args.folder) / ".gene-state"))
    try:
        if args.action == "list":
            for u in acc.users():
                state = m("disabled", "отключён") if u["disabled"] else ("" if u["active"] else m("invited", "приглашён"))
                print(f"{u['name']:<20} {u['role']:<7} {u['display']} {state}")
            return
        if not args.name:
            sys.exit(m("a login name is required", "нужно имя пользователя (логин)"))
        if args.action in ("add", "invite"):
            token = acc.add_user(args.name, args.role or "editor", args.display) if args.action == "add" else acc.invite(args.name)
            print(m("Send this one-time link (valid 7 days); the person sets the password there:",
                    "Отправьте эту одноразовую ссылку (действует 7 дней) — по ней человек сам задаст пароль:"))
            print(invite_link(args.folder, token))
            return
        elif args.action == "role":
            acc.set_role(args.name, args.role)
        elif args.action in ("disable", "enable"):
            acc.set_disabled(args.name, args.action == "disable")
        elif args.action == "passwd":
            pw = getpass.getpass(m("New password: ", "Новый пароль: "))
            if pw != getpass.getpass(m("Repeat: ", "Ещё раз: ")):
                sys.exit(m("passwords differ", "пароли не совпадают"))
            acc.set_password(args.name, pw)
        print("ok")
    except AccountError as e:
        sys.exit(str(e))


def cmd_comments(args):
    from .server import comments_db
    state = Path(args.state or Path(args.folder) / ".gene-state")
    if not (state / "comments.db").exists():
        sys.exit(m(f"no comments database in {state}", f"нет базы комментариев в {state}"))
    with comments_db(state) as conn:
        if args.action == "list":
            for r in conn.execute("SELECT * FROM comments ORDER BY id"):
                flag = m("hidden", "скрыт") if r["hidden"] else ("✓" if r["processed_at"] else "")
                print(f"#{r['id']} {r['created_at'][:16]} {r['person_id']} {r['author']}: {r['text'][:200]} {flag}")
            return
        if args.id is None:
            sys.exit(m("comment id is required", "нужен номер комментария"))
        if args.action == "approve":
            conn.execute("UPDATE comments SET hidden = 0 WHERE id = ?", (args.id,))
        elif args.action == "hide":
            conn.execute("UPDATE comments SET hidden = 1 WHERE id = ?", (args.id,))
        elif args.action == "done":
            conn.execute("UPDATE comments SET processed_at = ?, processed_note = ? WHERE id = ?",
                         (time.strftime("%Y-%m-%d"), args.note or "", args.id))
        print("ok")


def cmd_gedcom(args):
    from . import ged_export
    from .build import PublicationMedia, load_site, public_data
    from .validate import validate
    cfg, raw = load_site(args.folder)
    errors, _ = validate(raw, Path(args.folder), cfg)
    if errors:
        sys.exit(m("family_tree.json has errors (see `gene validate`)", "в family_tree.json ошибки (подробно: `gene validate`)"))
    profile = args.profile or "archive"
    if args.full and profile == "public":
        sys.exit(m("--full and --for public exclude each other", "--full и --for public несовместимы"))
    if args.full:   # your own backup: living people included, hidden documents still left out
        from .privacy import living_people, without_hidden
        data = without_hidden(raw)
        living = living_people(data, cfg["root_person"] or data["root_person_id"], int(cfg["privacy"].get("living_years", 100)))
    else:
        data, living = public_data(cfg, raw)
    data = PublicationMedia(Path(args.folder), raw, data).data
    out = Path(args.out or {"archive": "family_tree.ged", "geni": "family_tree_geni.ged", "public": "family_tree_public.ged"}[profile])
    version = args.version or cfg["gedcom_version"]
    lang = cfg["content_language"] if cfg["content_language"] in ged_export.WORDS else "en"
    out.write_text(ged_export.build(data, cfg["title"], version=version, profile=profile, living=living,
                                    base_url=cfg["base_url"], lang=lang), encoding="utf-8")
    n = sum(1 for p in data["people"] if profile == "archive" or not p.get("placeholder"))
    how = {"archive": ("", ""), "geni": (" for Geni, MyHeritage, Ancestry", " для Geni, MyHeritage, Ancestry"),
           "public": (" for open forums", " для открытых форумов")}[profile]
    hidden = "" if args.full else m(f" ({len(living)} living, " + ("names hidden)" if profile == "public" else "details hidden)"),
                                    f" (живых — {len(living)}, " + ("имена скрыты)" if profile == "public" else "сведения скрыты)"))
    print(m(f"{out}: GEDCOM {version}{how[0]}, {n} people{hidden}", f"{out}: GEDCOM {version}{how[1]}, {n} человек{hidden}"))


def cmd_hints(args):
    from .build import load_site
    from .hints import HINTS, hints, text
    _, data = load_site(args.folder)
    items = hints(data)
    if args.code:
        items = [h for h in items if h["code"] == args.code]
    if args.json:
        print(json.dumps(items, ensure_ascii=False, indent=1))
        return
    lang = "ru" if m("en", "ru") == "ru" else "en"
    by = {}
    for h in items:
        by.setdefault(h["code"], []).append(h)
    for code, hs in by.items():
        print(f"\n{code} · {len(hs)}")
        for h in hs[:args.limit]:
            print(f"  {h['id']}: {text(h, lang)}")
        if len(hs) > args.limit:
            print(m(f"  … and {len(hs) - args.limit} more (--code {code} --limit 1000)", f"  … и ещё {len(hs) - args.limit} (--code {code} --limit 1000)"))
    print(m(f"\n{len(items)} hints", f"\nподсказок: {len(items)}"))
    _ = HINTS


def cmd_apply(args):
    import os
    import subprocess
    from .apply import apply, atomic_apply, parse
    text = sys.stdin.read() if args.file in (None, "-") else Path(args.file).read_text(encoding="utf-8")
    try:
        requests = parse(text)
    except json.JSONDecodeError as e:
        print(json.dumps({"ok": False, "error": f"not JSON: {e}"}, ensure_ascii=False))
        return 2
    author = args.author or os.environ.get("GENE_AUTHOR")
    if not author:
        r = subprocess.run(["git", "config", "user.name"], cwd=args.folder, capture_output=True, text=True)
        author = r.stdout.strip() or "gene apply"
    if args.if_version and not args.atomic:
        sys.exit('--if-version requires --atomic')
    options = {'if_version': args.if_version} if args.atomic else {}
    results = (atomic_apply if args.atomic else apply)(args.folder, requests, author=author, login=args.login, dry_run=args.dry_run, **options)
    for r in results:
        print(json.dumps(r, ensure_ascii=False))
    if args.build and not args.dry_run and any(r["ok"] for r in results):
        from .build import BuildError, build
        try:
            b = build(args.folder, args.out)
            print(json.dumps({"ok": True, "build": str(b["out"])}, ensure_ascii=False))
        except BuildError as e:
            print(json.dumps({"ok": False, "build_error": str(e)}, ensure_ascii=False))
            return 1
    return 0 if all(r["ok"] for r in results) else 1


def cmd_backup(args):
    from . import backup
    try:
        result = backup.create(args.folder, args.out, args.state)
    except (OSError, ValueError, sqlite3.Error, subprocess.SubprocessError) as error:
        sys.exit(str(error))
    print(json.dumps(result, ensure_ascii=False))


def cmd_restore(args):
    from . import backup
    try:
        result = backup.restore(args.archive, args.folder, check=args.check)
    except (OSError, ValueError, sqlite3.Error, subprocess.SubprocessError, tarfile.TarError) as error:
        sys.exit(str(error))
    print(json.dumps(result, ensure_ascii=False))


def cmd_publish_preview(args):
    from . import publication
    from .build import BuildError
    try:
        report = publication.preview(args.folder)
    except (OSError, ValueError, BuildError) as error:
        sys.exit(str(error))
    print(json.dumps(report, ensure_ascii=False, indent=2) if args.json else publication.text(report))


def cmd_translations(args):
    from . import localize
    from .build import BuildError, build
    try:
        r = build(args.folder, args.out)
    except BuildError as e:
        sys.exit(str(e))
    items = r["missing_translations"].get(args.lang)
    if items is None:
        sys.exit(m(f"{args.lang} is not in site.json languages", f"языка {args.lang} нет в languages в site.json"))
    template = {s: "" for s in items}
    print(json.dumps(template, ensure_ascii=False, indent=2))
    sys.stderr.write(m(f"{len(items)} texts. Put translations into translations/{args.lang}.json in the site folder.\n",
                       f"Текстов: {len(items)}. Переводы — в translations/{args.lang}.json в папке сайта.\n"))
    _ = localize


def main(argv=None):
    p = argparse.ArgumentParser(prog="gene", description=m("Family archive site generator", "Генератор сайта семейного архива"))
    p.add_argument("--version", action="version", version=f"gene-archive {__version__}")
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("init", help=m("create a new site", "создать новый сайт"))
    s.add_argument("folder")
    s.add_argument("--lang", default="ru" if m("en", "ru") == "ru" else "en", choices=sorted(UI_LANGUAGES))
    s.add_argument("--example", action="store_true", help=m("copy the demo family", "скопировать демонстрационную семью"))
    s.set_defaults(fn=cmd_init)
    s = sub.add_parser("import", help=m("new site from a GEDCOM file", "новый сайт из файла GEDCOM"))
    s.add_argument("gedcom")
    s.add_argument("folder")
    s.add_argument("--root", help=m("root person (GEDCOM id like @I12@)", "главный человек (номер в GEDCOM, например @I12@)"))
    s.add_argument("--lang", default="ru" if m("en", "ru") == "ru" else "en", choices=sorted(UI_LANGUAGES))
    s.add_argument("--force", action="store_true")
    s.add_argument("--json", action="store_true", help=m("print the import report as JSON", "вывести отчёт об импорте в JSON"))
    s.set_defaults(fn=cmd_import)
    s = sub.add_parser("validate", help=m("check the data", "проверить данные"))
    s.add_argument("folder", nargs="?", default=".")
    s.set_defaults(fn=cmd_validate)
    s = sub.add_parser("build", help=m("build the site", "собрать сайт"))
    s.add_argument("folder", nargs="?", default=".")
    s.add_argument("-o", "--out")
    s.add_argument("--base-url", help=m("public address of the site, overrides site.json", "адрес сайта, вместо base_url из site.json"))
    s.set_defaults(fn=cmd_build)
    s = sub.add_parser("bundle", help=m("pack the public site into a ZIP", "упаковать публичный сайт в ZIP"))
    s.add_argument("folder", nargs="?", default=".")
    s.add_argument("-o", "--out", required=True)
    s.add_argument("--base-url", help=m("public site address", "публичный адрес сайта"))
    s.set_defaults(fn=cmd_bundle)
    s = sub.add_parser("serve", help=m("build and serve with comments", "собрать и запустить с комментариями"))
    s.add_argument("folder", nargs="?", default=".")
    s.add_argument("-o", "--out")
    s.add_argument("--host", default=None)
    s.add_argument("--port", type=int, default=None)
    s.add_argument("--prefix", default=None)
    s.add_argument("--pin", help=m("require this PIN to open the site", "открывать сайт только по этому PIN"))
    s.add_argument("--state", help=m("folder for comments.db", "папка для comments.db"))
    s.add_argument("--moderate", action="store_true", help=m("new comments wait for approval", "новые комментарии ждут одобрения"))
    s.add_argument("--insecure-cookie", action="store_true")
    s.add_argument("--no-build", action="store_true")
    s.add_argument("--editor", action="store_true", help=m("online editor at /edit/ (see docs/editor.md)", "онлайн-редактор на /edit/ (см. docs/editor.ru.md)"))
    s.set_defaults(fn=cmd_serve)
    s = sub.add_parser("users", help=m("editor accounts", "пользователи редактора"))
    s.add_argument("folder")
    s.add_argument("action", choices=["list", "add", "invite", "role", "disable", "enable", "passwd"])
    s.add_argument("name", nargs="?")
    s.add_argument("role_arg", nargs="?", metavar="ROLE")
    s.add_argument("--role", choices=["admin", "editor"])
    s.add_argument("--display", help=m("name shown in the history, e.g. \"Aunt Anna\"", "имя в истории правок, например «Тётя Анна»"))
    s.add_argument("--state")
    s.set_defaults(fn=cmd_users)
    s = sub.add_parser("comments", help=m("moderate comments", "модерация комментариев"))
    s.add_argument("folder")
    s.add_argument("action", choices=["list", "approve", "hide", "done"])
    s.add_argument("id", nargs="?", type=int)
    s.add_argument("note", nargs="?")
    s.add_argument("--state")
    s.set_defaults(fn=cmd_comments)
    s = sub.add_parser("gedcom", help=m("export GEDCOM for genealogy programs", "выгрузить GEDCOM для программ-родословных"))
    s.add_argument("folder", nargs="?", default=".")
    s.add_argument("-o", "--out", help="family_tree.ged")
    s.add_argument("--version", choices=["5.5.1", "7.0"])
    s.add_argument("--full", action="store_true", help=m("include living people's details (for your own backup, do not publish)",
                                                        "со сведениями о живых (для своей резервной копии, не публиковать)"))
    s.add_argument("--for", dest="profile", choices=["archive", "geni", "public"],
                   help=m("geni: for Geni, MyHeritage, Ancestry (married names, deceased marked, clean notes); "
                          "public: for open forums (living people without names)",
                          "geni: для Geni, MyHeritage, Ancestry (фамилии в браке, умершие отмечены, заметки без кодов); "
                          "public: для открытых форумов (живые без имён)"))
    s.set_defaults(fn=cmd_gedcom)
    s = sub.add_parser("hints", help=m("gaps and doubtful facts: a to-do list", "пробелы и сомнительные факты: список задач"))
    s.add_argument("folder", nargs="?", default=".")
    s.add_argument("--json", action="store_true")
    s.add_argument("--code", help=m("only this kind of hint", "только подсказки этого вида"))
    s.add_argument("--limit", type=int, default=15, help=m("lines per kind", "строк на вид"))
    s.set_defaults(fn=cmd_hints)
    s = sub.add_parser("apply", help=m("apply changes (JSON) like the online editor", "внести правки (JSON) как онлайн-редактор"))
    s.add_argument("folder")
    s.add_argument("file", nargs="?", help=m("JSON file; stdin by default", "файл JSON; по умолчанию stdin"))
    s.add_argument("--author", help=m("name for the history and the logs (default: git user.name)",
                                      "имя для истории и журналов (по умолчанию git user.name)"))
    s.add_argument("--login", default="assistant", help=m("login part of the commit e-mail", "логин в адресе коммита"))
    s.add_argument("--build", action="store_true", help=m("rebuild the site afterwards", "пересобрать сайт после правок"))
    s.add_argument("--atomic", action="store_true", help=m("apply the whole batch as one transaction and commit", "применить весь пакет одной транзакцией и коммитом"))
    s.add_argument("--if-version", help=m("require the version returned by an atomic preview", "требовать версию из предпросмотра пакета"))
    s.add_argument("--dry-run", action="store_true", help=m("check only, write nothing", "только проверить, ничего не записывать"))
    s.add_argument("-o", "--out")
    s.set_defaults(fn=cmd_apply)
    s = sub.add_parser("backup", help=m("private backup of data, documents, history and server state", "резервная копия данных, документов, истории и состояния сервера"))
    s.add_argument("folder")
    s.add_argument("-o", "--out", required=True)
    s.add_argument("--state", help=m("server state folder; defaults to <folder>/.gene-state", "папка состояния сервера; по умолчанию <folder>/.gene-state"))
    s.set_defaults(fn=cmd_backup)
    s = sub.add_parser("restore", help=m("verify and restore a backup into a new folder", "проверить и восстановить копию в новую папку"))
    s.add_argument("archive")
    s.add_argument("folder", nargs="?")
    s.add_argument("--check", action="store_true", help=m("test restoration/build in a temporary folder only", "проверить восстановление и сборку только во временной папке"))
    s.set_defaults(fn=cmd_restore)
    s = sub.add_parser("publish-preview", help=m("show exactly what the build publishes and hides", "показать, что сборка публикует и скрывает"))
    s.add_argument("folder", nargs="?", default=".")
    s.add_argument("--json", action="store_true")
    s.set_defaults(fn=cmd_publish_preview)
    s = sub.add_parser("translations", help=m("texts without a translation", "тексты без перевода"))
    s.add_argument("folder")
    s.add_argument("lang")
    s.add_argument("-o", "--out")
    s.set_defaults(fn=cmd_translations)
    args = p.parse_args(argv)
    if getattr(args, "cmd", None) == "users" and args.role_arg:
        args.role = args.role_arg
    return args.fn(args) or 0


if __name__ == "__main__":
    sys.exit(main())
