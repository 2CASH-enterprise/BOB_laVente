"""
Lot 181 — pages « Prix au m² » d'Immo100 (maquette « Lot AA ») : /prix-m2/, /prix-m2/{ville}/, /prix-m2/{quartier}/.

Référencement : titre et description avec les vrais chiffres, fil d'Ariane et jeu de données (schema.org Dataset)
avec la source, la licence et la période ; liens vers les agences et le journal du quartier ; graphique dessiné en
HTML/SVG dans la page (aucun script). Aucun chiffre sous 20 ventes ; jamais le mot « estimation » pour un prix.
"""
from app.services import immo100, immo100_prices as prices
from app.services.immo100_pages import CITIES, all_zones, agency_row, crumbs, e, header, layout

SOURCE_URL = "https://www.data.gouv.fr/datasets/demandes-de-valeurs-foncieres-geolocalisees"
LICENCE_URL = "https://www.etalab.gouv.fr/licence-ouverte-open-licence/"
CSS = """<style>
.pm-keys{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:18px;margin-top:28px;align-items:start}
.pm-card{background:#fff;border:1px solid var(--line);border-radius:18px;padding:22px 24px}
.pm-card h2{font-size:clamp(21px,2vw,25px);margin:0 0 6px}
.pm-big{font-size:clamp(36px,4vw,46px);font-weight:800;color:var(--pine);line-height:1.05;margin-top:6px}
.pm-big small{font-size:.45em}
.pm-sell{background:var(--pine);color:#fff;border-color:var(--pine)}.pm-sell .btn{margin-top:16px}
.pm-sell p{color:var(--mint);margin:0;font-size:14px;font-weight:600}
.pm-grid{display:grid;grid-template-columns:minmax(0,1fr) 400px;gap:18px;margin-top:22px;align-items:start}
.pm-col{display:flex;flex-direction:column;gap:18px;min-width:0}
.pm-table{border-collapse:collapse;width:100%;font-size:15px}
.pm-table th{font-size:13px;color:var(--stone);font-weight:600;text-align:left;padding:10px 12px;border-bottom:1px solid var(--line)}
.pm-table td{padding:11px 12px;border-bottom:1px solid #E3EAE6}
.pm-table .n{text-align:right;font-variant-numeric:tabular-nums;white-space:nowrap}
.pm-table tr.me td{font-weight:700;background:var(--mist)}
.pm-bars svg{max-width:100%;height:auto}
.pm-side .row{grid-template-columns:1fr auto}.pm-side .row .where,.pm-side .row .go{display:none}
.pm-cities{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:18px;margin-top:28px}
@media(max-width:1000px){.pm-grid{grid-template-columns:1fr}.pm-keys{grid-template-columns:1fr 1fr}}
@media(max-width:640px){.pm-keys,.pm-cities{grid-template-columns:1fr}.pm-card{padding:18px}.pm-table td,.pm-table th{padding:9px 6px;font-size:14px}}
</style>"""


def m2(value: int | None) -> str:
    return f"{immo100.euros(value)}/m²" if value else "—"


def trend_text(value: float | None) -> str:
    if value is None:
        return ""
    sign = "+" if value > 0 else ""
    return f"{sign}{value:.1f}".replace(".", ",") + " % sur un an"


def place_name(zone: dict) -> str:
    """« Lyon 3e (69003) » ; « Rennes 35000 » (le code postal est déjà dans le nom)."""
    return zone["label"] if zone["postal_code"] in zone["label"] else f"{zone['label']} ({zone['postal_code']})"


def url(slug: str | None = None) -> str:
    return immo100.url(f"prix-m2/{slug}/" if slug else "prix-m2/")


def dataset_ld(name: str, description: str, canonical: str, data: dict) -> dict:
    return {"@context": "https://schema.org", "@type": "Dataset", "name": name, "description": description,
            "url": canonical, "isAccessibleForFree": True, "license": LICENCE_URL, "isBasedOn": SOURCE_URL,
            "creator": {"@type": "Organization", "name": "Immo100", "url": immo100.url()},
            "temporalCoverage": f"{data['period']['from'].isoformat()}/{data['period']['to'].isoformat()}",
            "spatialCoverage": {"@type": "Place", "name": f"{name.replace('Prix au m² à ', '')}, France"},
            "dateModified": data["updated"].isoformat()}


def _kind_card(title: str, block: dict) -> str:
    if block["median"]:
        detail = (f'{block["count"]} ventes · la moitié entre {immo100.euros(block["q1"])} et {immo100.euros(block["q3"])}')
        trend = f'<div style="font-size:14px;margin-top:10px;font-weight:600">{e(trend_text(block["trend"]))}</div>' if block["trend"] is not None else ""
        big = f'{immo100.euros(block["median"])}<small>/m²</small>'
    else:
        detail = (f'{block["count"]} vente{"s" if block["count"] > 1 else ""} : pas assez pour un chiffre fiable '
                  f'({prices.MIN_SALES} au moins)')
        trend, big = "", "—"
    return (f'<div class="pm-card"><div class="muted" style="font-size:14px;font-weight:600">{e(title)}</div>'
            f'<div class="pm-big d">{big}</div><div class="muted" style="font-size:14px;margin-top:4px">{e(detail)}</div>{trend}</div>')


def bars(years: list[dict], kind: str) -> str:
    points = [(y, y[kind]["median"]) for y in years if y[kind]["median"]]
    if len(points) < 2:
        return ""
    top = max(v for _, v in points)
    width, height, gap = 96, 150, 18
    out = []
    for i, (y, v) in enumerate(points):
        h = max(4, round(v / top * height))
        x = i * (width + gap)
        label = f'{y["year"]}{"*" if y["partial"] else ""}'
        color = "#0A4F45" if i == len(points) - 1 else "#9FC4B8"
        out.append(f'<rect x="{x}" y="{height + 22 - h}" width="{width}" height="{h}" rx="6" fill="{color}"/>'
                   f'<text x="{x + width / 2}" y="{height + 16 - h}" text-anchor="middle" font-size="13" fill="#10221D">{e(immo100.euros(v))}</text>'
                   f'<text x="{x + width / 2}" y="{height + 42}" text-anchor="middle" font-size="13" fill="#586A64">{label}</text>')
    total = len(points) * (width + gap) - gap
    partial = [y for y, _ in points if y["partial"]]
    note = ("<p class=\"note\" style=\"margin:6px 0 0\">* Année incomplète dans les données publiées : "
            + " ; ".join(str(y["year"]) for y in partial) + ".</p>") if partial else ""
    what = "appartements" if kind == "APPARTEMENT" else "maisons"
    return (f'<div class="pm-card pm-bars"><h2 class="d">Évolution année par année ({what})</h2>'
            f'<svg viewBox="0 0 {total} {height + 50}" width="{total}" role="img" aria-label="Prix médian au m² des {what}, '
            f'par année">{"".join(out)}</svg>{note}</div>')


def method_card(data: dict) -> str:
    return (f'<div class="pm-card"><h2 class="d">Comment ces prix sont calculés</h2><p style="margin:0;line-height:1.6;font-size:15px">'
            f'Source : « Demandes de valeurs foncières » (DVF), Direction générale des finances publiques, publiées sur '
            f'<a href="{e(SOURCE_URL)}" rel="noopener">data.gouv.fr</a> sous la <a href="{e(LICENCE_URL)}" rel="noopener">Licence Ouverte 2.0</a> ; '
            f'calcul Immo100, chiffres du {e(data["updated"].strftime("%d/%m/%Y"))}. Ventes d\'un seul appartement ou d\'une seule '
            f'maison, surface habitable connue, de {e(data["period"]["label"].removeprefix("de "))}. Le prix au m² est le prix de '
            f'vente divisé par la surface ; la médiane partage les ventes en deux moitiés. Aucun chiffre sous '
            f'{prices.MIN_SALES} ventes, aucune vente affichée une par une. Les ventes sont publiées par l\'État deux fois par '
            f'an, avec environ six mois de retard. Ce n\'est pas une estimation : l\'état, l\'étage, l\'exposition ou les '
            f'travaux changent le prix d\'un bien, que seule une agence peut estimer.</p></div>')


def zone_page(zone_conf: dict, data: dict, agencies: list, articles: list) -> str:
    z = prices.zone_of(data, zone_conf["slug"])
    apt, house = z["APPARTEMENT"], z["MAISON"]
    name = place_name(zone_conf)
    canonical = url(zone_conf["slug"])
    crumb_html, crumb_ld = crumbs([("Immo100", immo100.url()), ("Prix au m²", url()), (data["label"], url(data["city"])),
                                   (zone_conf["label"], None)])
    rooms = "".join(f'<tr><td>{e(r["label"])}</td><td class="n"><b>{e(m2(r["median"]))}</b></td>'
                    f'<td class="n muted">{r["count"]} vente{"s" if r["count"] > 1 else ""}</td></tr>' for r in z["rooms"])
    others = "".join(
        f'<tr class="{"me" if o["slug"] == z["slug"] else ""}"><td>'
        + (e(o["label"]) if o["slug"] == z["slug"] else f'<a href="{e(url(o["slug"]))}">{e(o["label"])}</a>')
        + f'</td><td class="n">{e(m2(o["APPARTEMENT"]["median"]))}</td><td class="n">{e(m2(o["MAISON"]["median"]))}</td>'
          f'<td class="n muted">{o["APPARTEMENT"]["count"] + o["MAISON"]["count"]}</td></tr>' for o in data["zones"])
    city_all = data["all"]
    others += (f'<tr><td>Ensemble de {e(data["label"])}</td><td class="n">{e(m2(city_all["APPARTEMENT"]["median"]))}</td>'
               f'<td class="n">{e(m2(city_all["MAISON"]["median"]))}</td>'
               f'<td class="n muted">{city_all["APPARTEMENT"]["count"] + city_all["MAISON"]["count"]}</td></tr>')
    sentence = prices.compare_sentence(z, data)
    chart = bars(z["years"], "APPARTEMENT") or bars(z["years"], "MAISON")
    rows = "".join(agency_row(a) for a in agencies[:6])
    side_agencies = (f'<div class="pm-card pm-side"><h2 class="d">Les agences de {e(zone_conf["label"])}</h2>'
                     f'<p class="muted" style="margin:0 0 6px;font-size:14px">Les agences vérifiées en premier.</p>'
                     f'<div class="rows">{rows}</div><p style="margin:14px 0 0"><a style="font-weight:700" '
                     f'href="{e(immo100.place_url(zone_conf["slug"]))}">Toutes les agences de {e(zone_conf["label"])}</a></p></div>') if rows else ""
    reads = "".join(f'<a href="{e(immo100.url(f"journal/{a.slug}/"))}" style="display:block;font-weight:600;margin:6px 0">{e(a.title)}</a>'
                    for a in articles[:3])
    side_reads = f'<div class="pm-card"><h2 class="d">À lire</h2>{reads}</div>' if reads else ""
    sell = (f'<div class="pm-card pm-sell"><p>Vous vendez à {e(zone_conf["label"])} ?</p><div class="d" style="font-size:24px;'
            f'font-weight:700;margin-top:8px;line-height:1.2">Un prix médian n\'est pas le prix de votre bien.</div>'
            f'<a class="btn leaf" href="{e(immo100.url("vendre/") + "?zone=" + zone_conf["slug"])}">Faire estimer par une agence du quartier</a></div>')
    body = f"""<div class="wrap">{header()}<main id="contenu" class="page">{crumb_html}
<h1 class="d">Prix au m² à {e(name)}</h1>
<p class="lead" style="color:var(--text)">Prix médians constatés sur les ventes réelles {e(data["period"]["label"])}, d'après les données publiques DVF de la DGFiP. Chiffres du {e(data["updated"].strftime("%d/%m/%Y"))}.</p>
<div class="pm-keys">{_kind_card("Appartements", apt)}{_kind_card("Maisons", house)}{sell}</div>
<div class="pm-grid"><div class="pm-col">
<div class="pm-card"><h2 class="d">Appartements : prix au m² selon le nombre de pièces</h2><p class="muted" style="margin:0 0 8px;font-size:14px">12 derniers mois disponibles. Un chiffre n'est affiché qu'à partir de {prices.MIN_SALES} ventes.</p><table class="pm-table">{rooms}</table></div>
{chart}
<div class="pm-card"><h2 class="d">{e(zone_conf["label"])} et les autres quartiers de {e(data["label"])}</h2><div style="overflow-x:auto"><table class="pm-table"><thead><tr><th>Quartier</th><th class="n">Appartements</th><th class="n">Maisons</th><th class="n">Ventes</th></tr></thead><tbody>{others}</tbody></table></div>{f'<p style="margin:12px 0 0">{e(sentence)}</p>' if sentence else ""}</div>
{method_card(data)}
</div><aside class="pm-col">{side_agencies}{side_reads}<div class="pm-card"><h2 class="d">Les agences du quartier</h2><p style="margin:0;font-size:15px"><a href="{e(immo100.place_url(zone_conf["slug"]))}">Annuaire des agences immobilières de {e(zone_conf["label"])}</a></p></div></aside></div>
</main></div>{CSS}"""
    year = data["end"].year
    title = f"Prix au m² à {name} en {year} · appartements et maisons | Immo100"
    parts = []
    if apt["median"]:
        parts.append(f"appartements {immo100.euros(apt['median'])}/m² ({apt['count']} ventes)")
    if house["median"]:
        parts.append(f"maisons {immo100.euros(house['median'])}/m² ({house['count']} ventes)")
    description = (f"Prix médian au m² à {zone_conf['label']} {data['period']['label']} (DVF) : " + ", ".join(parts) + "."
                   if parts else f"Prix au m² à {zone_conf['label']} : ventes réelles {data['period']['label']} (DVF).")
    description += " Selon le nombre de pièces, évolution et agences du quartier."
    ld = dataset_ld(f"Prix au m² à {zone_conf['label']}", description, canonical, data)
    return layout(title=title, description=description, canonical=canonical, body=body, jsonld=[crumb_ld, ld])


def city_page(data: dict) -> str:
    canonical = url(data["city"])
    crumb_html, crumb_ld = crumbs([("Immo100", immo100.url()), ("Prix au m²", url()), (data["label"], None)])
    rows = "".join(f'<tr><td><a href="{e(url(z["slug"]))}" style="font-weight:600">{e(z["label"])}</a></td>'
                   f'<td class="n"><b>{e(m2(z["APPARTEMENT"]["median"]))}</b></td><td class="n">{e(m2(z["MAISON"]["median"]))}</td>'
                   f'<td class="n muted">{z["APPARTEMENT"]["count"] + z["MAISON"]["count"]}</td>'
                   f'<td class="n"><a href="{e(immo100.place_url(z["slug"]))}">Les agences</a></td></tr>' for z in data["zones"])
    apt = data["all"]["APPARTEMENT"]
    unit = "arrondissement" if data["city"] == "lyon" else "secteur"
    lead_all = (f' Ensemble de {e(data["label"])} : <b style="color:var(--ink)">{e(m2(apt["median"]))}</b> pour les '
                f'appartements, sur {apt["count"]} ventes.') if apt["median"] else ""
    chart = bars(data["all"]["years"], "APPARTEMENT")
    other = "".join(f'<a class="btn line" href="{e(url(slug))}">Prix au m² à {e(c["label"])}</a>' for slug, c in CITIES.items()
                    if slug != data["city"])
    body = f"""<div class="wrap">{header()}<main id="contenu" class="page">{crumb_html}
<h1 class="d">Prix au m² à {e(data["label"])} par {unit}</h1>
<p class="lead" style="color:var(--text)">Prix médians des ventes réelles {e(data["period"]["label"])} (données DVF).{lead_all}</p>
<div class="pm-grid"><div class="pm-col"><div class="pm-card" style="overflow-x:auto"><table class="pm-table"><thead><tr><th>{unit.capitalize()}</th><th class="n">Appartements</th><th class="n">Maisons</th><th class="n">Ventes</th><th></th></tr></thead><tbody>{rows}</tbody></table>
<p class="note" style="margin:10px 0 0">« — » : moins de {prices.MIN_SALES} ventes, pas de chiffre fiable.</p></div>{chart}{method_card(data)}</div>
<aside class="pm-col"><div class="pm-card"><h2 class="d">Vous vendez ?</h2><p style="margin:0 0 12px;font-size:15px">Un prix médian n'est pas le prix de votre bien. Une agence du quartier peut l'estimer.</p><a class="btn pine" href="{e(immo100.url("vendre/"))}">Faire estimer mon bien</a></div>
<div class="pm-card"><h2 class="d">Les agences de {e(data["label"])}</h2><p style="margin:0"><a href="{e(immo100.place_url(data["city"]))}">L'annuaire des agences immobilières de {e(data["label"])}</a></p><div style="display:flex;gap:10px;flex-wrap:wrap;margin-top:14px">{other}</div></div></aside></div>
</main></div>{CSS}"""
    year = data["end"].year
    title = f"Prix au m² à {data['label']} par {unit} en {year} | Immo100"
    description = (f"Prix médian au m² des appartements et des maisons dans chaque {unit} de {data['label']}, ventes réelles "
                   f"{data['period']['label']} (DVF)." + (f" Ensemble de la ville : {immo100.euros(apt['median'])}/m² "
                                                           f"pour les appartements." if apt["median"] else ""))
    ld = dataset_ld(f"Prix au m² à {data['label']}", description, canonical, data)
    return layout(title=title, description=description, canonical=canonical, body=body, jsonld=[crumb_ld, ld])


def index_page(cities: list[dict], regions: list | None = None) -> str:
    canonical = url()
    crumb_html, crumb_ld = crumbs([("Immo100", immo100.url()), ("Prix au m²", None)])
    cards = "".join(
        f'<div class="pm-card"><h2 class="d"><a href="{e(url(d["city"]))}">Prix au m² à {e(d["label"])}</a></h2>'
        f'<p class="muted" style="margin:0 0 10px">Appartements, ensemble de la ville : <b style="color:var(--ink)">'
        f'{e(m2(d["all"]["APPARTEMENT"]["median"]))}</b> · ventes {e(d["period"]["label"])}</p>'
        + "".join(f'<a href="{e(url(z["slug"]))}" style="display:inline-block;margin:4px 12px 4px 0;font-weight:600">{e(z["label"])}</a>'
                  for z in d["zones"]) + "</div>" for d in cities)
    for region, deps in regions or []:  # lot 182
        conf = prices.REGIONS[region]
        cards += (f'<div class="pm-card"><h2 class="d"><a href="{e(url(region))}">Prix au m² en {e(conf["label"])}</a></h2>'
                  f'<p class="muted" style="margin:0 0 10px">{sum(len(d["communes"]) for d in deps)} communes · ventes '
                  f'{e(deps[0]["period"]["label"])}</p>'
                  + "".join(f'<a href="{e(url(d["slug"]))}" style="display:inline-block;margin:4px 12px 4px 0;font-weight:600">'
                            f'{e(d["label"])}</a>' for d in deps) + "</div>")
    if not cards:
        cards = '<div class="pm-card"><p style="margin:0">Les prix sont en cours de chargement. Revenez dans quelques heures.</p></div>'
    body = f"""<div class="wrap">{header()}<main id="contenu" class="page">{crumb_html}
<h1 class="d">Prix au m², quartier par quartier</h1>
<p class="lead" style="color:var(--text)">Les prix médians constatés sur les ventes réelles publiées par l'État (DVF), quartier par quartier à Lyon et à Rennes, et commune par commune en Bretagne. Des chiffres, pas des estimations.</p>
<div class="pm-cities">{cards}</div></main></div>{CSS}"""
    description = ("Prix au m² des appartements et des maisons à Lyon, à Rennes et dans toute la Bretagne : prix médians "
                   "des ventes réelles (DVF), quartier par quartier et commune par commune.")
    return layout(title="Prix au m² à Lyon, Rennes et en Bretagne | Immo100", description=description,
                  canonical=canonical, body=body, jsonld=[crumb_ld])


# --- Lot 182 : Bretagne (région, départements, communes) ------------------------------------------------------------

WAITLIST_SCRIPT = """<script>(function(){var f=document.getElementById('pm-wait');if(!f)return;var box=f.querySelector('.msg'),b=f.querySelector('button');
f.addEventListener('submit',function(ev){ev.preventDefault();var o={};new FormData(f).forEach(function(v,k){o[k]=v;});o.consent=f.querySelector('[name=consent]').checked;b.disabled=true;
fetch(%(api)s+'liste-attente',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(o)}).then(function(r){return r.json().catch(function(){return {};}).then(function(j){return {ok:r.ok,j:j};});})
.then(function(res){b.disabled=false;box.hidden=false;var d=res.j.detail||{};box.className='msg '+(res.ok?'ok':'err');box.textContent=res.ok?res.j.message:(d.message||'Envoi impossible. Réessayez dans un instant.');if(res.ok){f.querySelectorAll('input,button').forEach(function(x){x.disabled=true;});}})
.catch(function(){b.disabled=false;box.hidden=false;box.className='msg err';box.textContent='Envoi impossible. Vérifiez votre connexion et réessayez.';});});})();</script>"""
WAIT_CSS = """<style>.pm-wait label{display:flex;flex-direction:column;gap:4px;font-size:13.5px;font-weight:600;color:var(--mint);margin-top:10px}
.pm-wait input[type=text],.pm-wait input[type=email]{font:inherit;padding:10px 12px;border-radius:10px;border:0}
.pm-wait .check{flex-direction:row;align-items:flex-start;gap:8px;font-weight:500;font-size:12.5px;line-height:1.45}
.pm-wait .btn{margin-top:12px}.pm-wait .hp{position:absolute;left:-9999px}.pm-wait .msg{margin:10px 0 0;font-size:14px;color:#fff}
.pm-wait .msg.err{color:#FFD7D0}</style>"""


def region_url(region: str) -> str:
    return url(region)


def waitlist_card(commune: dict) -> str:
    return (f'<form class="pm-card pm-sell pm-wait" id="pm-wait" novalidate><p>Vous êtes une agence à {e(commune["label"])} ?</p>'
            f'<div class="d" style="font-size:23px;font-weight:700;margin-top:8px;line-height:1.2">Immo100 arrive bientôt dans votre ville.</div>'
            f'<input type="hidden" name="commune" value="{e(commune["code"])}">'
            f'<label>Nom de l\'agence<input type="text" name="agency_name" maxlength="120" required autocomplete="organization"></label>'
            f'<label>E-mail professionnel<input type="email" name="email" maxlength="255" required autocomplete="email"></label>'
            f'<label class="hp" aria-hidden="true">Site<input type="text" name="website" tabindex="-1" autocomplete="off"></label>'
            f'<label class="check"><input type="checkbox" name="consent" required><span>J\'accepte qu\'Immo100 me prévienne par e-mail '
            f'de l\'ouverture de ma ville. <a href="{e(immo100.url("confidentialite/"))}" style="color:#fff">Vos données</a></span></label>'
            f'<button class="btn leaf" type="submit">Être prévenue à l\'ouverture</button><p class="msg" hidden role="status"></p></form>')


def commune_page(commune: dict, data: dict, others: list[dict]) -> str:
    apt, house = commune["APPARTEMENT"], commune["MAISON"]
    name = commune["label"] + (f' ({commune["postal_code"]})' if commune["postal_code"] else "")
    canonical = url(commune["slug"])
    crumb_html, crumb_ld = crumbs([("Immo100", immo100.url()), ("Prix au m²", url()),
                                   (data["region_label"], region_url(data["region"])), (data["label"], url(data["slug"])),
                                   (commune["label"], None)])
    rooms = "".join(f'<tr><td>{e(r["label"])}</td><td class="n"><b>{e(m2(r["median"]))}</b></td>'
                    f'<td class="n muted">{r["count"]} vente{"s" if r["count"] > 1 else ""}</td></tr>' for r in commune["rooms"])
    chart = bars(commune["years"], "APPARTEMENT") or bars(commune["years"], "MAISON")
    sentence = prices.commune_sentence(commune, data)
    links = "".join(f'<a href="{e(url(o["slug"]))}" style="display:block;font-weight:600;margin:5px 0">{e(o["label"])}</a>'
                    for o in others[:8])
    compare = (f'<div class="pm-card"><h2 class="d">{e(commune["label"])} et le département</h2><table class="pm-table">'
               f'<thead><tr><th></th><th class="n">Appartements</th><th class="n">Maisons</th></tr></thead><tbody>'
               f'<tr class="me"><td>{e(commune["label"])}</td><td class="n">{e(m2(apt["median"]))}</td><td class="n">{e(m2(house["median"]))}</td></tr>'
               f'<tr><td><a href="{e(url(data["slug"]))}">{e(data["label"])}</a></td><td class="n">{e(m2(data["all"]["APPARTEMENT"]["median"]))}</td>'
               f'<td class="n">{e(m2(data["all"]["MAISON"]["median"]))}</td></tr></tbody></table>'
               + (f'<p style="margin:12px 0 0">{e(sentence)}</p>' if sentence else "") + '</div>')
    room_card = (f'<div class="pm-card"><h2 class="d">Appartements : prix au m² selon le nombre de pièces</h2><p class="muted" style="margin:0 0 8px;'
                 f'font-size:14px">12 derniers mois disponibles. Un chiffre n\'est affiché qu\'à partir de {prices.MIN_SALES} ventes.</p>'
                 f'<table class="pm-table">{rooms}</table></div>') if apt["count"] else ""
    body = f"""<div class="wrap">{header()}<main id="contenu" class="page">{crumb_html}
<h1 class="d">Prix au m² à {e(name)}</h1>
<p class="lead" style="color:var(--text)">Prix médians constatés sur les ventes réelles {e(data["period"]["label"])}, d'après les données publiques DVF de la DGFiP. Chiffres du {e(data["updated"].strftime("%d/%m/%Y"))}.</p>
<div class="pm-keys">{_kind_card("Appartements", apt)}{_kind_card("Maisons", house)}{waitlist_card(commune)}</div>
<div class="pm-grid"><div class="pm-col">{room_card}{chart}{method_card(data)}</div>
<aside class="pm-col">{compare}<div class="pm-card"><h2 class="d">Autres communes</h2>{links}<a href="{e(url(data["slug"]))}" style="display:block;font-weight:700;margin:12px 0 0">Toutes les communes : {e(data["label"])}</a></div></aside></div>
</main></div>{CSS}{WAIT_CSS}""" + WAITLIST_SCRIPT % {"api": json_str(immo100.api_url())}
    parts = []
    if apt["median"]:
        parts.append(f"appartements {immo100.euros(apt['median'])}/m² ({apt['count']} ventes)")
    if house["median"]:
        parts.append(f"maisons {immo100.euros(house['median'])}/m² ({house['count']} ventes)")
    description = (f"Prix médian au m² à {commune['label']} {data['period']['label']} (DVF) : " + ", ".join(parts)
                   + ". Prix selon le nombre de pièces, évolution et comparaison avec le département.")
    title = f"Prix au m² à {name} en {data['end'].year} · appartements et maisons | Immo100"
    ld = dataset_ld(f"Prix au m² à {commune['label']}", description, canonical, data)
    return layout(title=title, description=description, canonical=canonical, body=body, jsonld=[crumb_ld, ld])


def json_str(value: str) -> str:
    import json

    return json.dumps(value)


DEP_SCRIPT = """<script>(function(){var q=document.getElementById('pm-q'),t=document.getElementById('pm-communes');if(!q||!t)return;
var rows=Array.prototype.slice.call(t.tBodies[0].rows);function norm(s){return s.normalize('NFD').replace(/[\\u0300-\\u036f]/g,'').toLowerCase();}
q.addEventListener('input',function(){var v=norm(q.value.trim());rows.forEach(function(r){r.hidden=v&&norm(r.cells[0].textContent).indexOf(v)<0;});});
document.querySelectorAll('[data-sort]').forEach(function(b){b.addEventListener('click',function(){var az=b.dataset.sort==='az';
document.querySelectorAll('[data-sort]').forEach(function(x){x.setAttribute('aria-pressed',x===b?'true':'false');});
rows.sort(function(a,c){return az?a.cells[0].textContent.localeCompare(c.cells[0].textContent,'fr'):(+c.dataset.n)-(+a.dataset.n);});
rows.forEach(function(r){t.tBodies[0].appendChild(r);});});});})();</script>"""
DEP_CSS = """<style>.pm-tools{display:flex;gap:10px;flex-wrap:wrap;align-items:center;margin:0 0 10px}
.pm-tools button{font:inherit;font-weight:700;font-size:14px;border-radius:10px;padding:8px 14px;border:1.5px solid var(--pine);background:#fff;color:var(--pine);cursor:pointer}
.pm-tools button[aria-pressed=true]{background:var(--pine);color:#fff}.pm-tools input{margin-left:auto;font:inherit;padding:8px 12px;border:1px solid var(--line);border-radius:10px;min-width:220px}</style>"""


def _without(n: int) -> str:
    if not n:
        return ""
    if n == 1:
        return f"1 autre commune a moins de {prices.MIN_SALES} ventes sur 12 mois et n'a pas de page."
    return f"{n} autres communes ont moins de {prices.MIN_SALES} ventes sur 12 mois et n'ont pas de page."


def department_page(data: dict) -> str:
    canonical = url(data["slug"])
    crumb_html, crumb_ld = crumbs([("Immo100", immo100.url()), ("Prix au m²", url()),
                                   (data["region_label"], region_url(data["region"])), (data["label"], None)])
    rows = "".join(f'<tr data-n="{c["APPARTEMENT"]["count"] + c["MAISON"]["count"]}"><td><a href="{e(url(c["slug"]))}" '
                   f'style="font-weight:600">{e(c["label"])}</a></td><td class="n"><b>{e(m2(c["APPARTEMENT"]["median"]))}</b></td>'
                   f'<td class="n">{e(m2(c["MAISON"]["median"]))}</td><td class="n muted">{c["APPARTEMENT"]["count"] + c["MAISON"]["count"]}</td></tr>'
                   for c in data["communes"])
    all_ = data["all"]
    total = all_["APPARTEMENT"]["count"] + all_["MAISON"]["count"]
    n = len(data["communes"])
    chart = bars(all_["years"], "MAISON") or bars(all_["years"], "APPARTEMENT")
    body = f"""<div class="wrap">{header()}<main id="contenu" class="page">{crumb_html}
<h1 class="d">Prix au m² en {e(data["label"])} ({e(data["code"])})</h1>
<p class="lead" style="color:var(--text)">{n} commune{"s" if n > 1 else ""} avec assez de ventes pour un chiffre fiable, ventes réelles {e(data["period"]["label"])} (DVF).</p>
<div class="pm-grid"><div class="pm-col"><div class="pm-card"><div class="pm-tools"><button type="button" data-sort="n" aria-pressed="true">Par nombre de ventes</button><button type="button" data-sort="az" aria-pressed="false">De A à Z</button><input id="pm-q" type="search" placeholder="Chercher une commune" aria-label="Chercher une commune"></div>
<div style="overflow-x:auto"><table class="pm-table" id="pm-communes"><thead><tr><th>Commune</th><th class="n">Appartements</th><th class="n">Maisons</th><th class="n">Ventes</th></tr></thead><tbody>{rows}</tbody></table></div>
<p class="note" style="margin:10px 0 0">« — » : moins de {prices.MIN_SALES} ventes pour ce type de bien. {_without(data["without_page"])}</p></div>{chart}{method_card(data)}</div>
<aside class="pm-col"><div class="pm-card"><h2 class="d">Ensemble du département</h2><p style="margin:0 0 6px">Appartements : <b>{e(m2(all_["APPARTEMENT"]["median"]))}</b></p><p style="margin:0 0 6px">Maisons : <b>{e(m2(all_["MAISON"]["median"]))}</b></p><p class="muted" style="font-size:14px;margin:0">{total} ventes</p></div>
<div class="pm-card"><h2 class="d">{e(data["region_label"])}</h2><a href="{e(region_url(data["region"]))}" style="font-weight:700">Les prix des autres départements</a></div></aside></div>
</main></div>{CSS}{DEP_CSS}{DEP_SCRIPT}"""
    description = (f"Prix médian au m² des appartements et des maisons dans les {n} communes de {data['label']} "
                   f"({data['code']}), ventes réelles {data['period']['label']} (DVF). Ensemble du département : "
                   f"{m2(all_['MAISON']['median'])} pour les maisons.")
    title = f"Prix au m² en {data['label']} ({data['code']}) par commune en {data['end'].year} | Immo100"
    ld = dataset_ld(f"Prix au m² en {data['label']}", description, canonical, data)
    return layout(title=title, description=description, canonical=canonical, body=body, jsonld=[crumb_ld, ld])


def region_page(region: str, deps: list[dict], featured: list[tuple[str, str]]) -> str:
    conf = prices.REGIONS[region]
    canonical = region_url(region)
    crumb_html, crumb_ld = crumbs([("Immo100", immo100.url()), ("Prix au m²", url()), (conf["label"], None)])
    rows = "".join(f'<tr><td><a href="{e(url(d["slug"]))}" style="font-weight:600">{e(d["label"])} ({e(d["code"])})</a></td>'
                   f'<td class="n"><b>{e(m2(d["all"]["APPARTEMENT"]["median"]))}</b></td><td class="n">{e(m2(d["all"]["MAISON"]["median"]))}</td>'
                   f'<td class="n muted">{d["all"]["APPARTEMENT"]["count"] + d["all"]["MAISON"]["count"]}</td>'
                   f'<td class="n muted">{len(d["communes"])} communes</td></tr>' for d in deps)
    period = deps[0]["period"]["label"] if deps else ""
    feat = "".join(f'<a href="{e(link)}" style="display:block;font-weight:600;margin:6px 0">{e(label)}</a>' for label, link in featured)
    body = f"""<div class="wrap">{header()}<main id="contenu" class="page">{crumb_html}
<h1 class="d">Prix au m² en {e(conf["label"])}</h1>
<p class="lead" style="color:var(--text)">Prix médians des ventes réelles {e(period)} (DVF), département par département et commune par commune.</p>
<div class="pm-grid"><div class="pm-col"><div class="pm-card" style="overflow-x:auto"><table class="pm-table"><thead><tr><th>Département</th><th class="n">Appartements</th><th class="n">Maisons</th><th class="n">Ventes</th><th class="n">Pages</th></tr></thead><tbody>{rows}</tbody></table>
<p class="note" style="margin:10px 0 0">« Pages » : communes avec au moins {prices.MIN_SALES} ventes sur 12 mois.</p></div>{method_card(deps[0]) if deps else ""}</div>
<aside class="pm-col"><div class="pm-card"><h2 class="d">Les plus recherchées</h2>{feat}</div></aside></div>
</main></div>{CSS}"""
    description = (f"Prix au m² en {conf['label']} : prix médians des appartements et des maisons par département et par "
                   f"commune, ventes réelles {period} (DVF).")
    return layout(title=f"Prix au m² en {conf['label']} par département et par commune | Immo100", description=description,
                  canonical=canonical, body=body, jsonld=[crumb_ld])
