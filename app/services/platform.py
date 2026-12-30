"""
Lot 178 (30/12, validé par Thérèse, maquette « Lot Y ») — cloisonnement Immo100 / AgenC'AI.

Une même application sert deux plateformes : immo100.fr/espace (agences immobilières françaises, habillage Immo100,
lot 148) et agenc-ai.com/bob (toutes les autres boutiques). Chaque compte appartient à UNE plateforme, fixée par son
activité (brand.of : agence immobilière française quand immo100.fr est en service → Immo100 ; sinon AgenC'AI).
Le serveur refuse, à chaque requête et à chaque connexion, un compte utilisé sur l'autre plateforme : connexion,
lien de connexion, code de double vérification, session « rester connecté » et tout appel avec un jeton.

La plateforme de la requête vient de l'en-tête Host (nginx transmet `proxy_set_header Host $host` sur les deux
sites, vérifié le 30/12). Une autre adresse (appels internes, tests, IP du serveur) n'est pas contrôlée : le
cloisonnement porte sur ce que voit une personne dans son navigateur, les données restent séparées par boutique.
Les comptes de démonstration (is_demo) ne sont jamais contrôlés : la démo vit sur agenc-ai.com.
"""
from fastapi import HTTPException, status

IMMO100, AGENCAI = "IMMO100", "AGENCAI"
HOSTS = {"immo100.fr": IMMO100, "www.immo100.fr": IMMO100, "agenc-ai.com": AGENCAI, "www.agenc-ai.com": AGENCAI}
HEADER = "X-Bob-Platform"          # plateforme du compte, renvoyée avec le refus
URL_HEADER = "X-Bob-Platform-Url"  # où se connecter
MESSAGES = {
    IMMO100: "Votre espace agence est sur Immo100 : connectez-vous sur immo100.fr/espace avec les mêmes identifiants.",
    AGENCAI: "Cet espace est réservé aux agences d'Immo100. Connectez-vous à l'adresse où vous avez créé votre compte.",
}


def of_request(request) -> str | None:
    host = (request.headers.get("host") or "").split(":")[0].strip().lower() if request is not None else ""
    return HOSTS.get(host)


def of_tenant(tenant) -> str | None:
    if tenant is None or getattr(tenant, "is_demo", False):
        return None
    from app.services import brand

    return IMMO100 if brand.of(tenant) == brand.IMMO100 else AGENCAI


def home_url(platform: str) -> str:
    from app.services import brand

    return f"{brand.espace_base()}/dashboard/" if platform == IMMO100 else f"{brand.bob_base()}/dashboard/"


def refusal(request, tenant) -> HTTPException | None:
    """403 si le compte est utilisé sur l'autre plateforme ; None sinon."""
    here, owner = of_request(request), of_tenant(tenant)
    if here is None or owner is None or here == owner:
        return None
    return HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=MESSAGES[owner],
                         headers={HEADER: owner, URL_HEADER: home_url(owner) if owner == IMMO100 else ""})


def check(request, tenant) -> None:
    error = refusal(request, tenant)
    if error is not None:
        raise error
