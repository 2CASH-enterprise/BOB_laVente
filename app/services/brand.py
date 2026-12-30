"""
Lot 148 — « Espace agence Immo100 » : les agences immobilières françaises de Bob voient Bob aux couleurs d'Immo100
(décisions de Thérèse du 22/12 : TOUTES les agences immobilières françaises, mention « Assistant propulsé par Bob ·
AgenC'AI » discrète, secteur immobilier français fermé à l'inscription directe : on entre par « C'est mon agence »).

- Habillage seulement quand immo100.fr est en service (IMMO100_SITE_URL rempli).
- Espace : https://immo100.fr/espace/dashboard/ (nginx relaie /espace/ vers Bob, comme /bob/ sur agenc-ai.com).
- E-mails envoyés À L'AGENCE (pas à ses clients) : nom « Immo100 », en-tête et pied Immo100, liens vers l'espace.
  Le service d'e-mail ne connaît que l'adresse du destinataire : la liste des adresses des agences habillées est
  gardée dans Redis (clé bob:brand:immo100), recalculée toutes les 15 minutes et après chaque revendication.
  Redis injoignable = e-mail aux couleurs de Bob (jamais d'erreur d'envoi pour ça).
"""
import logging
import time

from sqlalchemy import select

logger = logging.getLogger(__name__)

IMMO100 = "IMMO100"
REDIS_KEY = "bob:brand:immo100"
CACHE_SECONDS = 60
POWERED = "Assistant propulsé par Bob"  # lot 178 : plus de mention d'AgenC'AI côté Immo100 (décision du 30/12)

_cache: dict = {"at": 0.0, "emails": frozenset()}
_override: set | None = None  # tests : liste imposée, sans Redis


def site() -> str:
    from app.services import immo100

    return immo100.own_site()


def of(tenant) -> str | None:
    """IMMO100 pour une agence immobilière française quand immo100.fr est en service ; sinon None (Bob)."""
    if tenant is None or not site():
        return None
    return IMMO100 if tenant.business_type == "REAL_ESTATE" and (tenant.country or "").upper() == "FR" else None


def house_of(tenant) -> str | None:
    """Lot 178 — habillage des e-mails envoyés à ce compte, sans dépendre de la liste Redis."""
    return IMMO100 if of(tenant) == IMMO100 else None


def account_name(tenant) -> str:
    """Lot 178 — « espace Immo100 » ou « compte Bob » dans les e-mails de connexion."""
    return "espace Immo100" if of(tenant) == IMMO100 else "compte Bob"


def espace_base() -> str:
    """Adresse du tableau de bord sur immo100.fr (même chemin /dashboard/ que sous agenc-ai.com/bob)."""
    return f"{site()}/espace"


def bob_base() -> str:
    from app.core.config import get_settings

    return get_settings().public_base_url.rstrip("/")


def dashboard_url(tenant, path: str = "") -> str:
    base = espace_base() if of(tenant) else bob_base()
    return f"{base}/dashboard/{path.lstrip('/')}"


def rebrand_links(text: str) -> str:
    """Liens vers le tableau de bord de Bob → les mêmes pages sur immo100.fr/espace."""
    if not site() or not text:
        return text
    return text.replace(f"{bob_base()}/dashboard/", f"{espace_base()}/dashboard/")


# --- Inscription : les agences françaises entrent par Immo100 (décision du 22/12) -----------------------------------

FR_ESTATE_SIGNUP = ("Les agences immobilières françaises ouvrent leur espace sur Immo100 : trouvez votre agence sur "
                    "immo100.fr puis cliquez sur « C'est mon agence ». C'est gratuit.")


def check_signup(business_type: str | None, country: str | None) -> None:
    """Refuse l'inscription directe d'une agence immobilière française (elle passe par « C'est mon agence »)."""
    if business_type == "REAL_ESTATE" and (country or "").upper() == "FR" and site():
        from fastapi import HTTPException

        raise HTTPException(status_code=403, detail=FR_ESTATE_SIGNUP)


# --- Adresses des agences habillées (pour les e-mails) ------------------------------------------------------------

def _redis():
    import redis

    from app.core.config import get_settings

    return redis.Redis.from_url(get_settings().redis_url, socket_connect_timeout=0.3, socket_timeout=0.5)


async def emails(db) -> set[str]:
    from app.models.tenant import Tenant
    from app.models.user import User

    out: set[str] = set()
    if not site():
        return out
    rows = (await db.execute(select(Tenant.id, Tenant.email).where(
        Tenant.business_type == "REAL_ESTATE", Tenant.country == "FR"))).all()
    ids = [r.id for r in rows]
    out |= {(r.email or "").strip().lower() for r in rows if r.email}
    if ids:
        out |= {(e or "").strip().lower() for (e,) in (await db.execute(
            select(User.email).where(User.tenant_id.in_(ids)))).all() if e}
    return out


async def refresh(db) -> int:
    """Recalcule la liste dans Redis (et la mémoire locale). Renvoie le nombre d'adresses."""
    found = await emails(db)
    try:
        client = _redis()
        pipe = client.pipeline()
        pipe.delete(REDIS_KEY)
        if found:
            pipe.sadd(REDIS_KEY, *sorted(found))
        pipe.execute()
    except Exception:  # noqa: BLE001 — sans Redis, les e-mails restent aux couleurs de Bob
        logger.warning("Liste des agences Immo100 non enregistrée (Redis injoignable)")
    _cache.update(at=time.monotonic(), emails=frozenset(found))
    return len(found)


def branded_email(address: str | None) -> bool:
    """Ce destinataire est-il une agence habillée Immo100 ? (lecture synchrone, en cache 60 s)."""
    if not address or not site():
        return False
    address = address.strip().lower()
    if _override is not None:
        return address in _override
    if time.monotonic() - _cache["at"] > CACHE_SECONDS:
        try:
            members = _redis().smembers(REDIS_KEY)
            _cache.update(at=time.monotonic(), emails=frozenset(m.decode() for m in members))
        except Exception:  # noqa: BLE001
            _cache["at"] = time.monotonic()  # on réessaiera dans 60 s
    return address in _cache["emails"]
