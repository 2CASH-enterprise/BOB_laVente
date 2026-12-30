"""
Lot 162 (27/12, validé par Thérèse, maquette « Lot N » du canevas) — habillage HTML des 3 e-mails de prospection Immo100.

- E-mail 1 : la fiche de l'agence reproduite en HTML (nom, adresse, SIREN, « Fiche non revendiquée »), les avantages
  cochés, l'aperçu de l'espace agence (image mail-espace.jpg, données fictives) et le bouton.
- E-mail 2 : la carte du prix médian réel du quartier (DVF, 5 ventes au moins ; pas de carte sinon), le simulateur
  (les demandes d'estimation ne vont qu'aux agences vérifiées), le portrait du quartier, les vues réelles.
- E-mail 3 : court, sans image.
Tout se lit images bloquées (la fiche et la carte sont du HTML). Une seule image, à la même adresse pour tous, sans
identifiant : aucun suivi d'ouverture. La version texte (immo100_campaigns.email_for) reste envoyée avec.
"""
from html import escape

from app.services import immo100

PINE, LEAF, LEAF_INK, INK, TEXT, STONE = "#0A4F45", "#2FD16B", "#0A2E28", "#10221D", "#3F514B", "#586A64"
LINE, PAPER, MINT, CHIP = "#D5E0DA", "#F5F8F6", "#CBEBDA", "#E7ECE9"
FONT = "-apple-system, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif"
IMAGE = "mail-espace.jpg"
IMAGE_ALT = "Aperçu de l'espace agence Immo100 : les dernières demandes reçues"
IMAGE_CAPTION = "Votre espace agence sur immo100.fr/espace (données fictives)."


def e(value) -> str:
    return escape(str(value), quote=True)


def siren_label(siren: str | None) -> str:
    digits = (siren or "").strip()
    return " ".join(digits[i:i + 3] for i in range(0, len(digits), 3)) if len(digits) == 9 else digits


def _p(html: str, style: str = "") -> str:
    return f'<p style="margin:0 0 16px;{style}">{html}</p>'


def _h1(text: str) -> str:
    return f'<h1 class="title" style="margin:0 0 18px;font-size:22px;line-height:1.3;color:{INK}">{e(text)}</h1>'


def _h2(text: str) -> str:
    return f'<h2 class="title" style="margin:6px 0 12px;font-size:16px;line-height:1.35;color:{INK}">{e(text)}</h2>'


def button(label: str, url: str) -> str:
    return (f'<table role="presentation" cellspacing="0" cellpadding="0" style="margin:4px 0 8px"><tr>'
            f'<td style="border-radius:12px;background:{LEAF}"><a href="{e(url)}" style="display:inline-block;padding:14px 24px;'
            f'font-family:{FONT};font-size:16px;font-weight:700;color:{LEAF_INK};text-decoration:none;border-radius:12px">'
            f'{e(label)}</a></td></tr></table>'
            f'<p style="margin:6px 0 18px;font-size:13px;color:{STONE};word-break:break-all">Le bouton ne marche pas ? Copiez ce '
            f'lien : <a href="{e(url)}" style="color:{PINE}">{e(url)}</a></p>')


def fiche(agency, address: str) -> str:
    """La fiche telle que la voient les particuliers aujourd'hui (non revendiquée)."""
    initial = (agency.name or "?").strip()[:1].upper() or "?"
    per_month = immo100.FREE_REQUESTS_PER_MONTH
    return (f'<table role="presentation" width="100%" cellspacing="0" cellpadding="0" class="soft" style="background:{PAPER};'
            f'border:1px solid {LINE};border-radius:14px;margin:4px 0 22px"><tr><td style="padding:18px 18px 16px">'
            f'<table role="presentation" cellspacing="0" cellpadding="0"><tr>'
            f'<td valign="top" style="width:46px"><div style="width:46px;height:46px;border-radius:12px;background:{PINE};'
            f'color:#ffffff;font:800 22px/46px {FONT};text-align:center">{e(initial)}</div></td>'
            f'<td valign="top" style="padding-left:14px"><div class="title" style="font-size:17px;font-weight:700;color:{INK};'
            f'line-height:1.3">{e(agency.name)}</div>'
            + (f'<div style="font-size:14px;color:{STONE};margin-top:2px">{e(address)}</div>' if address else "")
            + (f'<div style="font-size:12.5px;color:{STONE};margin-top:2px">SIREN {e(siren_label(agency.siren))} · données '
               f'publiques Sirene</div>' if agency.siren else "")
            + f'</td></tr></table><div style="margin-top:14px"><span style="display:inline-block;background:{CHIP};color:{STONE};'
            f'font-size:12.5px;font-weight:700;border-radius:999px;padding:5px 11px">Fiche non revendiquée</span>&nbsp; '
            f'<span style="display:inline-block;color:{STONE};font-size:12.5px;padding:5px 0">Reçoit {per_month} demande '
            f'par mois au plus</span></div></td></tr></table>')


def checks(items: list[str]) -> str:
    rows = "".join(f'<tr><td valign="top" style="width:30px;padding:0 0 12px"><div style="width:22px;height:22px;border-radius:11px;'
                   f'background:{MINT};color:{PINE};font:800 13px/22px {FONT};text-align:center">&#10003;</div></td>'
                   f'<td valign="top" style="padding:1px 0 12px;font-size:15px;color:{TEXT}">{item}</td></tr>' for item in items)
    return f'<table role="presentation" cellspacing="0" cellpadding="0" style="margin:0 0 10px">{rows}</table>'


# Lot 173 (29/12, maquette « Lot T » validée) — les trois étapes de la page agences, dans l'e-mail 1 et l'e-mail après appel.
STEPS = [("1", "Être trouvée", "Gratuit · aujourd'hui",
          "Toutes les demandes des particuliers, vos biens, votre logo, et le nombre de vues de votre fiche."),
         ("2", "Ne plus rater un client", "Avec Bob", "Bob répond sur WhatsApp et décroche quand vous êtes en visite."),
         ("3", "Se faire connaître", "Avec Naomy", "Vos biens publiés sur Facebook et Instagram, avec votre accord.")]
STEPS_AFTER = "La première est gratuite et le reste. Bob et Naomy viennent ensuite, seulement si vous le voulez."


def steps_text() -> str:
    return ("Trois étapes, à votre rythme :\n" + "\n".join(f"{n}. {t} ({who}) : {d}" for n, t, who, d in STEPS)
            + f"\n{STEPS_AFTER}")


def steps(url: str) -> str:
    rows = []
    for n, title, who, text in STEPS:
        first = n == "1"
        pad = "14px" if first else "12px"
        rows.append(f'<tr><td valign="top" style="width:40px;padding:{pad} 0 {pad} 14px"><div style="width:28px;height:28px;'
                    f'border-radius:9px;background:{PINE if first else MINT};color:{"#ffffff" if first else PINE};'
                    f'font:800 14px/28px {FONT};text-align:center">{n}</div></td>'
                    f'<td valign="top" style="padding:{pad} 14px {pad} 4px"><div class="title" style="font-size:15.5px;font-weight:700;'
                    f'color:{INK}">{e(title)} <span style="font-weight:600;font-size:12.5px;color:{PINE};background:{MINT};'
                    f'border-radius:999px;padding:2px 9px;margin-left:4px">{e(who)}</span></div>'
                    f'<div style="font-size:14.5px;color:{TEXT};margin-top:3px">{e(text)}</div></td></tr>')
    return (_h2("Trois étapes, à votre rythme")
            + f'<table role="presentation" width="100%" cellspacing="0" cellpadding="0" class="soft" style="background:{PAPER};'
              f'border:1px solid {LINE};border-radius:14px;margin:0 0 10px">{"".join(rows)}</table>'
            + _p(f'{e(STEPS_AFTER)} <a href="{e(url)}#etapes" style="color:{PINE};font-weight:600">Voir ce qui est inclus</a>',
                 f"font-size:14px;color:{STONE}"))


def image() -> str:
    return (f'<img src="{e(immo100.asset_url(IMAGE))}" width="496" alt="{e(IMAGE_ALT)}" style="display:block;width:100%;'
            f'max-width:496px;height:auto;border:1px solid {LINE};border-radius:12px;margin:6px 0 8px">'
            f'<p class="muted" style="margin:0 0 22px;font-size:12.5px;color:{STONE}">{e(IMAGE_CAPTION)}</p>')


def price_card(place: str, flat: dict) -> str:
    period = f"{immo100.month_label(flat['first'])} à {immo100.month_label(flat['last'])}"
    return (f'<table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="background:{PINE};border-radius:14px;'
            f'margin:4px 0 18px"><tr><td style="padding:20px 22px;font-family:{FONT};color:#ffffff">'
            f'<div style="font-size:13.5px;color:{MINT};font-weight:600">Appartements vendus à {e(place)}</div>'
            f'<div style="font-size:34px;font-weight:800;line-height:1.15;margin:6px 0 4px;color:#ffffff">'
            f'{e(immo100.euros(flat["median_m2"]))}/m²</div>'
            f'<div style="font-size:13px;color:{MINT}">Prix médian, {flat["count"]} ventes de {e(period)} (DVF, données '
            f'publiques). Ce n\'est pas une estimation.</div></td></tr></table>')


def footer(agency, opt_out: str, privacy: str) -> str:
    links = [(opt_out, "Ne plus recevoir de message d'Immo100"), (privacy, "Confidentialité")] + \
        [(link, f"Suivre Immo100 sur {label}") for label, link in immo100.social_links()]
    joined = " · ".join(f'<a href="{e(href)}" style="color:{STONE}">{e(label)}</a>' for href, label in links)
    return (f"Vous recevez ce message car votre agence figure dans l'annuaire Immo100 (données publiques Sirene) et que "
            f"l'adresse {e(agency.contact_email or '')} est publiée sur son site.<br>{joined}<br>Éditeur : <a href='{e(immo100.legal_url())}' style='color:{STONE}'>mentions légales</a>.")


def shell(subject: str, preheader: str, content: str, foot: str) -> str:
    logo = immo100.asset_url("icone-512.png")
    return f"""<!DOCTYPE html>
<html lang="fr">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="color-scheme" content="light dark">
<meta name="supported-color-schemes" content="light dark">
<title>{e(subject)}</title>
<style>
  @media (prefers-color-scheme: dark) {{
    body, .bg {{ background: #0D1511 !important; }}
    .card {{ background: #15201A !important; color: #E4EEE8 !important; border-color: #24342B !important; }}
    .title {{ color: #E4EEE8 !important; }}
    .soft {{ background: #1B2822 !important; border-color: #24342B !important; }}
    .muted {{ color: #9AAEA2 !important; }}
  }}
  @media (max-width: 620px) {{ .card {{ padding: 22px !important; }} }}
</style>
</head>
<body style="margin:0;padding:0;background:{PAPER}">
<div style="display:none;max-height:0;overflow:hidden;opacity:0">{e(preheader)}</div>
<table role="presentation" width="100%" cellspacing="0" cellpadding="0" class="bg" style="background:{PAPER}"><tr><td align="center" style="padding:24px 12px">
<table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="max-width:560px">
<tr><td style="padding:0 4px 14px;font-family:{FONT}"><img src="{e(logo)}" width="32" height="32" alt="" style="vertical-align:middle;border-radius:8px;border:0"><span style="font-size:18px;font-weight:800;color:{PINE};vertical-align:middle;margin-left:8px">Immo100</span><span class="muted" style="font-size:13px;color:{STONE};vertical-align:middle;margin-left:8px">l'annuaire des agences immobilières</span></td></tr>
<tr><td class="card" style="background:#ffffff;border:1px solid {LINE};border-radius:18px;padding:32px;font-family:{FONT};font-size:15.5px;line-height:1.6;color:{TEXT}">{content}</td></tr>
<tr><td class="muted" style="padding:16px 12px;font-family:{FONT};font-size:12px;line-height:1.5;color:{STONE};text-align:center">{foot}</td></tr>
</table></td></tr></table>
</body>
</html>"""


def render(step: int, *, agency, subject: str, url: str, city: str, place: str, address: str, data: dict,
           opt_out: str, privacy: str) -> str:
    sign = _p("L'équipe Immo100", "margin:0")
    if step == 1:
        content = (_h1(subject) + _p("Bonjour,") +
                   _p(f"Votre agence a déjà sa fiche dans Immo100, l'annuaire des agences immobilières de {e(city)}. "
                      f"Voici ce que voient les particuliers aujourd'hui :") +
                   fiche(agency, address) + steps(url) +
                   image() + button("Voir et revendiquer ma fiche", url) +
                   _p("Une erreur sur la fiche ? Répondez simplement à ce message.") + sign)
        preheader = f"Votre agence a déjà sa fiche dans l'annuaire des agences immobilières de {city}."
    elif step == 2:
        flat, article, views = data.get("flat"), data.get("article"), data.get("views") or 0
        intro = (f"Les particuliers qui cherchent une agence à {e(place)} trouvent sur Immo100 les agences du quartier"
                 + (" et les prix publics du marché :" if flat else "."))
        content = (_h1(subject) + _p("Bonjour,") + _p(intro) + (price_card(place, flat) if flat else "") +
                   _p("Sur la page du quartier, les vendeurs calculent l'ordre de grandeur de leur bien, puis demandent une "
                      "estimation à 3 agences au plus. <b>Ces demandes d'estimation ne vont qu'aux agences vérifiées.</b>") +
                   (_p(f'Notre portrait du quartier : <a href="{e(article[1])}" style="color:{PINE};font-weight:600">'
                       f'{e(article[0])}</a>') if article else "") +
                   (_p(f"Votre fiche a été consultée <b>{views} fois</b> ce mois-ci.") if views > 0 else "") +
                   _p("Votre fiche est déjà en ligne. Vérifiée, elle reçoit toutes les demandes et affiche vos biens. "
                      "C'est gratuit.") + button("Revendiquer ma fiche", url) + sign)
        preheader = f"Ce que voient les particuliers qui cherchent une agence à {place}."
    else:
        content = (_h1(subject) + _p("Bonjour,") +
                   _p("C'est notre dernier message. Votre fiche reste en ligne ; vérifiée, elle reçoit toutes les demandes "
                      "et affiche vos biens. C'est gratuit et prend quelques minutes.") +
                   button("Revendiquer ma fiche", url) +
                   _p("Nous ne vous écrirons plus, sauf si un client vous cherche sur Immo100.") + sign)
        preheader = "Votre fiche reste en ligne : la revendiquer est gratuit et prend quelques minutes."
    return shell(subject, preheader, content, footer(agency, opt_out, privacy))


def after_call(*, agency, subject: str, url: str, address: str, hello: str, intro: str, sender: str, phone: str, day: str,
               opt_out: str, privacy: str) -> str:
    """Lot 163 — l'e-mail après un appel : la fiche de l'agence, les avantages, le bouton, la signature du commercial."""
    content = (_h1(subject) + _p(e(hello)) + _p(e(intro)) + fiche(agency, address) + steps(url) +
               button("Voir et revendiquer ma fiche", url) +
               _p("Une question ? Répondez simplement à ce message.") +
               _p(f'{e(sender)}<br><span class="muted" style="color:{STONE}">Équipe Immo100'
                  f'{" · " + e(phone) if phone else ""}</span>', "margin:0"))
    links = [(opt_out, "Ne plus recevoir de message d'Immo100"), (privacy, "Confidentialité")]
    foot = (f"Vous recevez ce message à la suite de notre appel du {e(day)}, à l'adresse que vous nous avez donnée.<br>"
            + " · ".join(f'<a href="{e(h)}" style="color:{STONE}">{e(t)}</a>' for h, t in links)
            + f'<br>Éditeur : <a href="{e(immo100.legal_url())}" style="color:{STONE}">mentions légales</a>.')
    return shell(subject, "Le lien promis pendant notre appel.", content, foot)
