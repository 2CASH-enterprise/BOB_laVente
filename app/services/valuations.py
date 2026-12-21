"""
Lot 146 — avis de valeur préparé par Bob, fixé et signé par l'agent (décisions du 21/12).

- Ventes comparables : ventes DVF du même code postal, même type (appartement ou maison), surface à ±30 %, des
  24 derniers mois publiés (12 au plus, les plus récentes) ; l'agent coche celles qu'il garde. Les ventes sont FIGÉES
  dans l'avis (le fichier DVF est rechargé chaque mois).
- Calcul : médiane au m² des ventes gardées × surface × (1 + somme des ajustements de l'agent) ; Bob propose une
  fourchette à ±3 % ; c'est l'agent qui fixe les valeurs basse, conseillée et haute.
- Argumentaire : texte fixe rempli avec les chiffres (aucune IA, aucun coût — décision du 21/12), modifiable.
- Document : une page A4 imprimable (ou enregistrée en PDF), au nom de l'agence et de l'agent, avec la mention
  « n'est pas une expertise ». Bob ne l'envoie jamais lui-même.
"""
import html
import re
from datetime import date, datetime, timedelta, timezone
from decimal import ROUND_HALF_UP, Decimal
from statistics import median

from sqlalchemy import select

from app.models.assistant import Valuation
from app.models.pige import DvfSale

TYPES = {"APPARTEMENT": "Appartement", "MAISON": "Maison"}
WINDOW = timedelta(days=730)
MAX_COMPARABLES = 12
SURFACE_MARGIN = 0.30
SPREAD = Decimal("0.03")
MAX_ADJUSTMENTS = 8
ADJUSTMENT_LIMIT = 30  # % par ajustement
SOURCE = "Demandes de valeurs foncières (DVF), données publiques de l'État, publiées avec quelques mois de retard."
NOT_EXPERTISE = ("Cet avis de valeur n'est pas une expertise. Il est établi gratuitement d'après les ventes comparables et "
                 "les caractéristiques du bien, et ne constitue pas un engagement.")


class ValuationError(Exception):
    pass


def e(value) -> str:
    return html.escape(str(value if value is not None else ""), quote=True)


def euros(value) -> str:
    return f"{Decimal(str(value)):,.0f} €".replace(",", "\u202f")


def round_thousand(value: Decimal) -> Decimal:
    return (value / 1000).quantize(Decimal("1"), rounding=ROUND_HALF_UP) * 1000


async def comparables(db, property_type: str, postal_code: str, surface: int) -> list[dict]:
    """Ventes DVF comparables, les plus récentes d'abord ; toutes cochées au départ."""
    rows = (await db.execute(select(DvfSale).where(
        DvfSale.postal_code == postal_code, DvfSale.property_type == property_type))).scalars().all()
    if not rows:
        return []
    latest = max(r.sold_on for r in rows)
    close = [r for r in rows if r.sold_on >= latest - WINDOW and abs(r.surface - surface) <= surface * SURFACE_MARGIN]
    close.sort(key=lambda r: r.sold_on, reverse=True)
    return [{"sold_on": r.sold_on.isoformat(), "commune": r.commune, "surface": r.surface, "rooms": r.rooms,
             "price": float(r.price), "per_m2": round(float(r.price) / r.surface), "kept": True}
            for r in close[:MAX_COMPARABLES]]


def figures(valuation: Valuation) -> dict | None:
    """Médiane au m², étendue, base ajustée et fourchette proposée ; None sans vente gardée."""
    kept = [c for c in valuation.comparables or [] if c.get("kept")]
    if not kept:
        return None
    per_m2 = sorted(c["per_m2"] for c in kept)
    pct = sum((Decimal(str(a.get("pct") or 0)) for a in valuation.adjustments or []), Decimal(0))
    base = Decimal(str(median(per_m2))) * valuation.surface * (1 + pct / 100)
    first = min(c["sold_on"] for c in kept)
    last = max(c["sold_on"] for c in kept)
    return {"count": len(kept), "median_m2": round(median(per_m2)), "low_m2": per_m2[0], "high_m2": per_m2[-1],
            "adjust_pct": float(pct), "base": float(round_thousand(base)),
            "suggest_low": float(round_thousand(base * (1 - SPREAD))), "suggest_high": float(round_thousand(base * (1 + SPREAD))),
            "period": f"{date.fromisoformat(first).strftime('%m/%Y')} à {date.fromisoformat(last).strftime('%m/%Y')}"}


def clean_adjustments(raw) -> list[dict]:
    out = []
    for item in (raw or [])[:MAX_ADJUSTMENTS]:
        if not isinstance(item, dict):
            continue
        label = " ".join(str(item.get("label") or "").split())[:60]
        if not label:
            continue
        try:
            pct = float(str(item.get("pct") or 0).replace(",", ".").replace("%", "").strip() or 0)
        except ValueError:
            raise ValuationError(f"Ajustement « {label} » : indiquez un pourcentage (ex. 3 ou -2).") from None
        if abs(pct) > ADJUSTMENT_LIMIT:
            raise ValuationError(f"Ajustement « {label} » : {ADJUSTMENT_LIMIT} % au plus, en plus ou en moins.")
        out.append({"label": label, "detail": " ".join(str(item.get("detail") or "").split())[:80], "pct": round(pct, 1)})
    return out


def argument(valuation: Valuation, agency_name: str) -> str:
    """Argumentaire vendeur : phrases fixes remplies avec les chiffres ; l'agent le relit et le modifie."""
    f = figures(valuation)
    what = TYPES.get(valuation.property_type, "bien").lower()
    where = valuation.city or valuation.postal_code
    if f is None:
        return (f"Votre {what} à {where} : nous n'avons pas encore assez de ventes comparables publiées pour appuyer "
                "l'avis de valeur sur des chiffres. Notre analyse repose sur la visite du bien et notre connaissance du secteur.")
    kept = [c for c in valuation.comparables if c.get("kept")]
    low = min(c["price"] for c in kept)
    high = max(c["price"] for c in kept)
    n = f["count"]
    parts = [f"{n} vente{'s' if n > 1 else ''} comparable{'s' if n > 1 else ''} au {valuation.postal_code} "
             f"({what}{'s' if n > 1 else ''} de surface proche), de {f['period']} : de {euros(low)} à {euros(high)}, "
             f"soit {euros(f['median_m2'])} le m² en médiane."]
    plus = [a for a in valuation.adjustments or [] if a["pct"] > 0]
    minus = [a for a in valuation.adjustments or [] if a["pct"] < 0]
    if plus:
        parts.append("Votre bien a des atouts qui le placent au-dessus de cette médiane : "
                     + ", ".join((a["detail"] or a["label"]).lower() for a in plus) + ".")
    if minus:
        parts.append("Certains points seront discutés par les acheteurs : "
                     + ", ".join((a["detail"] or a["label"]).lower() for a in minus)
                     + ". Les anticiper avant la mise en vente évite une négociation plus forte.")
    if valuation.dpe in ("F", "G"):
        parts.append(f"Avec un DPE {valuation.dpe}, les acheteurs demanderont le coût des travaux de rénovation énergétique : "
                     "un devis préparé à l'avance rassure et soutient le prix.")
    if valuation.value_mid:
        parts.append(f"Nous vous conseillons une mise en vente autour de {euros(valuation.value_mid)} honoraires inclus.")
    parts.append(f"{agency_name} reste à votre disposition pour en parler.")
    return " ".join(parts)


def clean_values(low, mid, high) -> tuple[Decimal, Decimal, Decimal]:
    try:
        values = [Decimal(str(v)).quantize(Decimal("1")) for v in (low, mid, high)]
    except Exception:  # noqa: BLE001 — valeur illisible
        raise ValuationError("Indiquez les trois valeurs en euros.") from None
    if any(v <= 0 or v > 100_000_000 for v in values):
        raise ValuationError("Indiquez les trois valeurs en euros.")
    if not values[0] <= values[1] <= values[2]:
        raise ValuationError("La valeur conseillée doit être entre la valeur basse et la valeur haute.")
    return tuple(values)


POSTAL_RE = re.compile(r"\b(\d{5})\b")


def postal_from(text: str | None) -> str | None:
    match = POSTAL_RE.search(text or "")
    return match.group(1) if match else None


def to_dict(v: Valuation) -> dict:
    return {"id": str(v.id), "status": v.status, "client_name": v.client_name, "address": v.address,
            "property_type": v.property_type, "property_label": TYPES.get(v.property_type), "postal_code": v.postal_code,
            "city": v.city, "surface": v.surface, "rooms": v.rooms, "land_surface": v.land_surface, "dpe": v.dpe,
            "comparables": v.comparables or [], "adjustments": v.adjustments or [], "figures": figures(v),
            "value_low": float(v.value_low) if v.value_low is not None else None,
            "value_mid": float(v.value_mid) if v.value_mid is not None else None,
            "value_high": float(v.value_high) if v.value_high is not None else None,
            "argument": v.argument, "signed_by": v.signed_by,
            "appointment_id": str(v.appointment_id) if v.appointment_id else None,
            "created_at": v.created_at.isoformat() if v.created_at else None,
            "finalized_at": v.finalized_at.isoformat() if v.finalized_at else None}


def document(v: Valuation, tenant, profile: dict, today: date | None = None) -> str:
    """Page A4 imprimable remise au vendeur (valeurs de l'agent, ventes gardées, analyse, mentions)."""
    from app.services.immo100_kit import _page

    today = today or datetime.now(timezone.utc).date()
    kept = [c for c in v.comparables or [] if c.get("kept")]
    what = TYPES.get(v.property_type, "Bien")
    facts = ", ".join(x for x in (
        f"{v.rooms} pièces" if v.rooms else None, f"{v.surface} m²",
        f"terrain de {v.land_surface} m²" if v.land_surface else None, f"DPE {v.dpe}" if v.dpe else None) if x)
    place = " · ".join(x for x in (v.address, " ".join(x for x in (v.postal_code, v.city) if x)) if x)
    boxes = "".join(
        f'<div style="flex:1;border-radius:10px;padding:12px 14px;{"background:#0A4F45;color:#fff" if key == "mid" else "background:#F1F5F3"}">'
        f'<span style="font-size:11px;color:{"#9FD9B8" if key == "mid" else "#586A64"}">{label}</span>'
        f'<b class="d" style="display:block;font-size:22px">{euros(value) if value is not None else "—"}</b></div>'
        for key, label, value in (("low", "Fourchette basse", v.value_low), ("mid", "Prix conseillé", v.value_mid),
                                  ("high", "Fourchette haute", v.value_high)))
    rows = "".join(
        f'<tr><td>{date.fromisoformat(c["sold_on"]).strftime("%d/%m/%Y")}</td><td>{e(c.get("commune") or v.postal_code)}</td>'
        f'<td>{c["surface"]} m²</td><td>{e(c.get("rooms") or "—")}</td><td>{euros(c["price"])}</td><td>{euros(c["per_m2"])}/m²</td></tr>'
        for c in kept)
    table = (f'<table style="width:100%;border-collapse:collapse;font-size:11.5px;margin-top:6px"><thead><tr style="color:#586A64;'
             f'text-align:left"><th>Date</th><th>Commune</th><th>Surface</th><th>Pièces</th><th>Prix</th><th>Prix au m²</th></tr>'
             f'</thead><tbody>{rows}</tbody></table>') if kept else '<p style="color:#586A64">Pas de vente comparable retenue.</p>'
    card = profile.get("card")
    address = profile.get("address")
    footer = " · ".join(x for x in (f"Carte professionnelle {card}" if card else None, address) if x)
    body = f'''<div class="sheet" style="background:#fff;padding:14mm 15mm;font-size:12px">
<style>td,th{{padding:5px 4px;border-top:1px solid #EEF2F0}}</style>
<div style="display:flex;justify-content:space-between;align-items:center"><b style="font-size:16px">{e(tenant.name)}</b>
<span style="color:#586A64">Le {today.strftime("%d/%m/%Y")}</span></div>
<h1 class="d" style="margin:26px 0 4px;font-size:32px;line-height:1">Avis de valeur</h1>
<div style="font-size:13px;color:#3F514B">{e(what)}{f" · {e(facts)}" if facts else ""}{f" · {e(place)}" if place else ""}{f" · pour {e(v.client_name)}" if v.client_name else ""}</div>
<div style="display:flex;gap:10px;margin-top:20px">{boxes}</div>
<b class="d" style="display:block;font-size:15px;margin-top:20px">Ventes comparables</b>{table}
<div style="color:#586A64;margin-top:4px;font-size:10.5px">Source : {SOURCE}</div>
<b class="d" style="display:block;font-size:15px;margin-top:16px">Notre analyse</b>
<p style="margin:6px 0 0;line-height:1.55;color:#3F514B;white-space:pre-line">{e(v.argument or "")}</p>
<div style="margin-top:auto;border-top:1px solid #D5E0DA;padding-top:10px;display:flex;justify-content:space-between;gap:20px;align-items:flex-end">
<span style="color:#586A64;line-height:1.5;font-size:10.5px;max-width:120mm">{NOT_EXPERTISE}{f"<br>{e(footer)}" if footer else ""}</span>
<span style="text-align:right">{f"<b>{e(v.signed_by)}</b><br>" if v.signed_by else ""}<span style="color:#586A64">{e(tenant.name)}</span></span></div></div>'''
    return _page(f"Avis de valeur — {what} {v.postal_code}", "210mm 297mm", body, background="#fff")
