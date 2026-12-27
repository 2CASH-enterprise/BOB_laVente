"""
Lot 142 — pages publiques du journal Immo100 : liste des articles (avec rubriques) et article. Même design premium que
l'annuaire ; graphiques dessinés en HTML à partir des chiffres DVF calculés ; liens vers les quartiers et les agences.
"""
import re
from datetime import datetime, time as dtime
from xml.sax.saxutils import escape as xml_escape

from app.models.immo100 import JournalArticle
from app.services import immo100
from app.services.immo100_journal import KINDS, date_label, fmt_int, fmt_m2, fmt_pct, reading_minutes
from app.services.immo100_pages import agency_row, crumbs, e, header, layout, pager, plan
from app.services.immo100_sirene import CITIES, all_zones

FILTERS = {"": "Tout", "prix": "Prix des quartiers", "guides": "Guides", "quartiers": "Portraits de quartier",
           "agences": "Côté agences"}
FILTER_KIND = {"prix": "PRIX", "guides": "GUIDE", "quartiers": "QUARTIER", "agences": "AGENCES"}


def article_url(article: JournalArticle) -> str:
    return immo100.url(f"journal/{article.slug}/")


def image_url(article: JournalArticle, n: int = 1) -> str:
    return immo100.url(f"journal/partage/{article.slug}-{n}.png")


def tag(kind: str) -> str:
    return f'<span class="tag {kind}">{e(KINDS[kind])}</span>'


def bars(zones: list[dict], highlight: str | None = None, limit: int | None = None) -> str:
    rows = sorted([z for z in zones if z.get("apt")], key=lambda z: -z["apt"]["median"])
    rows = rows[:limit] if limit else rows
    if not rows:
        return ""
    high = rows[0]["apt"]["median"]
    out = []
    for z in rows:
        on = z["slug"] == highlight
        short = z["label"].replace("Lyon ", "").replace("Rennes ", "")
        out.append(f'<div class="jbar{" on" if on else ""}"><b>{e(short)}</b><i style="width:{max(6, round(100 * z["apt"]["median"] / high))}%">'
                   f'</i><span>{e(fmt_m2(z["apt"]["median"]))}</span></div>')
    return f'<div class="jbars">{"".join(out)}</div>'


def render_body(text: str | None) -> str:
    """Texte de la rédaction : « ## » = intertitre, « - » = liste, **gras** ; tout le reste est échappé."""
    html = []
    for block in re.split(r"\n\s*\n", (text or "").strip()):
        lines = [line.strip() for line in block.split("\n") if line.strip()]
        if not lines:
            continue
        if lines[0].startswith("## ") and len(lines) == 1:
            html.append(f"<h2 class=\"d\">{_inline(lines[0][3:])}</h2>")
        elif all(line.startswith("- ") for line in lines):
            html.append("<ul>" + "".join(f"<li>{_inline(line[2:])}</li>" for line in lines) + "</ul>")
        else:
            if lines[0].startswith("## "):
                html.append(f"<h2 class=\"d\">{_inline(lines[0][3:])}</h2>")
                lines = lines[1:]
            html.append(f"<p>{_inline(' '.join(lines))}</p>")
    return "".join(html)


def _inline(text: str) -> str:
    return re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", e(text))


def visual(article: JournalArticle) -> str:
    if article.kind == "PRIX" and article.facts:
        return f'<div class="jvis PRIX dark-bars" aria-hidden="true"><div style="width:100%">{bars(article.facts["zones"], limit=5)}</div></div>'
    if article.kind == "QUARTIER" and article.zone:
        name = re.sub(r"^Vivre à |\s*:.*$", "", article.title) or all_zones()[article.zone]["label"]
        return f'<div class="jvis QUARTIER" aria-hidden="true"><b class="d">{e(name)}</b></div>'
    if article.kind == "AGENCES":  # lot 160
        return '<div class="jvis AGENCES" aria-hidden="true"><b class="d">Côté agences</b></div>'
    return '<div class="jvis GUIDE" aria-hidden="true"><b class="d">Guide</b></div>'


def card(article: JournalArticle) -> str:
    return (f'<a class="jcard" href="{e(article_url(article))}">{visual(article)}<div style="padding:16px 6px 0">{tag(article.kind)}'
            f'<h3 class="d">{e(article.title)}</h3><p>{e(article.summary or "")}</p>'
            f'<p class="meta">{e(date_label(article.publish_on))} · {reading_minutes(article)} min de lecture</p></div></a>')


def index_page(articles: list[JournalArticle], current: str, page: int, pages: int) -> str:
    filters = "".join(f'<a href="{e(immo100.url("journal/") + (f"?rubrique={k}" if k else ""))}"'
                      f'{" aria-current=page" if k == current else ""}>{e(v)}</a>' for k, v in FILTERS.items())
    feature, rest = (articles[0], articles[1:]) if articles and page == 1 else (None, articles)
    feature_html = ""
    if feature:
        side = (f'<div class="panel-dark dark-bars"><p style="margin:0 0 14px;color:var(--mint);font-size:13.5px;font-weight:600">'
                f'Appartements, prix médian au m², {e(feature.facts["period"]["label"])}</p>{bars(feature.facts["zones"])}</div>'
                if feature.kind == "PRIX" and feature.facts else visual(feature))
        feature_html = (f'<a class="feature" href="{e(article_url(feature))}"><div>{tag(feature.kind)}<h2 class="d">{e(feature.title)}</h2>'
                        f'<p>{e(feature.summary or "")}</p><p style="margin-top:18px;color:var(--mint);font-size:14px">'
                        f'{e(date_label(feature.publish_on))} · La rédaction Immo100 · {reading_minutes(feature)} min de lecture</p></div>{side}</a>')
    cards = "".join(card(a) for a in rest)
    empty = '' if articles else '<p class="lead" style="color:var(--text)">Le premier article paraît bientôt.</p>'
    base = immo100.url("journal/")
    body = f"""<div class="wrap">{header()}<main id="contenu" class="page">
<div class="jhead"><div><h1 class="d">Le journal Immo100</h1>
<p class="lead" style="color:var(--text)">Les prix réels des quartiers de Lyon et de Rennes, des guides pour acheter, vendre ou louer, le portrait d'un quartier chaque mois, et une rubrique pour les agences.</p></div>
<nav class="filters" aria-label="Rubriques">{filters}</nav></div>
{feature_html}{f'<div class="jcards">{cards}</div>' if cards else ''}{empty}
{pager(base, page, pages) if not current else ""}
</main></div>"""
    title = "Le journal Immo100 : prix des quartiers, guides et portraits" + (f", page {page}" if page > 1 else "")
    return layout(title=title, description="Les prix réels des quartiers de Lyon et de Rennes (ventes DVF), des guides pour "
                                           "acheter, vendre ou louer, et un portrait de quartier chaque mois.",
                  canonical=base if page == 1 and not current else f"{base}?rubrique={current}" if current else f"{base}?page={page}",
                  body=body, robots="index,follow")


def _kpis(block: dict, facts: dict) -> str:
    items = []
    if block.get("apt"):
        items.append(("Appartements", fmt_m2(block["apt"]["median"]), f"prix médian, {fmt_int(block['apt']['count'])} ventes"))
    if block.get("house"):
        items.append(("Maisons", fmt_m2(block["house"]["median"]), f"prix médian, {fmt_int(block['house']['count'])} ventes"))
    if block.get("trend") is not None:
        items.append(("En un an", fmt_pct(block["trend"]), "appartements, prix médian"))
    items.append(("Ventes publiées", fmt_int(block.get("sales", 0)), facts["period"]["label"]))
    return '<div class="kpis">' + "".join(f'<div class="kpi"><span>{e(a)}</span><b class="d">{e(b)}</b><small>{e(c)}</small></div>'
                                         for a, b, c in items) + "</div>"


def article_page(article: JournalArticle, *, related: list[JournalArticle], agencies: list | None = None,
                 zone_counts: dict | None = None, preview: bool = False) -> str:
    items = [("Immo100", immo100.url()), ("Le journal", immo100.url("journal/")), (KINDS[article.kind], None)]
    crumb_html, crumb_ld = crumbs(items)
    facts = article.facts or {}
    figures = ""
    if article.kind in ("PRIX", "QUARTIER") and facts:
        block = facts.get("zone") if article.kind == "QUARTIER" else facts.get("all")
        if block:
            figures += _kpis(block, facts)
        figures += (f'<figure class="figure"><figcaption>Prix médian des appartements vendus, '
                    f'{"par arrondissement" if facts.get("city") == "lyon" else "par secteur"}</figcaption>'
                    f'{bars(facts["zones"], highlight=article.zone)}<p class="note" style="margin:12px 0 0">Source : Demandes de '
                    f'valeurs foncières (DVF), ventes {e(facts["period"]["label"])}. Calcul Immo100 : prix médian au m², 5 ventes au '
                    f'moins.</p></figure>')
    note = ('<div class="note-box"><b style="color:var(--ink)">Ce n\'est pas une estimation.</b> Ces chiffres viennent des '
            'ventes publiées par l\'État, avec plusieurs mois de retard. Seule une agence peut estimer votre bien.</div>'
            if article.kind in ("PRIX", "QUARTIER") else "")
    sources = ""
    if article.sources:
        links = ", ".join(f'<a href="{e(s["url"])}" rel="noopener" target="_blank">{e(s["label"])}</a>' for s in article.sources)
        sources = f'<p class="note" style="margin-top:20px">Sources : {links}.</p>'
    side = []
    if article.kind == "QUARTIER" and article.zone:
        zone = all_zones()[article.zone]
        rows = "".join(agency_row(a) for a in (agencies or [])[:3])
        side.append(f'<div class="box"><h2 class="d">Les agences de {e(zone["label"])}</h2>'
                    f'<div class="rows" style="margin-top:8px">{rows}</div><a class="btn pine" style="margin-top:16px;width:100%" '
                    f'href="{e(immo100.place_url(article.zone))}">Voir les agences du quartier</a></div>')
    elif article.kind == "PRIX" and article.city in CITIES:
        side.append(f'<div class="box"><h2 class="d">Trouver une agence</h2><p class="muted" style="margin:0 0 14px">Choisissez un '
                    f'quartier de {e(CITIES[article.city]["label"])}.</p>{plan(article.city, zone_counts or {}, light=True, counts=False)}</div>')
    elif article.kind == "AGENCES":  # lot 160 : encadré pour les agences
        facebook = dict(immo100.social_links()).get("Facebook")
        react = (f'<a class="btn line" style="margin-top:10px;width:100%" href="{e(facebook)}" rel="noopener" target="_blank">'
                 f'Réagir sur Facebook</a>' if facebook else "")
        side.append(f'<div class="box agences-box"><h2 class="d">Vous êtes une agence ?</h2><p class="muted" style="margin:0 0 14px">'
                    f'Votre agence a déjà sa fiche sur Immo100. Revendiquez-la gratuitement pour recevoir les demandes de '
                    f'votre quartier.</p><a class="btn pine" style="width:100%" href="{e(immo100.url("agences/"))}">Trouver ma '
                    f'fiche</a>{react}</div>')
    else:
        links = "".join(f'<a class="btn line" style="margin-top:10px;width:100%" href="{e(immo100.place_url(c))}">Les agences de '
                        f'{e(conf["label"])}</a>' for c, conf in CITIES.items())
        side.append(f'<div class="box"><h2 class="d">Trouver une agence</h2>{links}</div>')
    if related:
        side.append('<div class="dark-box"><b class="d" style="font-size:22px">Lire aussi</b>' + "".join(
            f'<a href="{e(article_url(r))}">{e(r.title)}</a>' for r in related[:3]) + "</div>")
    shown = article.published_at or datetime.combine(article.publish_on, dtime(8, 0), tzinfo=immo100.PARIS)
    body = f"""<div class="wrap">{header()}<main id="contenu" class="page">{'<p class="msg err">Aperçu : cet article n\'est pas publié.</p>' if preview else ''}
<div class="article-grid"><article class="article">{crumb_html}{tag(article.kind)}
<h1 class="d">{e(article.title)}</h1>
{f'<p class="chapo">{e(article.summary)}</p>' if article.summary else ''}
<p class="meta">Publié le {e(date_label(article.publish_on))} · La rédaction Immo100 · {reading_minutes(article)} min de lecture</p>
{figures}<div class="prose-a" style="margin-top:30px">{render_body(article.body)}</div>{note}{sources}</article>
<aside class="side">{''.join(side)}</aside></div></main></div>"""
    ld = {"@context": "https://schema.org", "@type": "Article", "headline": article.title,
          "description": article.summary or "", "datePublished": shown.isoformat(),
          "dateModified": (article.updated_at or shown).isoformat(), "image": [image_url(article)],
          "author": {"@type": "Organization", "name": "La rédaction Immo100", "url": immo100.url()},
          "publisher": {"@type": "Organization", "name": "Immo100",
                        "logo": {"@type": "ImageObject", "url": immo100.asset_url("immo100-logo.jpg")}},
          "mainEntityOfPage": article_url(article)}
    return layout(title=f"{article.title} · Le journal Immo100", description=(article.summary or article.title)[:160],
                  canonical=article_url(article), body=body, jsonld=[ld, crumb_ld],
                  robots="noindex,nofollow" if preview else "index,follow")


def rss(articles: list[JournalArticle]) -> str:
    items = "".join(
        f"<item><title>{xml_escape(a.title)}</title><link>{xml_escape(article_url(a))}</link>"
        f"<guid isPermaLink=\"true\">{xml_escape(article_url(a))}</guid><description>{xml_escape(a.summary or '')}</description>"
        f"<pubDate>{datetime.combine(a.publish_on, dtime(8, 0), tzinfo=immo100.PARIS).strftime('%a, %d %b %Y %H:%M:%S %z')}</pubDate>"
        f"<category>{xml_escape(KINDS[a.kind])}</category></item>" for a in articles)
    return (f'<?xml version="1.0" encoding="UTF-8"?><rss version="2.0"><channel><title>Le journal Immo100</title>'
            f'<link>{xml_escape(immo100.url("journal/"))}</link><description>Prix des quartiers, guides et portraits de '
            f'quartier à Lyon et à Rennes.</description><language>fr</language>{items}</channel></rss>')
