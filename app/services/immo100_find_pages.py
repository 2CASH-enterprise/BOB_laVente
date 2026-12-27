"""
Lot 144 — pages « Que cherchez-vous ? » : résultats (carrousel des biens des agences vérifiées, prix du quartier,
agences du quartier, alerte par e-mail) et parcours vendeur (questions, prix du quartier, 3 agences au plus).
"""
import json

from app.services import immo100, immo100_search as find
from app.services.immo100_pages import agency_row, ask_form, e, estimate_box, header, layout, plural
from app.services.immo100_sirene import CITIES, all_zones

DELAY_LABELS = {"VITE": "Dès que possible", "MOIS": "Dans 3 à 6 mois", "INFO": "Je me renseigne"}


def _prices(prices: dict | None, label: str | None) -> str:
    if not prices or not label:
        return ""
    figs = "".join(f'<div><b class="d">{e(immo100.euros(p["median_m2"]))}/m²</b><span>{t}, {p["count"]} ventes</span></div>'
                   for k, t in (("APPARTEMENT", "appartements"), ("MAISON", "maisons")) if (p := prices.get(k)))
    first = min(p["first"] for p in prices.values())
    last = max(p["last"] for p in prices.values())
    return (f'<div class="box-w"><h2 class="d">Les prix à {e(label)}</h2><p class="muted" style="margin:0;font-size:14px">Ventes '
            f'publiées par l\'État de {first.strftime("%m/%Y")} à {last.strftime("%m/%Y")}. Ce n\'est pas une estimation.</p>'
            f'<div class="figs">{figs}</div></div>')


def _criteria_bar(c: dict, q: str | None) -> str:
    base = immo100.url("biens/")
    parts = []
    for key, label, value in find.chips(c):
        href = f"{base}?{find.to_query(find.without(c, key, value))}"
        parts.append(f'<a href="{e(href)}" aria-label="Retirer : {e(label)}">{e(label)} <b aria-hidden="true">×</b></a>')
    return f'<div class="crit"><span class="muted" style="margin-right:4px">Compris :</span>{"".join(parts) or "<span class=muted>aucun critère</span>"}</div>'


def _add_form(c: dict, q: str | None) -> str:
    """Ajouter ou changer un critère sans réécrire la phrase."""
    hidden = "".join(f'<input type="hidden" name="{k}" value="{e(v)}">' for k, v in
                     ((k, c[k]) for k in ("projet", "type", "zone", "budget", "pieces", "surface") if c.get(k)))
    if c.get("options"):
        hidden += f'<input type="hidden" name="options" value="{e(",".join(c["options"]))}">'
    zones = "".join(f'<option value="{e(s)}"{" selected" if c.get("zone") == s else ""}>{e(z["label"])}</option>'
                    for s, z in all_zones().items())
    cities = "".join(f'<option value="{e(s)}"{" selected" if c.get("zone") == s else ""}>{e(v["label"])} (toute la ville)</option>'
                     for s, v in CITIES.items())
    return (f'<details style="margin-top:10px"><summary class="linkbtn" style="display:inline">Ajouter ou changer un critère</summary>'
            f'<form action="{e(immo100.url("biens/"))}" method="get" class="box-w" style="margin-top:10px;display:grid;'
            f'grid-template-columns:repeat(auto-fit,minmax(160px,1fr));gap:10px">{hidden}'
            f'<label class="field">Projet<select name="projet"><option value="ACHAT"{" selected" if c.get("projet") == "ACHAT" else ""}>Acheter</option>'
            f'<option value="LOCATION"{" selected" if c.get("projet") == "LOCATION" else ""}>Louer</option></select></label>'
            f'<label class="field">Quartier<select name="zone"><option value="">Lyon et Rennes</option>{cities}{zones}</select></label>'
            f'<label class="field">Budget maximum (€)<input name="budget" inputmode="numeric" value="{e(c.get("budget") or "")}"></label>'
            f'<label class="field">Pièces (au moins)<input name="pieces" inputmode="numeric" value="{e(c.get("pieces") or "")}"></label>'
            f'<label class="field">Surface (m², au moins)<input name="surface" inputmode="numeric" value="{e(c.get("surface") or "")}"></label>'
            f'<button class="btn pine" type="submit" style="align-self:end">Mettre à jour</button></form></details>')


ALERT_SCRIPT = """<script>(function(){
  var f=document.getElementById('alert'); if(!f) return; var box=f.querySelector('.msg');
  f.addEventListener('submit',function(ev){ ev.preventDefault(); var b=f.querySelector('button[type=submit]'); b.disabled=true;
    fetch(%(api)s+'alertes',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({criteria:%(crit)s,
      email:f.email.value,consent:f.consent.checked,website:f.website.value})})
    .then(function(r){return r.json().catch(function(){return {};}).then(function(j){return {ok:r.ok,j:j};});})
    .then(function(res){ box.hidden=false; var d=res.j.detail||{};
      if(!res.ok){box.className='msg err';box.textContent=d.message||'Envoi impossible.';b.disabled=false;return;}
      box.className='msg ok'; box.textContent=res.j.message; f.querySelectorAll('input,button').forEach(function(x){x.disabled=true;}); })
    .catch(function(){box.hidden=false;box.className='msg err';box.textContent='Envoi impossible. Vérifiez votre connexion.';b.disabled=false;});
  });
})();</script>"""


def _alert_form(c: dict) -> str:
    return (f'<form id="alert" class="note-box" novalidate style="margin-top:22px"><b style="color:var(--ink)">Recevoir les nouveaux biens par '
            f'e-mail.</b> Un e-mail seulement quand un bien d\'une agence vérifiée correspond à cette recherche ; arrêt en un clic, '
            f'fin automatique au bout de 6 mois.<div class="two" style="margin-top:12px;align-items:end"><label class="field">Votre e-mail'
            f'<input name="email" type="email" maxlength="255" autocomplete="email" required></label>'
            f'<button class="btn pine" type="submit" style="margin-bottom:10px">Créer l\'alerte</button></div>'
            f'<label class="check" style="margin:0"><input type="checkbox" name="consent" required><span>J\'accepte de recevoir ces '
            f'e-mails. Je confirmerai mon adresse avec le lien reçu.</span></label>'
            f'<div class="trap" aria-hidden="true"><label>Site<input name="website" tabindex="-1" autocomplete="off"></label></div>'
            f'<div class="msg" role="status" hidden></div></form>'
            + ALERT_SCRIPT % {"api": json.dumps(immo100.api_url()), "crit": json.dumps(c)})


def results_page(c: dict, q: str | None, items: list[dict], prices: dict | None, agencies: list, agency_total: int) -> str:
    zone = c.get("zone")
    label = find.zone_label(zone)
    cards = "".join(
        f'<article class="lcard"><div class="ph">{f"""<img src="{e(i["image"])}" alt="" loading="lazy">""" if i.get("image") else "Photo à venir"}</div>'
        f'<div class="t"><b class="d">{e(i["price"])}</b><span>{e(i["title"])}</span><span class="ag">{e(i["agency"])} · '
        f'<strong style="color:var(--pine)">Agence vérifiée</strong></span><div class="acts"><a class="btn pine" href="{e(i["visit_url"])}">'
        f'Demander une visite</a><a class="btn line" href="{e(i["agency_url"])}">Voir l\'agence</a></div></div></article>' for i in items)
    if items:
        found = (f'<div class="list-head"><h1 class="d" style="margin:0;font-size:clamp(28px,3.4vw,38px);font-weight:800">'
                 f'{plural(len(items), "bien")} {"correspondent" if len(items) > 1 else "correspond"}</h1><span class="muted">Biens '
                 f'des agences vérifiées · les plus récents d\'abord</span></div><div class="carousel" tabindex="0" '
                 f'aria-label="Biens trouvés">{cards}</div>')
    else:
        found = (f'<h1 class="d" style="margin:30px 0 6px;font-size:clamp(28px,3.4vw,38px);font-weight:800">Aucun bien ne correspond '
                 f'pour l\'instant</h1><p class="lead" style="color:var(--text);margin-top:6px">Immo100 ne montre que les biens des agences '
                 f'vérifiées. {"Les agences " + ("de " if zone in CITIES else "du quartier ") + e(label) + " peuvent avoir ce que vous cherchez : écrivez-leur." if label else "Choisissez un quartier pour voir ses agences."}</p>')
    rows = "".join(agency_row(a) for a in agencies[:5])
    side = ""
    if label:
        link = immo100.place_url(zone)
        side = (f'<div class="box-g"><h2 class="d">Les agences à {e(label)}</h2>'
                f'<p style="margin:0 0 12px;font-size:14px">{plural(agency_total, "agence")} à {e(label)}. Écrivez-leur, même sans bien en ligne.</p>'
                f'<a class="btn leaf" style="width:auto;padding:0 18px" href="{e(link)}">Voir les agences</a></div>')
    panels = f'<div class="two-panels">{_prices(prices, label)}{side}</div>' if (prices or side) else ""
    agencies_html = (f'<div class="list-head"><h2 class="d">Agences à {e(label)}</h2><a href="{e(immo100.place_url(zone))}">Toutes les agences</a></div>'
                     f'<div class="rows">{rows}</div>' if rows and label else "")
    body = f"""<div class="wrap">{header()}<main id="contenu" class="page">
<div style="background:var(--pine);border-radius:24px;padding:18px 18px 4px">{ask_form(q or "", c.get("projet") or "ACHAT")}</div>
{_criteria_bar(c, q)}{_add_form(c, q)}{found}{panels}{agencies_html}{_alert_form(c)}</main></div>"""
    return layout(title=f"Biens à {label} · Immo100" if label else "Biens des agences vérifiées · Immo100",
                  description="Les biens des agences immobilières vérifiées de Lyon et de Rennes.",
                  canonical=immo100.url("biens/"), body=body, robots="noindex,follow")


SELLER_SCRIPT = """<script>(function(){
  var f=document.getElementById('estimate'); if(!f) return; var box=f.querySelector('.msg'), boxes=f.querySelectorAll('input[name=agency]');
  function sync(){ var n=f.querySelectorAll('input[name=agency]:checked').length;
    boxes.forEach(function(x){ x.disabled = !x.checked && n>=3; });
    f.querySelector('button[type=submit]').textContent = n>1 ? 'Envoyer aux '+n+' agences choisies' : 'Envoyer à l\\u2019agence choisie'; }
  boxes.forEach(function(x){ x.addEventListener('change', sync); }); sync();
  f.addEventListener('submit',function(ev){ ev.preventDefault(); var b=f.querySelector('button[type=submit]'); b.disabled=true;
    var chosen=[].map.call(f.querySelectorAll('input[name=agency]:checked'),function(x){return x.value;});
    fetch(%(api)s+'estimations',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({agencies:chosen,
      details:%(details)s,name:f.name.value,email:f.email.value,phone:f.phone.value,message:f.message.value,consent:f.consent.checked,website:f.website.value})})
    .then(function(r){return r.json().catch(function(){return {};}).then(function(j){return {ok:r.ok,j:j};});})
    .then(function(res){ box.hidden=false; var d=res.j.detail||{};
      if(!res.ok){box.className='msg err';box.textContent=d.message||'Envoi impossible.';b.disabled=false;
        var x=d.field&&f.querySelector('[name='+d.field+']'); if(x) x.focus(); return;}
      box.className='msg ok'; box.textContent=res.j.message; f.querySelectorAll('input,textarea,button').forEach(function(x){x.disabled=true;}); })
    .catch(function(){box.hidden=false;box.className='msg err';box.textContent='Envoi impossible. Vérifiez votre connexion.';b.disabled=false;});
  });
})();</script>"""


def seller_page(details: dict, estimer: bool, prices: dict | None, verified: list, others: list) -> str:
    zone = details.get("zone")
    label = find.zone_label(zone)

    def opts(name, items, current):
        return (f'<fieldset class="opts"><legend>{name}</legend>' + "".join(
            f'<label><input type="radio" name="{name}" value="{e(k)}"{" checked" if str(current) == str(k) else ""} '
            f'onchange="this.form.submit()"><span>{e(v)}</span></label>' for k, v in items) + "</fieldset>")
    zone_opts = "".join(f'<option value="{e(s)}"{" selected" if zone == s else ""}>{e(z["label"])}</option>' for s, z in all_zones().items())
    questions = (f'<form class="box-w" method="get" action="{e(immo100.url("vendre/"))}" style="padding:6px 22px;margin-top:22px">'
                 f'{"<input type=hidden name=objectif value=estimer>" if estimer else ""}'
                 f'<div class="qrow"><span class="muted">Votre bien</span>{opts("type", (("APPARTEMENT", "Appartement"), ("MAISON", "Maison"), ("AUTRE", "Autre")), details.get("type"))}</div>'
                 f'<div class="qrow"><label class="muted" for="z">Où ?</label><select id="z" name="zone" class="field" style="padding:10px 12px;border:1px solid var(--line);border-radius:12px;font:inherit;max-width:320px" onchange="this.form.submit()"><option value="">Choisissez le quartier</option>{zone_opts}</select></div>'
                 f'<div class="qrow"><label class="muted" for="s">Surface</label><span style="display:flex;gap:8px;align-items:center"><input id="s" name="surface" inputmode="numeric" value="{e(details.get("surface") or "")}" style="width:110px;padding:10px 12px;border:1px solid var(--line);border-radius:12px;font:inherit"> m²</span></div>'
                 f'<div class="qrow"><span class="muted">Pièces</span>{opts("pieces", ((1, "1"), (2, "2"), (3, "3"), (4, "4"), (5, "5 et plus")), details.get("pieces"))}</div>'
                 f'<div class="qrow"><span class="muted">Quand ?</span>{opts("delai", tuple(DELAY_LABELS.items()), details.get("delai"))}</div>'
                 f'<div class="qrow"><span></span><button class="btn line" type="submit" style="justify-self:start">Mettre à jour</button></div></form>')
    picks = "".join(f'<label class="pick"><input type="checkbox" name="agency" value="{e(a.slug)}"{" checked" if i < 2 else ""}>'
                    f'<span><b>{e(a.name)}</b><small>{e(a.address or "")}{(" · " + e(d)) if d else ""}</small></span>'
                    f'<span class="chip ok">Reçoit les demandes d\'estimation</span></label>' for i, (a, d) in enumerate(verified))
    rest = "".join(f'<div class="pick"><span></span><span><b><a href="{e(immo100.agency_url(a))}">{e(a.name)}</a></b><small>{e(a.address or "")}</small></span>'
                   f'<span class="chip">{"Appelez-la : " + e(immo100.phone_label(a.public_phone)) if a.public_phone else "Contactez-la directement"}</span></div>'
                   for a in others[:5])
    if not zone:
        aside = '<aside class="panel"><h2 class="d">Choisissez d\'abord le quartier</h2><p class="muted">Nous vous montrerons ensuite les agences qui peuvent estimer votre bien.</p></aside>'
    elif verified:
        aside = (f'<aside class="panel"><h2 class="d">Choisissez jusqu\'à 3 agences</h2><p class="muted" style="margin:0 0 6px;font-size:14.5px">'
                 f'Les demandes d\'estimation sont transmises aux agences vérifiées sur Immo100. Les autres restent visibles : vous '
                 f'pouvez les contacter directement.</p><form id="estimate" novalidate>{picks}{rest}'
                 f'<div class="two" style="margin-top:14px"><label class="field">Votre prénom<input name="name" maxlength="80" autocomplete="given-name"></label>'
                 f'<label class="field">Votre e-mail<input name="email" type="email" maxlength="255" autocomplete="email"></label></div>'
                 f'<label class="field">Ou votre téléphone<input name="phone" type="tel" maxlength="20" autocomplete="tel" placeholder="06 00 00 00 00"></label>'
                 f'<label class="field">Un mot pour les agences (facultatif)<textarea name="message" maxlength="1000"></textarea></label>'
                 f'<label class="check"><input type="checkbox" name="consent" required><span>J\'accepte que mes coordonnées soient '
                 f'transmises aux agences choisies, pour cette demande seulement.</span></label>'
                 f'<div class="trap" aria-hidden="true"><label>Site<input name="website" tabindex="-1" autocomplete="off"></label></div>'
                 f'<button class="btn leaf" type="submit">Envoyer</button><div class="msg" role="status" hidden></div></form>'
                 f'<p class="note" style="margin:12px 0 0">Le mandat se signe entre vous et l\'agence. Immo100 ne touche aucune commission. '
                 f'Vos coordonnées sont effacées après 6 mois.</p></aside>'
                 + SELLER_SCRIPT % {"api": json.dumps(immo100.api_url()), "details": json.dumps(details)})
    else:
        aside = (f'<aside class="panel"><h2 class="d">Les agences de {e(label)}</h2><p class="muted" style="margin:0 0 6px">Aucune agence de '
                 f'ce quartier n\'a encore revendiqué sa fiche : contactez-les directement.</p>{rest or "<p class=muted>Aucune agence recensée.</p>"}'
                 f'<a class="btn line" style="margin-top:14px" href="{e(immo100.place_url(zone))}">Toutes les agences</a></aside>')
    estimate = estimate_box(prices, details.get("type"), details.get("surface"), label) if zone and prices else ""
    if not estimate and zone and prices and details.get("type") in ("APPARTEMENT", "MAISON"):
        estimate = '<p class="note" style="margin:14px 0 0">Indiquez la surface : nous vous donnons un ordre de grandeur à partir des ventes du quartier.</p>'
    what = "Faire estimer" if estimer else "Vendre"
    kind = {"MAISON": "votre maison", "APPARTEMENT": "votre appartement"}.get(details.get("type"), "votre bien")
    title = f"{what} {kind}" + (f" à {label}" if label else "")
    body = f"""<div class="wrap">{header()}<main id="contenu" class="page"><div class="place-grid"><div>
<h1 class="d">{e(title)}</h1>
<p class="lead" style="color:var(--text)">Quelques questions, puis choisissez jusqu'à 3 agences. Seule une agence peut estimer votre bien.</p>
{questions}{estimate}{('<div style="margin-top:18px">' + _prices(prices, label) + '</div>') if prices else ''}</div>{aside}</div></main></div>"""
    return layout(title=f"{title} · Immo100", description="Trouvez une agence pour estimer et vendre votre bien à Lyon ou à Rennes.",
                  canonical=immo100.url("vendre/"), body=body, robots="noindex,follow")
