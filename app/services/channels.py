"""
Lot 171 (28/12, décisions de Thérèse) — les canaux de Bob marchent SEULS ou ENSEMBLE.

- Abonnement « Bob multicanal » PAR DÉFAUT : tous les canaux, y compris ceux qui sortiront (site, RCS).
- Ou un seul canal (WHATSAPP, PHONE, SITE, RCS), fixé par le Super Admin.
- L'agence active ou coupe seulement les canaux compris (aujourd'hui : WhatsApp ; le téléphone a son propre
  bouton « Activer » dans « Bob au téléphone »).
- Ensemble : une seule fiche client par numéro (projet, rendez-vous, accords), et Bob sur WhatsApp connaît le résumé
  du dernier appel. Au téléphone, Bob ne lit jamais à l'appelant ce qu'il sait de lui (numéro falsifiable).
"""
CHANNELS = {
    "WHATSAPP": ("Bob sur WhatsApp", "Répond à vos clients sur WhatsApp, à toute heure"),
    "PHONE": ("Bob au téléphone", "Décroche quand vous ne pouvez pas"),
    "SITE": ("Bob sur votre site", "Fenêtre de discussion sur le site de l'agence"),
    "RCS": ("Bob en RCS", "Messages enrichis sur les téléphones Android"),
}
LIVE = ("WHATSAPP", "PHONE", "SITE")  # disponibles aujourd'hui (SITE : lot 174) ; RCS : « bientôt »
PLANS = {"MULTI": "Bob multicanal", "WHATSAPP": "Bob sur WhatsApp seul", "PHONE": "Bob au téléphone seul",
         "SITE": "Bob sur votre site seul", "RCS": "Bob en RCS seul"}
TOGGLABLE = ("WHATSAPP", "SITE")


def plan(tenant) -> str:
    value = getattr(tenant, "bob_plan", None) or "MULTI"
    return value if value in PLANS else "MULTI"


def included(tenant) -> set[str]:
    p = plan(tenant)
    return set(CHANNELS) if p == "MULTI" else {p}


def enabled(tenant, channel: str) -> bool:
    """Canal compris, disponible et pas coupé par l'agence."""
    return channel in LIVE and channel in included(tenant) and channel not in (getattr(tenant, "channels_off", None) or [])


def plan_label(tenant) -> str:
    p = plan(tenant)
    if p != "MULTI":
        return PLANS[p]
    names = [{"WHATSAPP": "WhatsApp", "PHONE": "téléphone", "SITE": "site"}[c] for c in LIVE]
    live = ", ".join(names[:-1]) + " et " + names[-1] if len(names) > 1 else names[0]
    return f"Bob multicanal ({live})"


def view(tenant, phone_active: bool) -> dict:
    rows = []
    for code, (label, desc) in CHANNELS.items():
        if code not in LIVE:
            state = "SOON"
        elif code not in included(tenant):
            state = "NOT_INCLUDED"
        elif code == "PHONE":
            state = "ON" if phone_active else "OFF"
        else:
            state = "OFF" if code in (tenant.channels_off or []) else "ON"
        rows.append({"code": code, "label": label, "description": desc, "state": state, "togglable": code in TOGGLABLE})
    return {"plan": plan(tenant), "plan_label": plan_label(tenant), "channels": rows}
