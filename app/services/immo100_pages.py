"""
Lot 140 — Immo100 : pages publiques de l'annuaire, écrites par le serveur pour que Google les lise
(agenc-ai.com/immo100/…). Charte du site AgenC'AI (Plus Jakarta Sans, vert #075E54), maquette validée le 20/12.
"""
import json
from html import escape

from app.models.immo100 import DirectoryAgency
from app.services import immo100
from app.services.immo100_sirene import CITIES, all_zones

FAVICONS = ('<link rel="icon" href="/bob/brand/favicon.ico" sizes="any">'
            '<link rel="icon" type="image/png" href="/bob/brand/icone-32.png">'
            '<link rel="apple-touch-icon" href="/bob/brand/apple-touch-icon.png">')

CSS = """
*{box-sizing:border-box}[hidden]{display:none!important}
body{margin:0;background:#F5FCF8;color:#111F18;font-family:'Plus Jakarta Sans',system-ui,sans-serif;font-size:16px;line-height:1.55}
a{color:#075E54}a:hover{color:#111F18}
.wrap{max-width:1120px;margin:0 auto;padding:0 20px}
header.top{background:#075E54;color:#fff}
header.top .wrap{display:flex;align-items:center;gap:12px;min-height:64px}
.logo{display:flex;align-items:center;gap:10px;color:#fff;text-decoration:none}
.logo b{display:block;font-size:19px;font-weight:800;letter-spacing:-.01em}.logo small{display:block;font-size:11px;color:#DCF8C6}
.mark{width:36px;height:36px;border-radius:11px;background:#25D366;display:flex;align-items:center;justify-content:center;flex:0 0 36px}
.top nav{margin-left:auto;display:flex;gap:18px;font-size:14px;font-weight:600}.top nav a{color:#fff;text-decoration:none}
main{padding:22px 0 48px}
.crumbs{font-size:13px;color:#3D5A4F;margin:0 0 6px}.crumbs a{color:#3D5A4F}
h1{margin:0 0 6px;font-size:clamp(26px,5vw,34px);line-height:1.15;font-weight:800;letter-spacing:-.01em}
h2{margin:0 0 12px;font-size:19px;font-weight:800}
.lead{margin:0 0 18px;color:#3D5A4F}
.grid{display:grid;gap:22px;align-items:start}@media(min-width:900px){.grid.two{grid-template-columns:minmax(0,1fr) 320px}}
.card{background:#fff;border:1px solid #C9DDD3;border-radius:18px;padding:18px}
.card.dashed{border-style:dashed;border-color:#9CB8AA}
.chips{display:flex;flex-wrap:wrap;gap:8px;margin:0 0 18px}
.chip{display:inline-flex;gap:6px;align-items:center;text-decoration:none;background:#fff;border:1.5px solid #C9DDD3;color:#111F18;font-size:14px;font-weight:700;padding:7px 14px;border-radius:999px}
.chip.on{background:#075E54;border-color:#075E54;color:#fff}.chip span{font-weight:500;color:inherit;opacity:.8}
.list{display:flex;flex-direction:column;gap:10px}
.row{display:flex;gap:14px;align-items:center;background:#fff;border:1px solid #C9DDD3;border-radius:16px;padding:14px 16px;text-decoration:none;color:#111F18}
.row.dashed{border-style:dashed;border-color:#9CB8AA}.row:hover{border-color:#075E54}
.logo-box{width:48px;height:48px;flex:0 0 48px;border-radius:12px;background:#EEF2F0;display:flex;align-items:center;justify-content:center}
.row .info{flex:1;min-width:0}.row strong{display:block;font-size:16px}.row .meta{font-size:13px;color:#3D5A4F}
.badge{display:inline-block;font-size:12px;font-weight:800;padding:3px 10px;border-radius:999px;background:#F1F3F2;color:#46524C}
.badge.ok{background:#DCF8C6;color:#075E54}
.go{font-size:14px;font-weight:800;color:#075E54;white-space:nowrap}
.pager{display:flex;gap:8px;justify-content:center;margin:18px 0 0;flex-wrap:wrap}
.pager a,.pager span{padding:7px 13px;border-radius:999px;border:1.5px solid #C9DDD3;text-decoration:none;font-weight:700;font-size:14px;background:#fff}
.pager span{background:#075E54;border-color:#075E54;color:#fff}
.note{font-size:12.5px;color:#3D5A4F;line-height:1.55}
.dark{background:#111F18;color:#fff;border-radius:18px;padding:18px}.dark .k{font-size:12px;font-weight:800;letter-spacing:.1em;text-transform:uppercase;color:#DCF8C6;margin:0 0 8px}
.dark p{margin:0 0 12px;color:#E4F6ED;font-size:14.5px}.dark a{color:#A9C2B6}
.btn{display:inline-flex;align-items:center;justify-content:center;width:100%;font:inherit;font-weight:800;font-size:15px;padding:12px 18px;border-radius:999px;border:0;cursor:pointer;text-decoration:none;min-height:46px}
.btn.green{background:#25D366;color:#111F18}.btn.white{background:#fff;color:#075E54}.btn.line{background:#fff;color:#075E54;border:1.5px solid #075E54}
.btn:focus-visible,.chip:focus-visible,a:focus-visible,input:focus-visible,textarea:focus-visible,select:focus-visible{outline:3px solid #25D366;outline-offset:2px}
.facts{display:flex;flex-direction:column;gap:9px;font-size:14.5px;margin:14px 0}
.facts div{display:flex;justify-content:space-between;gap:14px}.facts span{color:#3D5A4F}.facts strong{text-align:right}
.src{margin:0;font-size:12.5px;line-height:1.5;color:#3D5A4F;background:#F5FCF8;border-radius:10px;padding:10px 12px}
label{display:flex;flex-direction:column;gap:6px;font-size:13.5px;font-weight:700;margin:0 0 12px}
input,textarea,select{font:inherit;font-weight:400;font-size:15px;border:1px solid #C9DDD3;border-radius:10px;padding:10px;min-height:44px;background:#fff;color:#111F18;width:100%}
textarea{min-height:90px;resize:vertical}
.check{flex-direction:row;align-items:flex-start;gap:10px;font-weight:500;font-size:13.5px}.check input{width:20px;min-height:20px;margin-top:2px}
.msg{margin:12px 0 0;padding:12px 14px;border-radius:12px;font-size:14.5px}.msg.ok{background:#DCF8C6}.msg.err{background:#FDE7E4;color:#8A1C10}
.trap{position:absolute;left:-9999px;width:1px;height:1px;overflow:hidden}
.price{display:flex;gap:12px;flex-wrap:wrap}.price div{flex:1 1 180px;background:#E4F6ED;border-radius:14px;padding:12px 14px}.price b{display:block;font-size:22px}
.cities{display:grid;gap:14px}@media(min-width:700px){.cities{grid-template-columns:1fr 1fr}}
.city{display:block;text-decoration:none;color:#111F18;background:#fff;border:1px solid #C9DDD3;border-radius:18px;padding:22px}.city b{font-size:24px;display:block}.city:hover{border-color:#075E54}
@media(max-width:560px){.row .go{display:none}.row{gap:12px;padding:12px 14px}.logo-box{width:40px;height:40px;flex-basis:40px}.top nav{gap:12px}}
footer.bottom{border-top:1px solid #C9DDD3;padding:18px 0 32px;font-size:12.5px;color:#3D5A4F}
footer.bottom .wrap{display:flex;flex-wrap:wrap;gap:10px 22px;justify-content:space-between}
"""

MARK = ('<svg width="19" height="19" viewBox="0 0 24 24" fill="none" stroke="#075E54" stroke-width="2.4" '
        'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M3 11l9-7 9 7"></path>'
        '<path d="M5 10v10h14V10"></path></svg>')
BUILDING = ('<svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="#6B7F76" stroke-width="2" '
            'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4 21V5h10v16"></path>'
            '<path d="M14 9h6v12"></path><path d="M8 9h2M8 13h2M8 17h2"></path></svg>')


def e(value) -> str:
    return escape(str(value if value is not None else ""), quote=True)


def layout(*, title: str, description: str, canonical: str, body: str, jsonld: list | None = None,
           robots: str = "index,follow", prev_url: str | None = None, next_url: str | None = None) -> str:
    ld = "".join(f'<script type="application/ld+json">{json.dumps(item, ensure_ascii=False)}</script>'
                 for item in (jsonld or []))
    links = (f'<link rel="prev" href="{e(prev_url)}">' if prev_url else "") + \
            (f'<link rel="next" href="{e(next_url)}">' if next_url else "")
    return f"""<!doctype html>
<html lang="fr">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{e(title)}</title>
<meta name="description" content="{e(description)}">
<meta name="robots" content="{e(robots)}">
<link rel="canonical" href="{e(canonical)}">{links}
<meta property="og:type" content="website"><meta property="og:title" content="{e(title)}">
<meta property="og:description" content="{e(description)}"><meta property="og:url" content="{e(canonical)}">
<meta property="og:site_name" content="Immo100">
{FAVICONS}
<link rel="preconnect" href="https://fonts.googleapis.com">
<link href="https://fonts.googleapis.com/css2?family=Plus+Jakarta+Sans:wght@400;500;600;700;800&amp;display=swap" rel="stylesheet">
<style>{CSS}</style>{ld}
</head>
<body>
<header class="top"><div class="wrap">
<a class="logo" href="{e(immo100.url())}"><span class="mark">{MARK}</span><span><b>Immo100</b><small>l'annuaire des agences immobilières</small></span></a>
<nav aria-label="Villes">{"".join(f'<a href="{e(immo100.place_url(slug))}">{e(conf["label"])}</a>' for slug, conf in CITIES.items())}</nav>
</div></header>
<main><div class="wrap">
{body}
</div></main>
<footer class="bottom"><div class="wrap">
<span>Immo100 ne vend pas de biens et ne touche aucune commission. Aucune agence ne paie pour être classée devant une autre.
Fiches non revendiquées : données Sirene (Insee), licence ouverte.</span>
<span><a href="{e(immo100.url('classement/'))}">Comment nous classons les agences</a> · Édité par AgenC'AI ·
<a href="{e(immo100.site_root())}/legal/mentions-legales.html">Mentions légales</a> ·
<a href="{e(immo100.site_root())}/legal/privacy.html">Confidentialité</a></span>
</div></footer>
</body>
</html>"""


def crumbs(items: list[tuple[str, str | None]]) -> tuple[str, dict]:
    html = " › ".join(f'<a href="{e(link)}">{e(label)}</a>' if link else f"<strong>{e(label)}</strong>"
                      for label, link in items)
    ld = {"@context": "https://schema.org", "@type": "BreadcrumbList", "itemListElement": [
        {"@type": "ListItem", "position": i + 1, "name": label, **({"item": link} if link else {})}
        for i, (label, link) in enumerate(items)]}
    return f'<p class="crumbs">{html}</p>', ld


def _base_crumbs(city: str | None = None) -> list[tuple[str, str | None]]:
    items = [("Immo100", immo100.url())]
    if city:
        conf = CITIES[city]
        items += [(conf["region"], None), (conf["department_label"], None), (conf["label"], immo100.place_url(city))]
    return items


def agency_row(agency: DirectoryAgency, extra: str | None = None) -> str:
    ok = immo100.reachable(agency)
    zone = all_zones().get(agency.zone or "")
    place = " · ".join(filter(None, [agency.address, zone["label"] if zone else agency.commune]))
    badge = '<span class="badge ok">Joignable via Immo100</span>' if ok else '<span class="badge">Fiche non revendiquée</span>'
    meta = " · ".join(filter(None, [extra, place]))
    return (f'<a class="row{"" if ok else " dashed"}" href="{e(immo100.agency_url(agency))}">'
            f'<span class="logo-box">{BUILDING}</span><span class="info"><strong>{e(agency.name)}</strong>'
            f'<span class="meta">{e(meta)}</span><br>{badge}</span><span class="go">Voir la fiche</span></a>')


def pager(base: str, page: int, pages: int) -> str:
    if pages <= 1:
        return ""
    parts = []
    for n in range(1, pages + 1):
        if n == page:
            parts.append(f'<span aria-current="page">{n}</span>')
        elif n in (1, pages) or abs(n - page) <= 2:
            parts.append(f'<a href="{e(base if n == 1 else f"{base}?page={n}")}">{n}</a>')
        elif parts and parts[-1] != "…":
            parts.append("…")
    return f'<nav class="pager" aria-label="Pages">{"".join(p if p != "…" else "<em>…</em>" for p in parts)}</nav>'


def order_note() -> str:
    return (f'<p class="note">Ordre d\'affichage : les agences joignables via Immo100 d\'abord, puis un ordre qui change '
            f'chaque jour. Aucune agence ne paie pour être classée devant une autre. '
            f'<a href="{e(immo100.url("classement/"))}">Comment nous classons les agences</a></p>')


def claim_aside() -> str:
    return ('<aside class="dark"><p class="k">Vous êtes une agence ?</p><p>Votre agence est peut-être déjà dans '
            "l'annuaire. Ouvrez sa fiche et cliquez sur « C'est mon agence » : c'est gratuit.</p></aside>")


def home_page(counts: dict) -> str:
    cards = "".join(
        f'<a class="city" href="{e(immo100.place_url(slug))}"><b>{e(conf["label"])}</b>'
        f'<span class="meta">{counts.get(slug, 0)} agences immobilières · {e(conf["department_label"])}</span></a>'
        for slug, conf in CITIES.items())
    body = (f'<h1>Trouvez votre agence immobilière</h1><p class="lead">Toutes les agences immobilières de votre ville, '
            f"même celles qui ne sont pas encore inscrites. Immo100 ne vend pas de biens : il vous met en relation avec "
            f"les agences, gratuitement.</p><div class=\"cities\">{cards}</div>"
            f'<div class="card" style="margin-top:22px"><h2>Comment ça marche</h2><p style="margin:0">Chaque agence a sa '
            f"fiche, créée à partir des données publiques de l'Insee. Quand l'agence est joignable, vous pouvez lui "
            f"écrire depuis sa fiche : Immo100 lui transmet votre demande par e-mail, et elle vous répond directement."
            f"</p></div>")
    return layout(title="Immo100 — l'annuaire des agences immobilières",
                  description="Toutes les agences immobilières de Lyon et de Rennes : trouvez la vôtre et écrivez-lui "
                              "gratuitement. Immo100 ne vend pas de biens.",
                  canonical=immo100.url(), body=body)


def place_page(*, city: str, zone: dict | None, agencies: list[DirectoryAgency], total: int, reachable_count: int,
               page: int, pages: int, zone_counts: dict, prices: dict | None) -> str:
    conf = CITIES[city]
    label = zone["label"] if zone else conf["label"]
    slug = zone["slug"] if zone else city
    base = immo100.place_url(slug)
    items = _base_crumbs(city)
    if zone:
        items.append((zone["label"], None))
    else:
        items[-1] = (conf["label"], None)
    crumb_html, crumb_ld = crumbs(items)
    chips = "".join(
        f'<a class="chip{" on" if zone and z["slug"] == zone["slug"] else ""}" href="{e(immo100.place_url(z["slug"]))}">'
        f'{e(z["label"])} <span>{zone_counts.get(z["slug"], 0)}</span></a>'
        for z in conf["zones"].values())
    chips = f'<a class="chip{"" if zone else " on"}" href="{e(immo100.place_url(city))}">Toute la ville</a>' + chips
    price_html = ""
    if zone and prices:
        boxes = "".join(
            f'<div><span class="meta">Prix médian des {kind_label} vendus</span><b>{immo100.euros(p["median_m2"])}/m²</b>'
            f'<span class="meta">{p["count"]} ventes, de {p["first"].strftime("%m/%Y")} à {p["last"].strftime("%m/%Y")}</span></div>'
            for kind, kind_label in (("APPARTEMENT", "appartements"), ("MAISON", "maisons")) if (p := prices.get(kind)))
        price_html = (f'<section class="card" style="margin:0 0 18px"><h2>Prix de vente dans le quartier</h2>'
                      f'<div class="price">{boxes}</div><p class="note" style="margin:10px 0 0">Ventes réelles publiées par '
                      f"l'État (DVF), avec plusieurs mois de retard. Ce n'est pas une estimation de votre bien : seule "
                      f"une agence peut l'estimer.</p></section>")
    rows = "".join(agency_row(a) for a in agencies) or '<p class="note">Aucune agence recensée ici pour le moment.</p>'
    body = (f'{crumb_html}<h1>Agences immobilières à {e(label)}</h1>'
            f'<p class="lead">{total} agence{"s" if total > 1 else ""} recensée{"s" if total > 1 else ""} · '
            f'{reachable_count} joignable{"s" if reachable_count > 1 else ""} via Immo100</p>'
            f'<div class="chips">{chips}</div>{price_html}'
            f'<div class="grid two"><div><div class="list">{rows}</div>{pager(base, page, pages)}{order_note()}</div>'
            f'{claim_aside()}</div>')
    title = f"Agences immobilières à {label}" + (f" — page {page}" if page > 1 else "") + " · Immo100"
    return layout(title=title, description=f"Les {total} agences immobilières de {label} : adresses et contact. "
                                           f"Écrivez gratuitement aux agences joignables via Immo100.",
                  canonical=base if page == 1 else f"{base}?page={page}", body=body, jsonld=[crumb_ld],
                  prev_url=(base if page == 2 else f"{base}?page={page - 1}") if page > 1 else None,
                  next_url=f"{base}?page={page + 1}" if page < pages else None)


def _request_form(agency: DirectoryAgency) -> str:
    options = "".join(f'<option value="{k}">{e(v)}</option>' for k, v in immo100.PROJECTS.items())
    return f"""<section class="card" aria-labelledby="ask-title">
<h2 id="ask-title">Vous cherchez un bien ou un conseil ?</h2>
<p class="note" style="font-size:14px;margin:0 0 14px">Laissez votre demande : Immo100 la transmet à l'agence par e-mail, gratuitement. Elle vous répondra directement.</p>
<form id="ask" novalidate>
<label>Votre projet<select name="project">{options}</select></label>
<label>Votre demande<textarea name="message" maxlength="1500" required placeholder="Par exemple : je cherche un T3 à acheter dans le quartier."></textarea></label>
<label>Votre prénom (facultatif)<input name="name" maxlength="80" autocomplete="given-name"></label>
<label>Votre e-mail<input name="email" type="email" maxlength="255" autocomplete="email"></label>
<label>Ou votre téléphone<input name="phone" type="tel" maxlength="20" autocomplete="tel" placeholder="06 00 00 00 00"></label>
<label class="check"><input type="checkbox" name="consent" required> <span>J'accepte que mes coordonnées soient transmises à {e(agency.name)}, pour cette demande seulement.</span></label>
<div class="trap" aria-hidden="true"><label>Site<input name="website" tabindex="-1" autocomplete="off"></label></div>
<button class="btn green" type="submit">Transmettre ma demande</button>
<div id="ask-msg" class="msg" role="status" hidden></div>
</form>
<p class="note" style="margin:10px 0 0">Vos coordonnées ne servent qu'à cette demande et sont effacées après 6 mois. Immo100 transmet gratuitement une demande par mois aux agences qui n'ont pas revendiqué leur fiche.</p>
</section>"""


def _unreachable(near: list) -> str:
    rows = "".join(agency_row(a, extra=d) for a, d in near)
    rows = rows or '<p class="note">Aucune agence proche n\'est encore joignable via Immo100.</p>'
    return (f'<section class="card"><h2>Cette agence n\'est pas encore joignable via Immo100</h2>'
            f'<p class="note" style="font-size:14px;margin:0 0 12px">Vous pouvez la contacter par ses moyens habituels. '
            f'Ces agences proches reçoivent les demandes sur Immo100 :</p><div class="list">{rows}</div></section>')


def _claim_block(agency: DirectoryAgency) -> str:
    kinds = "".join(f'<option value="{k}">{e(v)}</option>' for k, v in immo100.REPORT_KINDS.items() if k != "CLAIM")
    return f"""<section class="dark" aria-labelledby="claim-title">
<p class="k" id="claim-title">Vous êtes cette agence ?</p>
<p>Revendiquez votre fiche gratuitement : ajoutez votre logo, vos horaires, vos annonces, et recevez les demandes de vos clients.</p>
<button class="btn white" type="button" data-open="claim">C'est mon agence</button>
<form id="claim" class="card" style="margin-top:12px;color:#111F18" hidden novalidate>
<p class="note" style="font-size:14px;margin:0 0 12px">Laissez votre e-mail professionnel : l'équipe Immo100 vous contacte pour vérifier que vous êtes bien cette agence (carte professionnelle, e-mail du domaine de l'agence ou extrait K-bis), puis ouvrir votre fiche.</p>
<input type="hidden" name="kind" value="CLAIM">
<label>E-mail professionnel<input name="email" type="email" maxlength="255" required autocomplete="email"></label>
<label>Message (facultatif)<textarea name="message" maxlength="1000"></textarea></label>
<div class="trap" aria-hidden="true"><label>Site<input name="website" tabindex="-1" autocomplete="off"></label></div>
<button class="btn green" type="submit">Envoyer</button>
<div class="msg" role="status" hidden></div>
</form>
<p style="margin:12px 0 0;text-align:center;font-size:12.5px"><a href="#" data-open="report">Signaler une erreur ou demander le retrait</a></p>
<form id="report" class="card" style="margin-top:12px;color:#111F18" hidden novalidate>
<label>Votre demande<select name="kind">{kinds}</select></label>
<label>Votre e-mail<input name="email" type="email" maxlength="255" required autocomplete="email"></label>
<label>Précisions<textarea name="message" maxlength="1000"></textarea></label>
<div class="trap" aria-hidden="true"><label>Site<input name="website" tabindex="-1" autocomplete="off"></label></div>
<button class="btn green" type="submit">Envoyer</button>
<div class="msg" role="status" hidden></div>
</form>
</section>"""


SCRIPT = """<script>
(function(){
  var API = %(api)s, SLUG = %(slug)s;
  function show(box, ok, text){ box.hidden = false; box.className = 'msg ' + (ok ? 'ok' : 'err'); box.textContent = text; }
  function data(form){ var o = {}; new FormData(form).forEach(function(v, k){ o[k] = v; });
    var c = form.querySelector('[name=consent]'); if (c) o.consent = c.checked; return o; }
  function send(form, path, box, done){
    form.addEventListener('submit', function(ev){
      ev.preventDefault();
      var b = form.querySelector('button[type=submit]'); b.disabled = true;
      fetch(API + path, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(Object.assign({agency: SLUG}, data(form)))})
        .then(function(r){ return r.json().catch(function(){ return {}; }).then(function(j){ return {ok: r.ok, j: j}; }); })
        .then(function(res){
          var d = res.j.detail || {};
          if (!res.ok) { show(box, false, d.message || 'Envoi impossible. Réessayez dans un instant.'); b.disabled = false; return; }
          show(box, true, res.j.message); if (done) done(res.j);
        })
        .catch(function(){ show(box, false, 'Envoi impossible. Vérifiez votre connexion et réessayez.'); b.disabled = false; });
    });
  }
  var ask = document.getElementById('ask');
  if (ask) send(ask, 'demandes', document.getElementById('ask-msg'), function(j){
    ask.querySelectorAll('input,textarea,select').forEach(function(f){ f.disabled = true; });
    if (j.nearby_html) { var s = document.createElement('div'); s.innerHTML = j.nearby_html; ask.parentNode.appendChild(s); }
  });
  ['claim', 'report'].forEach(function(id){
    var f = document.getElementById(id); if (!f) return;
    send(f, 'signalements', f.querySelector('.msg'), function(){ f.querySelectorAll('input,textarea,select').forEach(function(x){ x.disabled = true; }); });
  });
  document.querySelectorAll('[data-open]').forEach(function(btn){
    btn.addEventListener('click', function(ev){ ev.preventDefault(); var f = document.getElementById(btn.getAttribute('data-open'));
      f.hidden = !f.hidden; if (!f.hidden) { var x = f.querySelector('input:not([type=hidden]),select'); if (x) x.focus(); } });
  });
})();
</script>"""


def nearby_html(near: list) -> str:
    rows = "".join(agency_row(a, extra=d) for a, d in near)
    return (f'<div style="margin-top:14px"><h2>Agences proches joignables via Immo100</h2><div class="list">{rows}</div></div>'
            if rows else "")


def agency_page(agency: DirectoryAgency, near: list, updated: str | None) -> str:
    zone = all_zones().get(agency.zone or "")
    items = _base_crumbs(agency.city)
    if zone:
        items.append((zone["label"], immo100.place_url(zone["slug"])))
    items.append((agency.name, None))
    crumb_html, crumb_ld = crumbs(items)
    place = zone["label"] if zone else (agency.commune or "")
    facts = [("Raison sociale", agency.legal_name), ("SIREN", agency.siren), ("Activité", "Agences immobilières"),
             ("Adresse", ", ".join(filter(None, [agency.address, f"{agency.postal_code or ''} {agency.commune or ''}".strip()]))),
             ("Créée en", agency.created_on.year if agency.created_on else None)]
    facts_html = "".join(f"<div><span>{e(k)}</span><strong>{e(v)}</strong></div>" for k, v in facts if v)
    source = (f"Données Sirene (Insee){', mise à jour du ' + updated if updated else ''}. Cette agence n'a pas encore "
              f"rejoint Immo100 : aucune annonce, aucun numéro ni horaire n'est affiché.")
    contact = _request_form(agency) if immo100.reachable(agency) else _unreachable(near)
    body = (f'{crumb_html}<div class="grid two"><div style="display:flex;flex-direction:column;gap:16px">'
            f'<section class="card dashed"><div style="display:flex;gap:14px;align-items:center">'
            f'<span class="logo-box" style="width:64px;height:64px;flex-basis:64px">{BUILDING}</span>'
            f'<div><h1 style="font-size:24px;margin:0">{e(agency.name)}</h1><div class="meta">{e(place)}</div></div></div>'
            f'<p style="margin:12px 0 0"><span class="badge">Fiche non revendiquée</span></p>'
            f'<div class="facts">{facts_html}</div><p class="src">{e(source)}</p></section>{contact}</div>'
            f'<div>{_claim_block(agency)}</div></div>')
    script = SCRIPT % {"api": json.dumps(immo100.api_url()), "slug": json.dumps(agency.slug)}
    address = {"@type": "PostalAddress", "streetAddress": agency.address or "", "postalCode": agency.postal_code or "",
               "addressLocality": agency.commune or "", "addressCountry": "FR"}
    ld = {"@context": "https://schema.org", "@type": "RealEstateAgent", "name": agency.name,
          "url": immo100.agency_url(agency), "address": address}
    return layout(title=f"{agency.name} — agence immobilière à {place} · Immo100",
                  description=f"{agency.name}, agence immobilière à {place} : adresse et contact. "
                              f"Fiche de l'annuaire Immo100.",
                  canonical=immo100.agency_url(agency), body=body + script, jsonld=[ld, crumb_ld])


def ranking_page() -> str:
    body = (f'{crumbs([("Immo100", immo100.url()), ("Comment nous classons les agences", None)])[0]}'
            f'<h1>Comment nous classons les agences</h1><div class="card"><p>Immo100 est un annuaire : il ne vend pas de '
            f"biens, ne touche aucune commission sur les ventes ou les locations, et <strong>aucune agence ne paie pour "
            f"être classée devant une autre</strong>.</p><p>Dans les listes d'agences d'une ville ou d'un quartier, "
            f"l'ordre suit deux règles :</p><ol><li><strong>Les agences joignables via Immo100 d'abord</strong> : vous "
            f"pouvez leur écrire depuis leur fiche.</li><li><strong>Puis un ordre qui change chaque jour</strong>, pour "
            f"qu'aucune agence ne soit toujours en tête.</li></ol><p>Les fiches non revendiquées sont créées à partir des "
            f"données publiques de l'Insee (base Sirene). Une agence peut demander la correction ou le retrait de sa "
            f"fiche depuis celle-ci.</p><p>Si une mise en avant payante était un jour proposée, elle porterait la mention "
            f"« Sponsorisé ».</p><p class=\"note\">Immo100 est édité par AgenC'AI. Ces informations sont données en "
            f"application de l'article L111-7 du Code de la consommation.</p></div>")
    return layout(title="Comment nous classons les agences · Immo100",
                  description="Les critères de classement des agences dans l'annuaire Immo100 : aucun critère payant.",
                  canonical=immo100.url("classement/"), body=body)


def message_page(title: str, text: str, status_label: str = "") -> str:
    body = f'<div class="card" style="max-width:640px"><h1>{e(title)}</h1><p>{e(text)}</p>' \
           f'<p><a class="btn line" style="width:auto" href="{e(immo100.url())}">Retour à l\'annuaire</a></p></div>'
    return layout(title=f"{title} · Immo100", description=text, canonical=immo100.url(), body=body,
                  robots="noindex,follow")


def sitemap(agencies: list[DirectoryAgency], zone_slugs: list[str]) -> str:
    urls = [immo100.url(), immo100.url("classement/")] + [immo100.place_url(c) for c in CITIES] + \
        [immo100.place_url(z) for z in zone_slugs] + [immo100.agency_url(a) for a in agencies]
    body = "".join(f"<url><loc>{e(u)}</loc></url>" for u in urls)
    return f'<?xml version="1.0" encoding="UTF-8"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{body}</urlset>'
