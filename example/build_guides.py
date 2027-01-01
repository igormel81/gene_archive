"""Add the project's translated introductions to the GitHub Pages demo only."""
import argparse
from dataclasses import dataclass
from html import escape, unescape
from pathlib import Path
import re
import xml.etree.ElementTree as ET


ABOUT = Path(__file__).resolve().parents[1] / "docs" / "about.md"
SITEMAP = "{http://www.sitemaps.org/schemas/sitemap/0.9}"
DEMO_LANGUAGES = ("en", "ru", "uk", "ro", "es", "fr")


@dataclass(frozen=True)
class Edition:
    language: str
    title: str
    demo: str
    family: str
    history: str
    notes: str


EDITIONS = {
    "ru": Edition("Русский", "Семейный сайт из дерева GEDCOM", "Открыть демо",
                  "Открытый семейный архив", "Мы развиваем этот семейный проект с начала сентября.", "Архивные поиски"),
    "uk": Edition("Українська", "Родинний сайт із дерева GEDCOM", "Переглянути демо",
                  "Відкритий родинний архів", "Ми розвиваємо цей родинний проєкт від початку вересня.", "Архівні пошуки"),
    "be": Edition("Беларуская", "Сямейны сайт з дрэва GEDCOM", "Адкрыць дэманстрацыйны сайт",
                  "Адкрыты сямейны архіў", "Мы развіваем гэты сямейны праект з пачатку верасня.", "Пошукі ў архівах"),
    "uz": Edition("O‘zbekcha", "GEDCOM shajarasidan oilaviy sayt yaratish", "Namunaviy saytni ochish",
                  "Ochiq oilaviy arxiv", "Bu oilaviy loyihani sentabr oyining boshidan beri rivojlantirib kelmoqdamiz.", "Arxivlardagi izlanishlar"),
    "kk": Edition("Қазақша", "GEDCOM шежіресінен отбасылық сайт жасау", "Үлгі сайтты ашу",
                  "Ашық отбасылық мұрағат", "Бұл отбасылық жобаны қыркүйектің басынан бері дамытып келеміз.", "Мұрағаттағы ізденістер"),
    "ka": Edition("ქართული", "ოჯახის ვებსაიტი GEDCOM-ის გენეალოგიური ხის მიხედვით", "სადემონსტრაციო საიტის ნახვა",
                  "ღია საოჯახო არქივი", "ამ საოჯახო პროექტზე სექტემბრის დასაწყისიდან ვმუშაობთ.", "კვლევა არქივებში"),
    "az": Edition("Azərbaycanca", "GEDCOM şəcərəsindən ailə saytı yaradın", "Nümunə sayta baxın",
                  "Açıq ailə arxivi", "Bu ailə layihəsini sentyabrın əvvəlindən inkişaf etdiririk.", "Arxiv araşdırmaları"),
    "lt": Edition("Lietuvių", "Šeimos svetainė iš GEDCOM medžio", "Atverti demonstracinę svetainę",
                  "Viešas šeimos archyvas", "Šį šeimos projektą plėtojame nuo rugsėjo pradžios.", "Paieškos archyvuose"),
    "ro": Edition("Română (Republica Moldova)", "Un site de familie dintr-un arbore GEDCOM", "Vezi site-ul demonstrativ",
                  "Arhiva de familie deschisă publicului", "Dezvoltăm acest proiect de familie de la începutul lunii septembrie.", "Cercetări în arhive"),
    "lv": Edition("Latviešu", "Dzimtas vietne no GEDCOM ciltskoka", "Atvērt paraugvietni",
                  "Publiski pieejams dzimtas arhīvs", "Šo ģimenes projektu attīstām kopš septembra sākuma.", "Meklējumi arhīvos"),
    "ky": Edition("Кыргызча", "GEDCOM санжырасынан үй-бүлөлүк сайт түзүү", "Үлгү сайтты ачуу",
                  "Ачык үй-бүлөлүк архив", "Бул үй-бүлөлүк долбоорду сентябрдын башынан бери өнүктүрүп келебиз.", "Архивдеги изилдөөлөр"),
    "tg": Edition("Тоҷикӣ", "Сомонаи оилавӣ аз шаҷараи GEDCOM", "Дидани сомонаи намунавӣ",
                  "Бойгонии кушодаи оилавӣ", "Мо аз аввали моҳи сентябр ин лоиҳаи оилавиро рушд медиҳем.", "Ҷустуҷӯ дар бойгониҳо"),
    "hy": Edition("Հայերեն", "Ընտանեկան կայք՝ GEDCOM տոհմածառի հիման վրա", "Բացել ցուցադրական կայքը",
                  "Բաց ընտանեկան արխիվ", "Այս ընտանեկան նախագիծը զարգացնում ենք սեպտեմբերի սկզբից։", "Որոնումներ արխիվներում"),
    "tk": Edition("Türkmençe", "GEDCOM şejeresinden maşgala saýtyny döretmek", "Nusgalyk saýty açmak",
                  "Açyk maşgala arhiwi", "Bu maşgala taslamasyny sentýabryň başyndan bäri ösdürýäris.", "Arhiwlerde gözleg"),
    "et": Edition("Eesti", "GEDCOM-sugupuust pereajaloo veebisaidiks", "Ava näidissait",
                  "Avalik perearhiiv", "Oleme seda pereprojekti arendanud septembri algusest saadik.", "Otsingud arhiivides"),
    "en": Edition("English", "A family website from your GEDCOM tree", "Explore the demo",
                  "A public family archive", "We’ve been developing this family project since early September.", "Archive research notes"),
    "es": Edition("Español", "Una web familiar a partir de tu árbol GEDCOM", "Ver la demostración",
                  "Un archivo familiar abierto al público", "Desarrollamos este proyecto familiar desde principios de septiembre.", "Búsquedas en archivos"),
    "fr": Edition("Français", "Un site familial à partir de votre arbre GEDCOM", "Voir la démo",
                  "Un fonds familial ouvert au public", "Nous développons ce projet familial depuis début septembre.", "Recherches en archives"),
    "zh": Edition("简体中文", "用 GEDCOM 家谱创建家族网站", "查看演示网站",
                  "公开的家族档案网站", "我们从九月初开始，一直在完善这个家族项目。", "档案查找实例"),
    "pt": Edition("Português", "Um site de família a partir da sua árvore GEDCOM", "Ver a demonstração",
                  "Um arquivo familiar aberto ao público", "Desenvolvemos este projeto familiar desde o início de setembro.", "Pesquisas em arquivos"),
}


def descriptions():
    texts = {}
    for section in ABOUT.read_text(encoding="utf-8").split("\n## ")[1:]:
        heading, _, body = section.partition("\n")
        if heading in texts or not body.strip():
            raise ValueError(f"Duplicate or empty section in {ABOUT}: {heading}")
        texts[heading] = body.strip()
    if texts.keys() != {edition.language for edition in EDITIONS.values()}:
        raise ValueError(f"Language headings in {ABOUT} must match the demo editions")
    return texts


STYLE = """
body { max-width: 1140px; margin: auto; padding: 0 clamp(20px, 5vw, 64px); overflow-wrap: anywhere; }
a { text-underline-offset: .2em; }
a:focus-visible { outline: 2px solid var(--accent); outline-offset: 4px; }
header, nav { display: flex; flex-wrap: wrap; align-items: center; gap: .6rem 1.25rem; font: 15px/1.5 var(--sans); }
header { padding: 22px 0; border-bottom: 1px solid var(--line); }
header a:first-child { font: bold 24px var(--serif); margin-right: auto; text-decoration: none; }
main { display: grid; grid-template-columns: 3fr 2fr; gap: 7%; align-items: center; padding: clamp(32px, 6vw, 80px) 0; }
h1 { margin: 0; font: 600 clamp(36px, 4vw, 54px)/1.1 var(--serif); text-wrap: balance; }
p { font-size: 19px; line-height: 1.55; margin: 1.2em 0; }
.demo { display: inline-block; background: var(--accent); color: var(--accent-ink); padding: 12px 20px;
        border-radius: 6px; font: 600 16px/1.4 var(--sans); text-decoration: none; }
aside { border-left: 3px solid var(--line); padding-left: 18px; font-size: 18px; margin-top: 2rem; }
aside p { font: 15px/1.6 var(--sans); margin: .35rem 0 0; }
.photos { position: relative; margin: 0 auto; width: 90%; max-width: 360px; aspect-ratio: 1; }
.photos img { position: absolute; width: 64%; box-shadow: var(--shadow); }
.photos img:first-child { left: 0; top: 0; transform: rotate(-8deg); }
.photos img:last-child { bottom: 0; right: 0; transform: rotate(7deg); }
nav { border-top: 1px solid var(--line); padding: 24px 0; gap: .5rem 1.1rem; }
nav a[aria-current] { color: var(--ink); text-decoration: none; font-weight: 600; }
@media (max-width: 760px) {
  main { display: block; }
  .photos { display: none; }
  p { font-size: 18px; }
  header a:first-child { width: 100%; }
}
"""


def render(code, description, urls):
    edition = EDITIONS[code]
    title = escape(edition.title)
    demo = "../../" if code == "en" or code not in DEMO_LANGUAGES else f"../../{code}/"
    label = escape(edition.demo)
    if code not in DEMO_LANGUAGES:
        label += ' <span lang="en">(English)</span>'
    alternates = []
    languages = []
    for lang, item in EDITIONS.items():
        current = ' aria-current="page"' if lang == code else ""
        languages.append(f'<a href="../{lang}/" lang="{lang}" hreflang="{lang}"{current}>{escape(item.language)}</a>')
        alternates.append(f'<link rel="alternate" hreflang="{lang}" href="{escape(urls[lang])}">')
    alternates.append(f'<link rel="alternate" hreflang="x-default" href="{escape(urls["en"])}">')
    return f"""<!doctype html>
<html lang="{code}">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title} · gene-archive</title>
<meta name="description" content="{escape(description)}">
<link rel="canonical" href="{escape(urls[code])}">
{chr(10).join(alternates)}
<link rel="stylesheet" href="../../app.css">
<style>{STYLE}</style>
</head>
<body>
<header>
  <a href="https://github.com/igormel81/gene_archive">gene-archive</a>
  <a href="https://github.com/igormel81/genealogy-mcp/blob/main/docs/field-notes.md">{escape(edition.notes)}</a>
  <a href="https://github.com/igormel81/genealogy-mcp">genealogy-mcp</a>
</header>
<main>
  <article>
    <h1>{title}</h1>
    <p>{escape(description)}</p>
    <a class="demo" href="{demo}">{label} →</a>
    <aside>
      <a href="https://igoruan.ru/gene/">{escape(edition.family)}</a>
      <p>{escape(edition.history)}</p>
    </aside>
  </article>
  <div class="photos">
    <img alt="" src="../../sources/harper-wedding-1884.jpg">
    <img alt="" src="../../sources/harper-novak-wedding-1949.jpg">
  </div>
</main>
<nav>
{chr(10).join(languages)}
</nav>
</body>
</html>
"""


def build_guides(site):
    texts = descriptions()
    home = (site / "index.html").read_text(encoding="utf-8")
    canonical = re.search(r'<link rel="canonical" href="([^"]+/)">', home)
    if not canonical:
        raise ValueError("Build the demo with --base-url first")
    base = unescape(canonical[1])
    urls = {code: f"{base}guides/{code}/" for code in EDITIONS}
    sitemap = ET.parse(site / "sitemap.xml")
    existing = {loc.text for loc in sitemap.iter(SITEMAP + "loc")}
    for code, edition in EDITIONS.items():
        folder = site / "guides" / code
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "index.html").write_text(render(code, texts[edition.language], urls), encoding="utf-8")
        if urls[code] not in existing:
            entry = ET.SubElement(sitemap.getroot(), SITEMAP + "url")
            ET.SubElement(entry, SITEMAP + "loc").text = urls[code]
    sitemap.write(site / "sitemap.xml", encoding="utf-8", xml_declaration=True, default_namespace=SITEMAP[1:-1])

    # The demo's More menu points to the introduction in its current language.
    for code in DEMO_LANGUAGES:
        page = site / ("" if code == "en" else code) / "index.html"
        content = page.read_text(encoding="utf-8")
        marker = '<a class="more-engine"'
        if content.count(marker) != 1:
            raise ValueError(f"Expected a single project link in {page}")
        prefix = "" if code == "en" else "../"
        link = f'<a href="{prefix}guides/{code}/">{escape(EDITIONS[code].title)}</a>'
        if link not in content:
            page.write_text(content.replace(marker, link + "\n        " + marker), encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("site", type=Path, help="Published demo output folder")
    build_guides(parser.parse_args().site)
