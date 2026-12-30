"""
Lot 119 — rôles de l'équipe AgenC'AI dans le Super Admin. Une personne peut cumuler plusieurs rôles : ses droits
s'additionnent. Les droits sont vérifiés par le serveur sur chaque route (security.need) ; l'écran ne fait que cacher
ce qui serait refusé. Mêmes codes de rôles chez Naomy (interrupteur entre les Super Admin, lot suivant).

« Chiffres » d'une boutique = ventes, clients, commissions : seuls Propriétaire et Facturation les voient.
"""
OWNER, SALES, MARKETING, TECH, BILLING, SUPPORT, READONLY, AMBASSADOR = (
    "OWNER", "SALES", "MARKETING", "TECH", "BILLING", "SUPPORT", "READONLY", "AMBASSADOR")
SALES_LEAD = "SALES_LEAD"   # lot 177 : chef des ventes d'Immo100

ROLES = {
    OWNER: ("Propriétaire", "Tout, y compris l'équipe AgenC'AI."),
    SALES: ("Commercial", "Prospection, relances, pré-inscriptions et ratios. Pas les chiffres des boutiques."),
    MARKETING: ("Marketing", "Campagnes e-mail, liens suivis et ratios de prospection."),
    TECH: ("Technique", "Monitoring, modèles et formulaires WhatsApp, coûts IA. Boutiques sans chiffres."),
    BILLING: ("Facturation", "Formules, échéances, commissions, suspensions, coûts IA."),
    SUPPORT: ("Support", "Fiches des boutiques sans chiffres, suspendre / réactiver, secteur."),
    READONLY: ("Lecture seule", "Voit presque tout, sans rien changer. Pas les chiffres des boutiques."),
    # Lot 133 (25/11) — personne extérieure payée à la commission : ne voit que les prospects qu'elle a ajoutés.
    # Lot 177 (29/12) — suit les résultats d'appels de l'équipe Immo100 (et peut appeler lui-même).
    SALES_LEAD: ("Chef des ventes", "Immo100 : voit les résultats d'appels de chaque commercial, jour par jour, et peut appeler."),
    AMBASSADOR: ("Ambassadeur", "Prospecte ses propres contacts : ajoute, relance, suit ses inscrits. Ne voit que ce qu'il a ajouté."),
}

_ALL = frozenset(ROLES)
PERMS = {
    "self": _ALL,                                            # lot 133 : sa propre fiche (GET /me)
    "overview": _ALL - {AMBASSADOR},
    "shops.basic": _ALL - {MARKETING, AMBASSADOR},           # nom, secteur, pays, statut
    "shops.view": frozenset({OWNER, TECH, BILLING, SUPPORT, READONLY}),  # fiche complète, sans chiffres
    "shops.figures": frozenset({OWNER, BILLING}),
    "shops.billing": frozenset({OWNER, BILLING}),          # formule, payé jusqu'au, commission
    "shops.suspend": frozenset({OWNER, BILLING, SUPPORT}),
    "shops.sector": frozenset({OWNER, SUPPORT}),
    "prospects.view": frozenset({OWNER, SALES, MARKETING, READONLY}),
    "prospects.edit": frozenset({OWNER, SALES}),            # fiches, relances, import, export
    "prospects.own": frozenset({AMBASSADOR}),                # lot 133 : ses prospects seulement (ajout, relances, suivi)
    "campaigns.view": frozenset({OWNER, SALES, MARKETING, READONLY}),
    "campaigns.edit": frozenset({OWNER, SALES, MARKETING}),
    "prereg.view": frozenset({OWNER, SALES, SUPPORT, READONLY}),
    "prereg.edit": frozenset({OWNER, SALES}),
    "aicosts.view": frozenset({OWNER, TECH, BILLING, READONLY}),
    "tech.view": frozenset({OWNER, TECH, SUPPORT, READONLY}),
    "tech.edit": frozenset({OWNER, TECH}),
    "plans.view": frozenset({OWNER, BILLING, READONLY}),
    "plans.edit": frozenset({OWNER, BILLING}),
    "team.manage": frozenset({OWNER}),
    "sectors.manage": frozenset({OWNER}),  # lot 138 : ouvrir / fermer un secteur, inviter malgré un secteur fermé
    # Lot 164 — Immo100 (périmètre « Immo100 ») : annuaire, campagnes, appels, journal.
    "immo100.view": frozenset({OWNER, SALES, SALES_LEAD, MARKETING, TECH, SUPPORT, READONLY}),
    "immo100.edit": frozenset({OWNER, SALES, TECH, SUPPORT}),     # adresses, numéros, sites, signalements, imports
    "immo100.campaigns": frozenset({OWNER, SALES, MARKETING}),    # vagues d'invitations
    "immo100.journal": frozenset({OWNER, SALES, MARKETING}),      # articles du journal
    "immo100.calls": frozenset({OWNER, SALES, SALES_LEAD}),       # file d'appels
    "immo100.results": frozenset({OWNER, SALES_LEAD}),            # lot 177 : résultats d'appels de chaque commercial
    "immo100.tests": frozenset({OWNER}),                          # lot 179 : agences de test et liste de contrôle
}

# Lot 164 — périmètre de chaque membre : une seule équipe, une seule connexion ; chacun voit AgenC'AI, Immo100 ou les deux.
AGENCAI, IMMO100 = "AGENCAI", "IMMO100"
SCOPES = {AGENCAI: "AgenC'AI", IMMO100: "Immo100"}
COMMON = frozenset({"self", "team.manage"})                       # hors périmètre
INDEPENDENT_PERMS = frozenset({"self", "immo100.calls"})          # commercial indépendant : sa file d'appels seulement
CHARTER_VERSION = "2026-12-29"   # lot 177 : résultats visibles par les responsables
CHARTER = (
    "Charte de confidentialité et de protection des données — commerciaux indépendants d'Immo100",
    [
        "J'utilise les informations des agences (noms, numéros, adresses e-mail, notes) uniquement pour les appeler au "
        "nom d'Immo100 et leur envoyer le lien de leur fiche. Je ne les copie, ne les exporte et ne les réutilise jamais "
        "pour moi ni pour un tiers, pendant et après ma mission.",
        "J'appelle seulement des agences immobilières, jamais un particulier, toujours moi-même (aucun appel automatique), "
        "et je dis dès le début qui je suis et d'où vient le numéro.",
        "Si une agence ne souhaite plus être contactée, je clique « Ne plus appeler » tout de suite.",
        "Je ne promets aucun prix, aucun chiffre, aucun résultat, et je ne présente jamais Immo100 ou Bob comme un agent "
        "immobilier ou un agent commercial.",
        "Mes notes restent factuelles et professionnelles, sans information sensible sur les personnes.",
        "Mes résultats d'appels (nombre d'appels, issues, e-mails envoyés, fiches revendiquées, notes) sont visibles par "
        "les responsables de l'équipe Immo100, pour le suivi de mon activité. Je vois les miens dans ma file.",
        "Je garde mon accès pour moi seul. Je préviens Immo100 tout de suite en cas de perte, de vol ou de doute.",
        "À la fin de ma mission, mon accès est fermé ; je supprime tout ce que j'aurais pu noter ailleurs.",
    ],
)


def scopes_of(scopes) -> list[str]:
    wanted = set(scopes or [])
    return [s for s in SCOPES if s in wanted]


def scope_of(perm: str) -> str | None:
    if perm in COMMON:
        return None
    return IMMO100 if perm.startswith("immo100.") else AGENCAI


def clean(roles) -> list[str]:
    """Rôles connus, sans doublon, dans l'ordre du tableau."""
    wanted = set(roles or [])
    return [r for r in ROLES if r in wanted]


def perms_for(roles, scopes=None, independent: bool = False) -> list[str]:
    return sorted(p for p in PERMS if can(roles, p, scopes, independent))


def can(roles, perm: str, scopes=None, independent: bool = False) -> bool:
    """Le rôle donne le droit ; le périmètre le limite (lot 164). `scopes` None = les deux périmètres (avant le lot 164)."""
    if not set(roles or []) & PERMS[perm]:
        return False
    if independent and perm not in INDEPENDENT_PERMS:
        return False
    scope = scope_of(perm)
    return scope is None or scopes is None or scope in set(scopes)


def only_own_prospects(roles) -> bool:
    """Lot 133 — ambassadeur sans autre rôle qui voit la prospection : limité aux prospects qu'il a ajoutés."""
    return can(roles, "prospects.own") and not can(roles, "prospects.view")


def catalogue() -> list[dict]:
    return [{"code": code, "label": label, "description": text} for code, (label, text) in ROLES.items()]
