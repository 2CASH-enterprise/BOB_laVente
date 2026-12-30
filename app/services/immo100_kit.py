"""
Lot 145 (21/12, validé par Thérèse) — Immo100 : le kit QR des agences vérifiées.

Un QR code par support (affiche vitrine A4 et A3, autocollant, verso de carte de visite, bandeau de papier à en-tête,
signature e-mail, badge du site, image réseaux sociaux, QR seul) et un par affiche de bien (A4 ou A3). Chaque QR mène à
une adresse courte /q/<code> qui ne change jamais : aujourd'hui la fiche Immo100 (avec le bien choisi pour une affiche
de bien), demain la conversation avec Bob, sans rien réimprimer. Scans comptés par jour, sans aucune donnée personnelle
(robots exclus) ; une demande envoyée après un scan garde le QR d'origine. Rapport mensuel par e-mail.
Le kit ne s'ouvre qu'une fois le domaine propre d'Immo100 en service (décision du 21/12 : un QR imprimé dure des années).
"""
import io
import logging
import re
import secrets
from datetime import date, datetime, timedelta, timezone
from html import escape as e

from sqlalchemy import func, select

from app.models.immo100 import AgencyQrCode, AgencyQrScan, DirectoryAgency, DirectoryRequest
from app.services import immo100

logger = logging.getLogger(__name__)

SUPPORTS = {  # code: (libellé, description)
    "VITRINE": ("Affiche vitrine", "A4 ou A3, à imprimer"),
    "AUTOCOLLANT": ("Autocollant porte et vitrine", "15 × 15 cm"),
    "CARTE": ("Verso de carte de visite", "85 × 55 mm, fonds perdus de 3 mm"),
    "ENTETE": ("Bandeau de papier à en-tête", "Image à insérer en pied de page"),
    "SIGNATURE": ("Signature e-mail", "À coller dans Gmail ou Outlook"),
    "BADGE": ("Badge pour votre site", "Code à coller sur votre site"),
    "RESEAUX": ("Image réseaux sociaux", "Carré 1 080 px"),
    "QR": ("QR code seul", "PNG haute définition et SVG"),
    "BIEN": ("Affiche d'un bien", "A4 ou A3"),
    "SITEWA": ("Bouton WhatsApp de votre site", "Bob répond aux visiteurs de votre site"),  # lot 149
    "LETTRE": ("Lettre d'invitation", "Courrier aux agences sans e-mail"),  # lot 150 : mène à la page « Vous êtes une agence »
}
# Lot 149 (22/12, validé par Thérèse) : Bob reste sur WhatsApp (et sur le RCS quand il sera lancé), jamais dans une fenêtre
# de discussion sur le site de l'agence. Le bouton mène au numéro WhatsApp de l'agence par /q/<code>, puis par le lien
# suivi de Bob (/w/<code>, point de contact « Site internet ») : clics comptés, client noté « venu du site internet ».
SITE_CP_PREFIX = "IMSITE"
SITE_CP_NAME = "Site internet"
SITE_GREETING = "Bonjour, je viens de votre site internet."
SITE_SHAPES = {"FLOAT": "Une question ? Écrivez-nous", "INLINE": "Écrivez-nous sur WhatsApp"}
ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # sans 0/O ni 1/I : lisible quand on tape l'adresse
PINE, LEAF, INK, MINT = "#0A4F45", "#2FD16B", "#10221D", "#9FD9B8"


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def month_of(d: date) -> str:
    return d.strftime("%Y-%m")


def available() -> bool:
    """Le kit n'est ouvert qu'avec le domaine propre (immo100.fr)."""
    return bool(immo100.own_site())


def short_url(qr: AgencyQrCode) -> str:
    return immo100.url(f"q/{qr.code}")


def short_label(qr: AgencyQrCode) -> str:
    return immo100.site_label(short_url(qr))


async def _new_code(db) -> str:
    while True:
        code = "".join(secrets.choice(ALPHABET) for _ in range(6))
        if not (await db.execute(select(AgencyQrCode.id).where(AgencyQrCode.code == code))).first():
            return code


async def qr_for(db, agency: DirectoryAgency, support: str, product=None) -> AgencyQrCode:
    """Le QR d'un support (ou d'un bien), créé à la première demande puis toujours le même."""
    if support not in SUPPORTS:
        raise ValueError(support)
    query = select(AgencyQrCode).where(AgencyQrCode.agency_id == agency.id, AgencyQrCode.support == support)
    query = query.where(AgencyQrCode.product_id == product.id) if product is not None else query.where(AgencyQrCode.product_id.is_(None))
    found = (await db.execute(query)).scalars().first()
    if found:
        if product is not None and found.label != (product.name or "")[:160]:
            found.label = (product.name or "")[:160]
            await db.commit()
        return found
    qr = AgencyQrCode(agency_id=agency.id, code=await _new_code(db), support=support,
                      product_id=product.id if product is not None else None,
                      label=(product.name or "")[:160] if product is not None else None)
    db.add(qr)
    await db.commit()
    return qr


async def by_code(db, code: str) -> AgencyQrCode | None:
    code = (code or "").upper()[:10]
    if not code or any(ch not in ALPHABET for ch in code):
        return None
    return (await db.execute(select(AgencyQrCode).where(AgencyQrCode.code == code))).scalar_one_or_none()


async def scan(db, qr: AgencyQrCode, user_agent: str | None, now: datetime | None = None) -> bool:
    """Compte un scan (sauf robot) : total et compteur du jour, rien d'autre."""
    if not user_agent or immo100.BOT_RE.search(user_agent):
        return False
    now = now or now_utc()
    day = now.astimezone(immo100.PARIS).date()
    qr.scans = (qr.scans or 0) + 1
    qr.last_scan_at = now
    row = await db.get(AgencyQrScan, (qr.id, day))
    if row is None:
        db.add(AgencyQrScan(qr_id=qr.id, day=day, count=1))
    else:
        row.count = (row.count or 0) + 1
    await db.commit()
    return True


async def target(db, qr: AgencyQrCode) -> str:
    """Où mène le QR : la fiche de l'agence (le bien choisi pour une affiche de bien) ; l'accueil si la fiche n'existe plus."""
    agency = await db.get(DirectoryAgency, qr.agency_id)
    if qr.support == "LETTRE":  # lot 150 : la lettre d'invitation mène à la page qui s'adresse à l'agence
        return immo100.url() if agency is None or agency.removed_at or agency.closed_at else f"{immo100.pitch_url(agency)}&o=l"
    if agency is None or agency.removed_at or agency.closed_at or not immo100.verified(agency):
        return immo100.url()
    base = immo100.agency_url(agency)
    if qr.support == "SITEWA":  # lot 149 : WhatsApp de l'agence ; sans WhatsApp relié, sa fiche (jamais une page cassée)
        cp, _ = await site_contact_point(db, agency, create=False)
        if cp is not None and cp.active:
            from app.services import brand

            return f"{brand.bob_base()}/w/{cp.code}"
        return base
    if qr.product_id:
        return f"{base}?bien={qr.product_id}&src={qr.code}#ask"
    return f"{base}?src={qr.code}"


async def source_of(db, agency: DirectoryAgency, code: str | None) -> AgencyQrCode | None:
    """Le QR d'origine d'une demande, s'il appartient bien à cette agence."""
    qr = await by_code(db, code or "")
    return qr if qr is not None and qr.agency_id == agency.id else None


# --- Statistiques et rapport -------------------------------------------------------------------------------------

async def stats(db, agency: DirectoryAgency, first: date, end: date) -> dict:
    """Scans par support et par bien, et demandes reçues après un scan, entre first (inclus) et end (exclu)."""
    rows = (await db.execute(select(AgencyQrCode, func.coalesce(func.sum(AgencyQrScan.count), 0)).outerjoin(
        AgencyQrScan, (AgencyQrScan.qr_id == AgencyQrCode.id) & (AgencyQrScan.day >= first) & (AgencyQrScan.day < end))
        .where(AgencyQrCode.agency_id == agency.id).group_by(AgencyQrCode.id))).all()
    start = datetime.combine(first, datetime.min.time(), tzinfo=immo100.PARIS)
    stop = datetime.combine(end, datetime.min.time(), tzinfo=immo100.PARIS)
    req = dict((await db.execute(select(DirectoryRequest.qr_id, func.count()).where(
        DirectoryRequest.agency_id == agency.id, DirectoryRequest.qr_id.is_not(None),
        DirectoryRequest.created_at >= start, DirectoryRequest.created_at < stop).group_by(DirectoryRequest.qr_id))).all())
    supports: dict[str, dict] = {}
    biens = []
    for qr, count in rows:
        count = int(count or 0)
        requests = int(req.get(qr.id, 0))
        if qr.support == "BIEN":
            if count or requests:
                biens.append({"label": qr.label or "Bien", "scans": count, "requests": requests})
            key = "BIEN"
        else:
            key = qr.support
        entry = supports.setdefault(key, {"support": key, "label": SUPPORTS[key][0], "scans": 0, "requests": 0})
        entry["scans"] += count
        entry["requests"] += requests
    ordered = sorted((s for s in supports.values() if s["scans"] or s["requests"]), key=lambda s: (-s["scans"], s["label"]))
    return {"scans": sum(s["scans"] for s in supports.values()), "requests": sum(s["requests"] for s in supports.values()),
            "supports": ordered, "biens": sorted(biens, key=lambda b: -b["scans"])[:5]}


def month_bounds(d: date) -> tuple[date, date]:
    first = date(d.year, d.month, 1)
    return first, date(first.year + (first.month == 12), first.month % 12 + 1, 1)


def report_email(agency: DirectoryAgency, s: dict, month_label: str) -> tuple[str, str]:
    lines = ", ".join(f"{x['label'].lower()} {x['scans']}" for x in s["supports"][:6])
    biens = "\n".join(f"- {b['label']} : {b['scans']} scan{'s' if b['scans'] > 1 else ''}" for b in s["biens"])
    by_source = ", ".join(f"{x['requests']} depuis {x['label'].lower()}" for x in s["supports"] if x["requests"])
    n = s["scans"]
    body = (f"Bonjour,\n\nVos QR codes Immo100 en {month_label} : {n} scan{'s' if n > 1 else ''}"
            f"{' (' + lines + ')' if lines else ''}.\n"
            + (f"\nLes affiches de biens les plus scannées :\n{biens}\n" if biens else "")
            + (f"\n{s['requests']} demande{'s' if s['requests'] > 1 else ''} reçue{'s' if s['requests'] > 1 else ''} après un scan"
               f" ({by_source}).\n" if s["requests"] else "\nAucune demande n'a encore suivi un scan ce mois-ci.\n")
            + f"\nLe détail est dans votre espace, rubrique « Ma fiche Immo100 », partie « Mon kit Immo100 ».\n\n"
              f"Ces chiffres sont des comptages : Immo100 n'enregistre aucune donnée sur les personnes qui scannent.\n\nL'équipe Immo100")
    return f"Vos QR codes Immo100 : {n} scan{'s' if n > 1 else ''} en {month_label}", body


async def monthly_reports(db, now: datetime | None = None) -> dict:
    """Le 1er du mois : le rapport du mois écoulé à chaque agence vérifiée qui a des QR codes scannés."""
    from app.services.immo100_journal import month_label

    now = now or now_utc()
    today = now.astimezone(immo100.PARIS).date()
    first, end = month_bounds(today.replace(day=1) - timedelta(days=1))
    key = month_of(first)
    agencies = (await db.execute(select(DirectoryAgency).where(
        DirectoryAgency.id.in_(select(AgencyQrCode.agency_id)), DirectoryAgency.verified_at.is_not(None)))).scalars().all()
    sent = 0
    for agency in agencies:
        if agency.qr_report_month == key or not agency.contact_email or agency.opted_out_at is not None:
            continue
        s = await stats(db, agency, first, end)
        agency.qr_report_month = key
        await db.commit()
        if s["scans"] == 0 and s["requests"] == 0:
            continue
        subject, body = report_email(agency, s, month_label(first))
        await immo100._send(to=agency.contact_email, subject=subject, body=body, from_name="Immo100")
        sent += 1
    return {"sent": sent, "month": key}


# --- Rendu des supports ------------------------------------------------------------------------------------------

def qr_svg(url: str, dark: str = INK) -> str:
    import segno

    out = io.BytesIO()
    segno.make(url, error="m").save(out, kind="svg", scale=10, border=2, xmldecl=False, svgns=True, title="QR code Immo100",
                                    dark=dark, light="#ffffff")
    svg = out.getvalue().decode()
    # Sans viewBox, un SVG agrandi par la mise en page est ROGNÉ (QR illisible) : on en ajoute un, fondé sur sa taille.
    m = re.search(r'width="(\d+)" height="(\d+)"', svg)
    if m and "viewBox" not in svg:
        svg = svg.replace("<svg ", f'<svg viewBox="0 0 {m.group(1)} {m.group(2)}" ', 1)
    return svg


def qr_png(url: str, scale: int = 24) -> bytes:
    import segno

    out = io.BytesIO()
    segno.make(url, error="m").save(out, kind="png", scale=scale, border=2, dark=INK, light="#ffffff")
    return out.getvalue()


ICON = ('<svg width="{s}" height="{s}" viewBox="0 0 24 24" fill="none" aria-hidden="true"><path d="M4 11 12 4l8 7v9H4z" '
        'stroke="#2FD16B" stroke-width="2.2" stroke-linejoin="round"/><circle cx="12" cy="14" r="2.4" fill="#2FD16B"/></svg>')
BADGE_HTML = ('<span style="display:inline-flex;align-items:center;gap:7px;font-weight:700;font-size:{fs}px;color:#0A4F45;'
              'background:#DDF6E6;border-radius:999px;padding:5px 12px 5px 7px"><span style="width:{d}px;height:{d}px;border-radius:50%;'
              'background:#0A4F45;display:inline-block"></span>Agence vérifiée sur Immo100</span>')


def _page(title: str, size: str, body: str, background: str = "#F5F8F6") -> str:
    from app.services.immo100_pages import fonts

    return (f'<!DOCTYPE html><html lang="fr"><head><meta charset="utf-8"><title>{e(title)}</title>{fonts()}<style>'
            f'@page{{size:{size};margin:0}}*{{box-sizing:border-box}}html,body{{margin:0;padding:0}}'
            f'body{{font-family:"Instrument Sans",system-ui,sans-serif;color:{INK};-webkit-print-color-adjust:exact;print-color-adjust:exact}}'
            f'.d{{font-family:"Bricolage Grotesque",system-ui,sans-serif;letter-spacing:-.02em}}.sheet{{width:{size.split()[0]};height:{size.split()[1]};'
            f'background:{background};overflow:hidden;display:flex;flex-direction:column}}'
            f'.qr svg{{width:100%;height:auto;display:block}}@media screen{{body{{background:#E4EBE7;padding:20px}}.sheet{{margin:0 auto;'
            f'box-shadow:0 10px 40px rgba(0,0,0,.15)}}}}</style></head><body>{body}</body></html>')


def _identity(agency: DirectoryAgency) -> dict:
    address = ", ".join(filter(None, [agency.address, f"{agency.postal_code or ''} {agency.commune or ''}".strip()]))
    return {"name": agency.name, "address": address, "phone": immo100.phone_label(agency.public_phone) or "",
            "logo": immo100.media_url(agency.logo_url)}


def _logo(ident: dict, size: str) -> str:
    if ident["logo"]:
        return f'<img src="{e(ident["logo"])}" alt="" style="width:{size};height:{size};border-radius:12px;object-fit:cover;background:#fff">'
    return ""


def vitrine(agency: DirectoryAgency, qr: AgencyQrCode, size: str = "A4") -> str:
    ident = _identity(agency)
    k = 1.414 if size == "A3" else 1.0
    w, h = ("297mm", "420mm") if size == "A3" else ("210mm", "297mm")
    body = f'''<div class="sheet">
<div style="background:{PINE};color:#fff;padding:{14*k:.0f}mm {16*k:.0f}mm {12*k:.0f}mm">
<div style="display:flex;align-items:center;gap:3mm">{ICON.format(s=f"{11*k:.0f}mm")}<b class="d" style="font-size:{18*k:.0f}pt">Immo100</b>
<span style="margin-left:auto;font-size:{9*k:.0f}pt;color:{MINT}">L'annuaire des agences immobilières</span></div>
<h1 class="d" style="margin:{14*k:.0f}mm 0 0;font-size:{44*k:.0f}pt;line-height:.98;font-weight:800">Nos biens,<br>nos horaires,<br>et nous écrire.</h1></div>
<div style="flex:1;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:{6*k:.0f}mm">
<div class="qr" style="width:{82*k:.0f}mm;padding:{5*k:.0f}mm;background:#fff;border-radius:{8*k:.0f}mm;border:{1.2*k:.1f}mm solid {LEAF}">{qr_svg(short_url(qr))}</div>
<b class="d" style="font-size:{19*k:.0f}pt">Scannez avec votre téléphone</b>
<span style="font-size:{12*k:.0f}pt;color:#3F514B">ou tapez <b>{e(short_label(qr))}</b></span></div>
<div style="padding:{7*k:.0f}mm {16*k:.0f}mm;border-top:0.3mm solid #D5E0DA;display:flex;align-items:center;gap:{5*k:.0f}mm">{_logo(ident, f"{18*k:.0f}mm")}
<div><b style="font-size:{14*k:.0f}pt">{e(ident["name"])}</b><div style="font-size:{9.5*k:.0f}pt;color:#586A64">{e(ident["address"])}{(" · " + e(ident["phone"])) if ident["phone"] else ""}</div></div>
<span style="margin-left:auto">{BADGE_HTML.format(fs=f"{10*k:.0f}", d=f"{12*k:.0f}")}</span></div></div>'''
    return _page(f"Affiche vitrine {size} — {agency.name}", f"{w} {h}", body)


def autocollant(agency: DirectoryAgency, qr: AgencyQrCode) -> str:
    body = f'''<div class="sheet" style="align-items:center;justify-content:center;gap:5mm;background:{LEAF};color:#0A2E28">
<div class="qr" style="width:80mm;padding:4mm;background:#fff;border-radius:6mm">{qr_svg(short_url(qr))}</div>
<b class="d" style="font-size:24pt;text-align:center;line-height:1.02">Retrouvez-nous<br>sur Immo100</b>
<span style="font-size:10pt">{e(short_label(qr))}</span></div>'''
    return _page(f"Autocollant — {agency.name}", "150mm 150mm", body, LEAF)


def carte(agency: DirectoryAgency, qr: AgencyQrCode) -> str:
    """Verso 85 × 55 mm avec 3 mm de fonds perdus de chaque côté (page de 91 × 61 mm) ; textes dans la zone sûre."""
    body = f'''<div class="sheet" style="background:{PINE};color:#fff;flex-direction:row;align-items:center;gap:5mm;padding:0 9mm">
<div class="qr" style="width:31mm;flex:0 0 31mm;padding:2mm;background:#fff;border-radius:3mm">{qr_svg(short_url(qr))}</div>
<div><div style="display:flex;align-items:center;gap:1.5mm">{ICON.format(s="5mm")}<b style="font-size:9pt">Immo100</b></div>
<b class="d" style="display:block;font-size:13pt;line-height:1.05;margin-top:2.5mm">Nos biens et nous écrire sur Immo100</b>
<span style="display:block;font-size:7pt;color:{MINT};margin-top:2mm">{e(short_label(qr))}</span>
<span style="display:block;font-size:7pt;color:#CBEBDA;margin-top:1mm">Agence vérifiée</span></div></div>'''
    return _page(f"Carte de visite (verso) — {agency.name}", "91mm 61mm", body, PINE)


def _font(size: int, bold: bool = False):
    from app.services.photo_studio import _font as f

    return f(size, bold=bold)


def entete_png(agency: DirectoryAgency, qr: AgencyQrCode, profile: dict) -> bytes:
    """Bandeau de pied de page (2 400 × 260 px) : mentions de l'agence à gauche, QR et « Agence vérifiée » à droite."""
    from PIL import Image, ImageDraw

    ident = _identity(agency)
    image = Image.new("RGB", (2400, 260), "#FFFFFF")
    draw = ImageDraw.Draw(image)
    card = (profile.get("card") or "").strip()
    line1 = " · ".join(filter(None, [agency.legal_name or agency.name, f"SIREN {agency.siren}" if agency.siren else None,
                                     (card if card.lower().startswith("carte") else f"Carte professionnelle {card}") if card else None]))
    line2 = " · ".join(filter(None, [ident["address"], ident["phone"]]))
    draw.line([(0, 2), (2400, 2)], fill="#D5E0DA", width=3)
    draw.text((40, 70), line1[:150], font=_font(34), fill="#3F514B")
    draw.text((40, 130), line2[:150], font=_font(34), fill="#586A64")
    code = Image.open(io.BytesIO(qr_png(short_url(qr), scale=8))).convert("RGB").resize((200, 200))
    image.paste(code, (2160, 30))
    font = _font(32, bold=True)
    for i, text in enumerate(("Agence vérifiée", "sur Immo100")):
        draw.text((2130 - draw.textlength(text, font=font), 80 + i * 44), text, font=font, fill=PINE)
    out = io.BytesIO()
    image.save(out, "PNG")
    return out.getvalue()


def badge_png() -> bytes:
    from PIL import Image, ImageDraw

    image = Image.new("RGBA", (560, 72), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((0, 0, 559, 71), radius=36, fill="#DDF6E6")
    draw.ellipse((16, 16, 56, 56), fill=PINE)
    draw.line([(26, 37), (33, 44), (47, 29)], fill="#FFFFFF", width=5)
    draw.text((70, 16), "Agence vérifiée sur Immo100", font=_font(30, bold=True), fill=PINE)
    out = io.BytesIO()
    image.save(out, "PNG")
    return out.getvalue()


def badge_svg() -> str:
    return ('<svg xmlns="http://www.w3.org/2000/svg" width="280" height="36" viewBox="0 0 280 36" role="img" '
            'aria-label="Agence vérifiée sur Immo100"><rect width="280" height="36" rx="18" fill="#DDF6E6"/>'
            '<circle cx="18" cy="18" r="10" fill="#0A4F45"/><path d="m13.5 18.3 3 3 6-6.3" stroke="#fff" stroke-width="2.2" '
            'fill="none" stroke-linecap="round" stroke-linejoin="round"/><text x="36" y="23" font-family="Arial,Helvetica,sans-serif" '
            'font-size="14" font-weight="700" fill="#0A4F45">Agence vérifiée sur Immo100</text></svg>')


def signature_html(agency: DirectoryAgency, qr: AgencyQrCode, person: str | None, role: str | None) -> str:
    ident = _identity(agency)
    who = "".join(f"<b>{e(x)}</b><br>" if i == 0 else f"{e(x)}<br>" for i, x in enumerate(filter(None, [person, f"{role} · {ident['name']}" if role else ident["name"], ident["phone"]])))
    return (f'<table cellpadding="0" cellspacing="0" style="font-family:Arial,Helvetica,sans-serif;font-size:13px;color:#10221D">'
            f'<tr><td style="padding:0 0 8px">{who}</td></tr><tr><td><a href="{e(short_url(qr))}">'
            f'<img src="{e(immo100.url("badge.png"))}" width="280" height="36" alt="Agence vérifiée sur Immo100" style="border:0;display:block">'
            f'</a></td></tr></table>')


async def site_contact_point(db, agency: DirectoryAgency, create: bool = True):
    """Lot 149 — le point de contact « Site internet » de l'agence et son compte WhatsApp ; (None, None) sans WhatsApp relié."""
    from app.models.contact_point import ContactPoint
    from app.models.whatsapp_account import WhatsAppAccount

    if agency.tenant_id is None:
        return None, None
    account = (await db.execute(select(WhatsAppAccount).where(WhatsAppAccount.tenant_id == agency.tenant_id))).scalar_one_or_none()
    if account is None or not account.display_phone_number:
        return None, None
    cp = (await db.execute(select(ContactPoint).where(
        ContactPoint.tenant_id == agency.tenant_id, ContactPoint.code.startswith(SITE_CP_PREFIX),
        ContactPoint.archived_at.is_(None)).order_by(ContactPoint.created_at).limit(1))).scalar_one_or_none()
    if cp is None and create:
        cp = ContactPoint(tenant_id=agency.tenant_id, code=SITE_CP_PREFIX + secrets.token_hex(4), name=SITE_CP_NAME,
                          greeting=SITE_GREETING, channel="WEBSITE", active=True)
        db.add(cp)
        await db.commit()
    return cp, account


def clean_greeting(text: str | None) -> str:
    """Le message déjà écrit pour le visiteur : une ligne, 200 caractères, sans crochets (réservés au suivi [W:…])."""
    text = re.sub(r"\s+", " ", (text or "").replace("[", "(").replace("]", ")")).strip()[:200]
    return text or SITE_GREETING


_BUBBLE = ('<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" '
           'stroke-linejoin="round" aria-hidden="true" style="flex:none"><path d="M4 5h16v11H9l-5 4z"/></svg>')


def site_snippet(qr: AgencyQrCode, shape: str = "FLOAT") -> str:
    """Le code à coller : un simple lien stylé (aucun script, aucun logo WhatsApp), flottant ou dans la page."""
    label = SITE_SHAPES.get(shape, SITE_SHAPES["FLOAT"])
    style = ("display:inline-flex;align-items:center;gap:9px;background:#0A4F45;color:#fff;border-radius:999px;"
             "font-family:system-ui,-apple-system,'Segoe UI',sans-serif;font-weight:700;text-decoration:none;line-height:1.2;")
    if shape == "INLINE":
        style += "padding:12px 20px;font-size:15px;"
    else:
        style += ("position:fixed;right:20px;bottom:20px;z-index:2147483000;padding:13px 18px;font-size:14px;"
                  "box-shadow:0 8px 24px rgba(10,79,69,.28);")
    return (f'<a href="{e(short_url(qr))}" target="_blank" rel="noopener" style="{style}" '
            f'aria-label="{e(label)} (WhatsApp)">{_BUBBLE}<span>{e(label)}</span></a>')


def badge_snippet(qr: AgencyQrCode) -> str:
    return (f'<a href="{e(short_url(qr))}" title="Notre fiche sur Immo100"><img src="{e(immo100.url("badge.svg"))}" width="280" '
            f'height="36" alt="Agence vérifiée sur Immo100"></a>')


def reseaux_png(agency: DirectoryAgency, qr: AgencyQrCode) -> bytes:
    from PIL import Image, ImageDraw

    image = Image.new("RGB", (1080, 1080), PINE)
    draw = ImageDraw.Draw(image)
    draw.text((84, 84), "Immo100", font=_font(44, bold=True), fill="#FFFFFF")
    y = 200
    for line in _wrap(draw, agency.name, _font(64, bold=True), 900, 2):
        draw.text((84, y), line, font=_font(64, bold=True), fill="#FFFFFF")
        y += 78
    draw.text((84, y + 10), "Nos biens, nos horaires, et nous écrire :", font=_font(36), fill=MINT)
    code = Image.open(io.BytesIO(qr_png(short_url(qr), scale=12))).convert("RGB").resize((440, 440))
    draw.rounded_rectangle((300, y + 90, 780, y + 570), radius=36, fill="#FFFFFF")
    image.paste(code, (320, y + 110))
    label = short_label(qr)
    font = _font(34, bold=True)
    draw.text(((1080 - draw.textlength(label, font=font)) / 2, y + 600), label, font=font, fill=LEAF)
    out = io.BytesIO()
    image.save(out, "PNG")
    return out.getvalue()


def _wrap(draw, text, font, width, max_lines):
    from app.services.immo100_journal_images import _wrap as wrap

    return wrap(draw, text, font, width, max_lines)


# --- Affiche d'un bien (A4 ou A3) ---------------------------------------------------------------------------------

def compliance(product) -> list[str]:
    """Mentions à ajouter pour une affiche complète (aide, pas un avis juridique)."""
    sheet = product.sheet or {}
    filled = lambda k: bool(str(sheet.get(k) or "").strip())  # noqa: E731
    rent = str(sheet.get("transaction") or "").strip().lower().startswith("loc")
    missing = []
    if not float(product.price or 0):
        missing.append("le prix" + (" (loyer mensuel charges comprises)" if rent else " honoraires inclus"))
    if not filled("fees"):
        missing.append("les honoraires (montant ou pourcentage, et qui les paie)")
    if product.bob_category in ("APPARTEMENT", "MAISON"):
        if not filled("surface"):
            missing.append("la surface habitable")
        for key, label in (("dpe", "la classe énergie (DPE)"), ("ges", "la classe climat (GES)"),
                           ("energy_cost", "l'estimation des dépenses d'énergie")):
            if not filled(key):
                missing.append(label)
    if rent:
        if not filled("charges"):
            missing.append("le montant des charges")
        if not filled("deposit"):
            missing.append("le dépôt de garantie")
        if product.bob_category in ("APPARTEMENT", "MAISON") and not filled("rent_reference"):
            missing.append("le loyer de référence majoré (si le logement est en zone à loyer encadré)")
    elif product.bob_category == "APPARTEMENT":
        if not (filled("condo_lots") or filled("condo")):
            missing.append("la copropriété : nombre de lots")
        if not filled("charges"):
            missing.append("la copropriété : charges annuelles")
        if not (filled("condo_procedure") or filled("condo")):
            missing.append("la copropriété : procédure en cours ou non")
    if not product.image_url:
        missing.append("une photo")
    return missing


DPE_COLORS = dict(zip("ABCDEFG", ("#1E8A3A", "#4FA73A", "#A6C83A", "#F2D21E", "#F0A72C", "#E56A26", "#D0262A")))


def bien(agency: DirectoryAgency, product, qr: AgencyQrCode, profile: dict, size: str = "A4") -> str:
    from app.services.vitrine_posters import bien_facts

    f = bien_facts(product)
    sheet = product.sheet or {}
    ident = _identity(agency)
    k = 1.414 if size == "A3" else 1.0
    w, h = ("297mm", "420mm") if size == "A3" else ("210mm", "297mm")
    pt = lambda v: f"{v * k:.1f}pt"  # noqa: E731
    mm = lambda v: f"{v * k:.1f}mm"  # noqa: E731
    cells = "".join(f'<div style="padding:{mm(3)} 0 {mm(3)} {0 if i == 0 else mm(4)};{"" if i == 0 else "border-left:0.3mm solid #D5E0DA;"}">'
                    f'<b class="d" style="font-size:{pt(22)}">{e(v)}</b><div style="font-size:{pt(9)};color:#586A64">{e(label)}</div></div>'
                    for i, (v, label) in enumerate(f["specs"]))
    specs = (f'<div style="display:grid;grid-template-columns:repeat({len(f["specs"])},1fr);border-top:0.6mm solid {INK};'
             f'border-bottom:0.3mm solid #D5E0DA;margin-top:{mm(5)}">{cells}</div>' if f["specs"] else "")
    notes = list(f["notes"])
    if not f["rent"]:
        lots = str(sheet.get("condo_lots") or "").strip()
        proc = str(sheet.get("condo_procedure") or "").strip()
        if lots or proc:
            notes.append("Bien en copropriété" + (f" de {lots} lots" if lots else "")
                         + (f", charges annuelles : {str(sheet.get('charges')).strip()}" if str(sheet.get("charges") or "").strip() else "")
                         + (f". Procédure en cours : {proc}" if proc else "") + ".")
        elif str(sheet.get("condo") or "").strip():
            notes.append(f"Copropriété : {str(sheet['condo']).strip()}.")
    elif str(sheet.get("rent_reference") or "").strip():
        notes.append(f"Loyer de référence majoré : {str(sheet['rent_reference']).strip()}.")
    dpe = str(sheet.get("dpe") or "").strip().upper()[:1]
    scale = ""
    if dpe in DPE_COLORS:
        scale = "".join(f'<span style="width:{mm(8)};height:{mm(8)};display:inline-flex;align-items:center;justify-content:center;'
                        f'font-weight:800;font-size:{pt(10)};color:#fff;background:{c};{"outline:0.8mm solid " + INK if letter == dpe else "opacity:.45"}">'
                        f'{letter}</span>' for letter, c in DPE_COLORS.items())
    energy = " · ".join(f"{label} {value}" for label, value in f["energy"])
    cost = str(sheet.get("energy_cost") or "").strip()
    if dpe == "G":
        notes.append("Logement à consommation énergétique excessive.")
    price = (f'<b class="d" style="font-size:{pt(40)}">{e(f["amount"])}{" <span style=font-size:" + pt(16) + ">par mois</span>" if f["rent"] else ""}</b>'
             if f["amount"] else f'<b class="d" style="font-size:{pt(26)}">Prix sur demande</b>')
    photo = (f'<img src="{e(product.image_url)}" alt="" style="width:100%;height:100%;object-fit:cover">' if product.image_url
             else f'<span style="color:#586A64;font-size:{pt(12)}">Ajoutez une photo à ce bien</span>')
    body = f'''<div class="sheet" style="background:#fff">
<div style="display:flex;justify-content:space-between;align-items:center;padding:{mm(9)} {mm(12)}"><div style="display:flex;align-items:center;gap:{mm(3)}">{_logo(ident, mm(14))}
<b style="font-size:{pt(15)}">{e(ident["name"])}</b></div>{f'<span style="font-size:{pt(10)};color:#586A64">Réf. {e(f["reference"])}</span>' if f["reference"] else ""}</div>
<div style="height:{mm(118)};background:#DCE9E1;position:relative;display:flex;align-items:center;justify-content:center;overflow:hidden">{photo}
<span style="position:absolute;left:0;top:{mm(8)};background:{PINE};color:#fff;font-weight:800;font-size:{pt(15)};padding:{mm(3)} {mm(6)}">{e(f["banner"])}</span></div>
<div style="padding:{mm(7)} {mm(12)} 0;flex:1;display:flex;flex-direction:column">
{f'<span style="color:{PINE};font-weight:700;font-size:{pt(13)}">{e(f["place"])}</span>' if f["place"] else ""}
<h1 class="d" style="margin:{mm(1.5)} 0 0;font-size:{pt(34)};line-height:1.02;font-weight:800">{e(product.name[:90])}</h1>{specs}
<div style="display:grid;grid-template-columns:1fr {mm(70)};gap:{mm(8)};margin-top:{mm(6)};flex:1">
<div>{price}{"".join(f'<p style="margin:{mm(1.5)} 0 0;font-size:{pt(9.5)};color:#3F514B;line-height:1.45">{e(n)}</p>' for n in notes)}
{f'<div style="margin-top:{mm(4)};display:flex;align-items:center;gap:{mm(1.2)}">{scale}<span style="margin-left:{mm(3)};font-size:{pt(10)}">{e(energy)}</span></div>' if scale or energy else ""}
{f'<p style="margin:{mm(2)} 0 0;font-size:{pt(9)};color:#3F514B">Dépenses d&#39;énergie estimées : {e(cost)}.</p>' if cost else ""}</div>
<div style="background:{PINE};color:#fff;border-radius:{mm(6)};padding:{mm(5)};display:flex;flex-direction:column;align-items:center;gap:{mm(3)};text-align:center;align-self:start">
<div class="qr" style="width:{mm(45)};padding:{mm(2.5)};background:#fff;border-radius:{mm(3)}">{qr_svg(short_url(qr))}</div>
<b class="d" style="font-size:{pt(16)};line-height:1.05">Photos, visite,<br>questions</b><span style="font-size:{pt(9)};color:{MINT}">{e(short_label(qr))}</span></div></div></div>
<div style="padding:{mm(4)} {mm(12)};border-top:0.3mm solid #D5E0DA;display:flex;justify-content:space-between;align-items:center;gap:{mm(4)};font-size:{pt(8.5)};color:#586A64">
<span>{e(" · ".join(filter(None, [ident["address"], ident["phone"], _card(profile)])))}</span>{BADGE_HTML.format(fs=f"{9*k:.0f}", d=f"{11*k:.0f}")}</div></div>'''
    return _page(f"Affiche {size} — {product.name}", f"{w} {h}", body, "#fff")


def _card(profile: dict) -> str:
    card = (profile.get("card") or "").strip()
    return card if not card or card.lower().startswith("carte") else f"Carte professionnelle {card}"


# ---- Lot 150 : lettre d'invitation par la poste (agences sans e-mail), QR qui ouvre la page « Vous êtes une agence » ----
LETTER_POINTS = (
    "passez en tête des agences de votre quartier ;",
    "recevez toutes les demandes des particuliers, y compris les vendeurs qui demandent une estimation ;",
    "ajoutez votre logo, vos horaires, votre présentation et vos biens ;",
    "accédez à votre espace agence : kit QR, affiches, chiffres de votre fiche.",
)


def social_line() -> str:
    """Lot 158 : « Suivez Immo100 sur Facebook » sous la signature de la lettre (adresse courte, lisible à la main)."""
    links = immo100.social_links()
    if not links:
        return ""
    text = " · ".join(f"{e(label)} : {e(immo100.short_link(link))}" for label, link in links)
    return f'<p style="margin:3mm 0 0;font-size:9pt;color:#586A64">Suivez Immo100 — {text}</p>'


def letter_sheet(agency: DirectoryAgency, qr: AgencyQrCode, today: date) -> str:
    """Une page A4 ; l'adresse tombe dans la fenêtre d'une enveloppe DL (fenêtre à droite)."""
    from app.services.immo100_sirene import CITIES

    city = CITIES.get(agency.city or "", {}).get("label", "votre ville")
    recipient = "<br>".join(e(x) for x in filter(None, [agency.legal_name or agency.name, agency.name if agency.legal_name and
                            agency.legal_name != agency.name else None, agency.address,
                            " ".join(filter(None, [agency.postal_code, (agency.commune or "").upper()]))]))
    points = "".join(f"<li>{e(p)}</li>" for p in LETTER_POINTS)
    months = ("janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août", "septembre", "octobre", "novembre", "décembre")
    return f'''<div class="sheet" style="background:#fff;padding:16mm 18mm 12mm;position:relative;page-break-after:always">
<div style="display:flex;align-items:center;gap:3mm">{ICON.format(s="11mm")}<div><b class="d" style="font-size:17pt;color:{PINE}">Immo100</b>
<div style="font-size:8.5pt;color:#586A64">L'annuaire des agences immobilières · immo100.fr</div></div></div>
<div style="position:absolute;left:110mm;top:48mm;width:85mm;font-size:10.5pt;line-height:1.4">{recipient}</div>
<div style="margin-top:62mm;font-size:10pt;color:#586A64">Le {today.day} {months[today.month - 1]} {today.year}</div>
<p style="margin:7mm 0 0;font-size:11pt"><b>Objet : votre agence est sur Immo100 — revendiquez votre fiche, c'est gratuit</b></p>
<div style="font-size:10.5pt;line-height:1.5;margin-top:5mm">
<p style="margin:0 0 3mm">Madame, Monsieur,</p>
<p style="margin:0 0 3mm">Votre agence <b>{e(agency.name)}</b> figure sur Immo100, l'annuaire des agences immobilières de {e(city)}, établi à partir du registre public Sirene de l'Insee. Les particuliers de votre quartier y cherchent une agence pour acheter, louer, vendre ou faire estimer leur bien.</p>
<p style="margin:0 0 2mm">En revendiquant votre fiche, gratuitement et en 3 minutes, vous :</p>
<ul style="margin:0 0 3mm;padding-left:6mm">{points}</ul>
<p style="margin:0 0 3mm">Immo100 ne touche aucune commission sur vos ventes ou vos locations, et aucune agence ne paie pour passer devant une autre.</p></div>
<div style="display:flex;align-items:center;gap:7mm;margin-top:5mm;background:#EEF5F1;border-radius:5mm;padding:6mm">
<div class="qr" style="width:36mm;flex:none;background:#fff;padding:2mm;border-radius:2mm">{qr_svg(short_url(qr))}</div>
<div><b class="d" style="font-size:15pt;color:{PINE}">Votre fiche vous attend</b>
<p style="margin:2mm 0 0;font-size:10.5pt">Scannez ce code avec votre téléphone, ou tapez <b>{e(short_label(qr))}</b> : la page vous montre ce que votre agence y gagne, puis « C'est mon agence ».</p></div></div>
<p style="margin:7mm 0 0;font-size:10.5pt">Bien cordialement,<br><b>L'équipe Immo100</b></p>{social_line()}
<div style="position:absolute;left:18mm;right:18mm;bottom:10mm;font-size:7.5pt;color:#586A64;border-top:0.3mm solid #D5E0DA;padding-top:2.5mm">
Éditeur : {e(immo100.legal_url())}. Pour corriger ou retirer votre fiche, ou ne plus recevoir de courrier d'Immo100 : {e(immo100.contact_email())},
ou « Signaler une erreur ou demander le retrait » sur votre fiche.</div></div>'''


def letters(items: list, today: date) -> str:
    """Toutes les lettres à imprimer d'un coup (une par page)."""
    body = "".join(letter_sheet(a, qr, today) for a, qr in items) or (
        '<div class="sheet" style="background:#fff;padding:20mm"><p>Aucune lettre à imprimer.</p></div>')
    return _page("Lettres d'invitation Immo100", "210mm 297mm", body, "#fff")
