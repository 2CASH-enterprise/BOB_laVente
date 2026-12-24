"""Lot 152 — l'espace agence Immo100 réunit tous les agents : cartes « Votre équipe » et actions du jour des agents."""
from datetime import date
from urllib.parse import urlencode

from fastapi import APIRouter, Body, Depends, Request
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.security import CurrentUser, get_current_user
from app.models.tenant import Tenant
from app.services import espace_agents

router = APIRouter(prefix="/api/v1/tenants/me/espace", tags=["espace"])


@router.get("")
async def espace(user: CurrentUser = Depends(get_current_user), db: AsyncSession = Depends(get_db)) -> dict:
    tenant = await db.get(Tenant, user.tenant_id)
    return await espace_agents.view(db, tenant, user.user_id, user.role)


# Lot 153 (contrat 1.10) : Naomy prévient Bob quand ses actions à valider changent (signature « espace-v1 »).
events_router = APIRouter(tags=["espace"])


@events_router.post(espace_agents.EVENT_PATH, include_in_schema=False)
async def espace_event(request: Request, db: AsyncSession = Depends(get_db)):
    body = await request.body()
    target = espace_agents.public_target(request.url.path, request.url.query)
    try:
        result = await espace_agents.receive_event(db, request.headers, target, body)
    except espace_agents.EventError as exc:
        return JSONResponse(status_code=exc.status, content=exc.body(), headers={"X-Espace-Version": espace_agents.VERSION})
    return JSONResponse(content={"ok": bool(result.get("ok"))}, headers={"X-Espace-Version": espace_agents.VERSION})


# Lot 155 : rubrique « Naomy, Assistante CM » — Bob relaie vers Naomy (signature « espace-v1 »), contrôle les rôles et ne
# laisse jamais le navigateur parler à Naomy.
def _error(exc: espace_agents.ProxyError) -> JSONResponse:
    return JSONResponse(status_code=exc.status, content=exc.body())


async def _run(user, db, work):
    tenant = await db.get(Tenant, user.tenant_id)
    try:
        return await work(tenant)
    except espace_agents.ProxyError as exc:
        return _error(exc)


@router.post("/naomy/activer")
async def naomy_activate(user: CurrentUser = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    return await _run(user, db, lambda t: espace_agents.activate(db, t, user.user_id, user.role))


@router.post("/naomy/relier-meta")
async def naomy_link_meta(user: CurrentUser = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    async def work(tenant):
        espace_agents.need(espace_agents.can_validate(user.role))
        data = await espace_agents.relay(db, tenant, user.user_id, user.role, "POST", "/actions",
                                         {"element_id": "meta:relier", "action": "relier_meta"})
        if not espace_agents.meta_url_ok(data.get("url")):
            raise espace_agents.ProxyError(502, "adresse_refusee", "Naomy n'a pas renvoyé une adresse de liaison valable.")
        return {"url": data["url"]}
    return await _run(user, db, work)


@router.get("/naomy/publications")
async def naomy_posts(statut: str = "A_VALIDER", page: int = 1, user: CurrentUser = Depends(get_current_user),
                      db: AsyncSession = Depends(get_db)):
    async def work(tenant):
        if statut not in espace_agents.STATUTS or not 1 <= page <= 500:
            raise espace_agents.ProxyError(400, "requete_invalide", "Liste inconnue.")
        return await espace_agents.relay(db, tenant, user.user_id, user.role, "GET",
                                         "/publications?" + urlencode({"statut": statut, "page": page}))
    return await _run(user, db, work)


@router.get("/naomy/publications/{post_id}")
async def naomy_post(post_id: str, user: CurrentUser = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    return await _run(user, db, lambda t: espace_agents.relay(
        db, t, user.user_id, user.role, "GET", f"/publications/{espace_agents.check_id(post_id)}"))


@router.put("/naomy/publications/{post_id}")
async def naomy_post_edit(post_id: str, payload: dict = Body(...), user: CurrentUser = Depends(get_current_user),
                          db: AsyncSession = Depends(get_db)):
    async def work(tenant):
        espace_agents.need(espace_agents.can_edit(user.role), "Votre rôle permet seulement de consulter.")
        body = {}
        if isinstance(payload.get("texte"), str):
            if len(payload["texte"]) > espace_agents.TEXT_MAX:  # jamais coupé en silence
                raise espace_agents.ProxyError(422, "texte_trop_long",
                                               f"Le texte dépasse {espace_agents.TEXT_MAX} caractères.")
            body["texte"] = payload["texte"]
        if payload.get("date_prevue") is not None:  # changer la date : propriétaire ou administrateur
            espace_agents.need(espace_agents.can_validate(user.role))
            body["date_prevue"] = espace_agents.paris_date(payload["date_prevue"])
        if not body:
            raise espace_agents.ProxyError(400, "requete_invalide", "Rien à modifier.")
        return await espace_agents.relay(db, tenant, user.user_id, user.role, "PUT",
                                         f"/publications/{espace_agents.check_id(post_id)}", body)
    return await _run(user, db, work)


@router.post("/naomy/publications/{post_id}/{action}")
async def naomy_post_action(post_id: str, action: str, payload: dict = Body(default={}),
                            user: CurrentUser = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    async def work(tenant):
        if action not in espace_agents.POST_ACTIONS:
            raise espace_agents.ProxyError(404, "action_inconnue", "Action inconnue.")
        espace_agents.need(espace_agents.can_edit(user.role), "Votre rôle permet seulement de consulter.")
        if espace_agents.POST_ACTIONS[action]:
            espace_agents.need(espace_agents.can_validate(user.role))
        key = {"refuser": "motif", "autre-version": "consigne"}.get(action)
        body = {key: str(payload[key])[:300]} if key and payload.get(key) else {}
        return await espace_agents.relay(db, tenant, user.user_id, user.role, "POST",
                                         f"/publications/{espace_agents.check_id(post_id)}/{action}", body)
    return await _run(user, db, work)


@router.get("/naomy/biens-sans-post")
async def naomy_without_post(user: CurrentUser = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    return await _run(user, db, lambda t: espace_agents.relay(db, t, user.user_id, user.role, "GET", "/biens-sans-post"))


@router.get("/naomy/resultats")
async def naomy_results(du: date, au: date, page: int = 1, user: CurrentUser = Depends(get_current_user),
                        db: AsyncSession = Depends(get_db)):
    async def work(tenant):
        if au < du or (au - du).days > 92 or not 1 <= page <= 500:
            raise espace_agents.ProxyError(400, "requete_invalide", "Période de 92 jours au plus.")
        return await espace_agents.relay(db, tenant, user.user_id, user.role, "GET",
                                         "/resultats?" + urlencode({"du": du.isoformat(), "au": au.isoformat(), "page": page}))
    return await _run(user, db, work)


@router.get("/naomy/reglages")
async def naomy_settings(user: CurrentUser = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    return await _run(user, db, lambda t: espace_agents.relay(db, t, user.user_id, user.role, "GET", "/reglages"))


@router.put("/naomy/reglages")
async def naomy_settings_edit(payload: dict = Body(...), user: CurrentUser = Depends(get_current_user),
                              db: AsyncSession = Depends(get_db)):
    async def work(tenant):
        espace_agents.need(espace_agents.can_validate(user.role))
        values = payload.get("valeurs") if isinstance(payload.get("valeurs"), dict) else {}
        clean = {espace_agents.check_id(k): v for k, v in list(values.items())[:40]
                 if isinstance(v, (str, int, float, bool)) or v is None}
        return await espace_agents.relay(db, tenant, user.user_id, user.role, "PUT", "/reglages", {"valeurs": clean})
    return await _run(user, db, work)
