from datetime import date
from decimal import Decimal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.services.business_type import (CAR_DEALERSHIP, INSURANCE_BROKER, ONLINE_STORE, REAL_ESTATE, RESTAURANT, SOFTWARE, only_insurance,
                                         only_online_store, only_real_estate, only_sellers, require_business)
from app.core.database import get_db
from app.core.security import CurrentUser, get_current_user, require_role
from app.models.messaging_settings import KillSwitch, OutboundMode, TenantMessagingSettings
from app.models.tenant import Tenant

router = APIRouter(prefix="/api/v1/tenants", tags=["tenants"])


class TenantResponse(BaseModel):
    id: UUID
    name: str
    country: str
    currency: str
    plan: str
    website_url: str | None
    company_profile: str | None
    payment_link: str | None
    default_bob_category: str | None = None  # lot 78
    call_phone: str | None = None  # lot 116
    active: bool
    # Lot 51 — Bob en pause pour toute la boutique, ou échéance proche : bandeau du tableau de bord.
    bob_status: dict | None = None
    # Lot 148 — « IMMO100 » : agence immobilière française, espace aux couleurs d'Immo100 (sinon None).
    brand: str | None = None
    brand_url: str | None = None
    # Lot 73 e — photo de profil WhatsApp Business (barre latérale), si elle existe.
    logo_url: str | None = None
    # Lot 171 — canaux de Bob compris dans l'abonnement et disponibles (WHATSAPP, PHONE) : l'espace s'adapte.
    channels: list[str] | None = None

    model_config = ConfigDict(from_attributes=True)


class TenantProfileUpdate(BaseModel):
    name: str | None = None
    website_url: str | None = None
    company_profile: str | None = None
    payment_link: str | None = None
    default_bob_category: str | None = None  # lot 78 — catégorie par défaut des nouveaux produits
    call_phone: str | None = None  # lot 116 — numéro pour le bouton « 📞 Appeler »


@router.get("/me", response_model=TenantResponse)
async def get_my_tenant(
    current_user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> TenantResponse:
    """
    Retourne UNIQUEMENT le tenant de l'utilisateur authentifié.
    Aucun tenant_id n'est accepté en paramètre : impossible de consulter un autre tenant (section 30).
    """
    tenant = await db.get(Tenant, current_user.tenant_id)
    if tenant is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Compte introuvable")
    from app.services import bob_pause

    from app.services.wa_account_info import profile_url

    from app.services import brand

    from app.services import channels

    house = brand.of(tenant)
    return TenantResponse.model_validate(tenant).model_copy(update={
        "bob_status": bob_pause.status(tenant).as_dict(), "logo_url": profile_url(tenant.id), "brand": house,
        "brand_url": f"{brand.espace_base()}/dashboard/" if house else None,
        "channels": sorted(c for c in channels.LIVE if c in channels.included(tenant))})


@router.put("/me/profile", response_model=TenantResponse, dependencies=[Depends(require_role("ADMIN"))])
async def update_tenant_profile(
    payload: TenantProfileUpdate,
    current_user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Tenant:
    tenant = await db.get(Tenant, current_user.tenant_id)
    if tenant is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Compte introuvable")

    changes = payload.model_dump(exclude_unset=True)
    if changes.get("default_bob_category"):
        from app.services.product_sheets import is_category

        if not is_category(changes["default_bob_category"]):
            raise HTTPException(status_code=422, detail="Catégorie inconnue")
    if "call_phone" in changes:  # lot 116 : un numéro plausible, ou vide (= le numéro WhatsApp)
        from app.services.call_button import clean_phone

        raw = (changes["call_phone"] or "").strip()
        if raw and clean_phone(raw) is None:
            raise HTTPException(status_code=422, detail="Numéro pour les appels invalide (8 à 15 chiffres)")
        changes["call_phone"] = raw[:32] or None
    for field, value in changes.items():
        setattr(tenant, field, value)

    await db.commit()
    await db.refresh(tenant)
    return tenant


# Le changement de plan n'est volontairement PAS self-service : il passera par le
# paiement réel ou le dashboard Super Admin (à construire), jamais par le tenant
# lui-même — évite qu'un compte se passe payant sans jamais avoir payé.


class BusinessTypeOption(BaseModel):
    code: str
    label: str
    hint: str | None = None  # lot 53 : précision en gris (« En ligne et physique »)
    description: str


class BusinessTypeResponse(BaseModel):
    business_type: str
    chosen: bool
    options: list[BusinessTypeOption]


class BusinessTypeUpdate(BaseModel):
    business_type: str


def _business_type_response(tenant: Tenant, allowed: set[str] | None = None) -> BusinessTypeResponse:
    from app.services.business_type import BUSINESS_TYPES, normalize

    current = normalize(tenant.business_type)
    return BusinessTypeResponse(
        business_type=current,
        chosen=tenant.business_type_chosen_at is not None,
        # Lot 138 : seulement les secteurs ouverts (ou invités), et toujours celui de la boutique.
        options=[BusinessTypeOption(code=code, **info) for code, info in BUSINESS_TYPES.items()
                 if allowed is None or code in allowed or code == current],
    )


@router.get("/me/business-type", response_model=BusinessTypeResponse)
async def get_business_type(
    request: Request,
    current_user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> BusinessTypeResponse:
    """Lot 24 — type d'activité de la boutique, et s'il a déjà été choisi (écran d'après inscription)."""
    from app.services import sector_access

    tenant = await db.get(Tenant, current_user.tenant_id)
    if tenant is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Compte introuvable")
    return _business_type_response(tenant, await sector_access.allowed_sectors(db, request))


@router.put("/me/business-type", response_model=BusinessTypeResponse, dependencies=[Depends(require_role("ADMIN"))])
async def update_business_type(
    payload: BusinessTypeUpdate,
    request: Request,
    current_user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> BusinessTypeResponse:
    from datetime import datetime, timezone

    from app.services.audit import log_audit_event
    from app.services.business_type import BUSINESS_TYPES

    if payload.business_type not in BUSINESS_TYPES:
        raise HTTPException(status_code=422, detail="Type d'activité inconnu")
    tenant = await db.get(Tenant, current_user.tenant_id)
    if tenant is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Compte introuvable")
    if tenant.business_type_chosen_at is not None:
        # Lot 32 — choisi une seule fois, à l'inscription. Un changement se demande au support Bob,
        # qui le fait depuis l'Admin (les fonctions et les données ne sont pas les mêmes).
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Le type d'activité a déjà été choisi. Pour le changer, contactez le support Bob.",
        )
    if payload.business_type != tenant.business_type:  # lot 138 : pas vers un secteur fermé (sauf invitation)
        from app.services import brand, sector_access

        brand.check_signup(payload.business_type, tenant.country)  # lot 148
        await sector_access.check(db, request, payload.business_type)
    previous = tenant.business_type
    tenant.business_type = payload.business_type
    tenant.business_type_chosen_at = datetime.now(timezone.utc)
    from app.services.launch_kit import follow_sector

    await follow_sector(db, tenant, previous)  # lot 105 a : le message du kit suit le secteur
    if payload.business_type == "INSURANCE_BROKER":
        from app.services.insurance import seed_products

        await seed_products(db, tenant)  # lot 53 : produits d'assurance par défaut, sans prix
    await log_audit_event(
        db, actor=str(current_user.user_id), action="BUSINESS_TYPE_CHANGED", tenant_id=tenant.id,
        details={"from": previous, "to": payload.business_type},
    )
    await db.commit()
    await db.refresh(tenant)
    return _business_type_response(tenant)


class MessagingSettingsResponse(BaseModel):
    outbound_mode: str
    kill_switch: str
    daily_outbound_limit: int
    templates_only: bool

    model_config = ConfigDict(from_attributes=True)


class MessagingSettingsUpdate(BaseModel):
    outbound_mode: OutboundMode | None = None
    daily_outbound_limit: int | None = None
    templates_only: bool | None = None
    # kill_switch volontairement absent ici : réservé à l'ADMIN plateforme (section 56.8), pas au tenant


@router.get("/me/messaging-settings", response_model=MessagingSettingsResponse)
async def get_messaging_settings(
    current_user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> TenantMessagingSettings:
    stmt = select(TenantMessagingSettings).where(TenantMessagingSettings.tenant_id == current_user.tenant_id)
    settings = (await db.execute(stmt)).scalar_one_or_none()
    if settings is None:
        # Section 56.2 — comportement par défaut le plus restrictif tant que rien n'est configuré
        settings = TenantMessagingSettings(
            tenant_id=current_user.tenant_id,
            outbound_mode=OutboundMode.AI_ONLY,
            kill_switch=KillSwitch.ALLOWED,
        )
        db.add(settings)
        await db.commit()
        await db.refresh(settings)
    return settings


@router.put(
    "/me/messaging-settings",
    response_model=MessagingSettingsResponse,
    dependencies=[Depends(require_role("ADMIN"))],
)
async def update_messaging_settings(
    payload: MessagingSettingsUpdate,
    current_user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> TenantMessagingSettings:
    stmt = select(TenantMessagingSettings).where(TenantMessagingSettings.tenant_id == current_user.tenant_id)
    settings = (await db.execute(stmt)).scalar_one_or_none()
    if settings is None:
        settings = TenantMessagingSettings(tenant_id=current_user.tenant_id)
        db.add(settings)

    for field, value in payload.model_dump(exclude_unset=True).items():
        setattr(settings, field, value)

    await db.commit()
    await db.refresh(settings)
    return settings


class FollowupSettingsResp(BaseModel):
    enabled: bool
    first_followup_hours: int
    first_message: str
    second_followup_hours: int
    second_message: str
    offer_text: str | None = None  # lot 49 : offre du moment, citée dans les emails de relance
    offer_code: str | None = None
    offer_ends_on: date | None = None
    eligible_recipients: int = 0  # clients avec email ET accord pour les offres

    model_config = ConfigDict(from_attributes=True)


class FollowupSettingsReq(BaseModel):
    enabled: bool | None = None
    first_followup_hours: int | None = Field(default=None, ge=1, le=720)
    first_message: str | None = Field(default=None, min_length=1, max_length=1000)
    second_followup_hours: int | None = Field(default=None, ge=1, le=720)
    second_message: str | None = Field(default=None, min_length=1, max_length=1000)
    offer_text: str | None = Field(default=None, max_length=500)
    offer_code: str | None = Field(default=None, max_length=40)
    offer_ends_on: date | None = None


async def _followup_settings(db, tenant_id):
    from app.models.followup_settings import TenantFollowupSettings

    settings = (await db.execute(
        select(TenantFollowupSettings).where(TenantFollowupSettings.tenant_id == tenant_id)
    )).scalar_one_or_none()
    if settings is None:
        settings = TenantFollowupSettings(tenant_id=tenant_id)
        db.add(settings)
        await db.commit()
        await db.refresh(settings)
    return settings


async def _followup_response(db, tenant_id, settings) -> FollowupSettingsResp:
    from app.services.followup_service import eligible_recipients

    out = FollowupSettingsResp.model_validate(settings)
    out.eligible_recipients = await eligible_recipients(db, tenant_id)
    return out


@router.get("/me/followup-settings", response_model=FollowupSettingsResp)
async def get_followup_settings(
    current_user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    return await _followup_response(db, current_user.tenant_id, await _followup_settings(db, current_user.tenant_id))


@router.put(
    "/me/followup-settings", response_model=FollowupSettingsResp, dependencies=[Depends(require_role("ADMIN"))]
)
async def update_followup_settings(
    payload: FollowupSettingsReq,
    current_user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    settings = await _followup_settings(db, current_user.tenant_id)
    for field, value in payload.model_dump(exclude_unset=True).items():
        if field in ("offer_text", "offer_code") and isinstance(value, str):
            value = value.strip() or None  # champ vidé = plus d'offre
        if field in ("first_message", "second_message") and isinstance(value, str):
            value = value.strip()
            if not value:
                raise HTTPException(status_code=422, detail="Le message de relance ne peut pas être vide.")
        setattr(settings, field, value)
    await db.commit()
    await db.refresh(settings)
    return await _followup_response(db, current_user.tenant_id, settings)


@router.get("/me/followup-preview")
async def preview_followup_email(
    stage: int = Query(default=1, ge=1, le=2),
    current_user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Lot 49 — aperçu de l'email de relance, avec un client fictif (rien n'est envoyé)."""
    import uuid as _uuid
    from datetime import datetime as _dt, timezone as _tz

    from app.models.customer import Customer
    from app.models.product import Product
    from app.services.followup_service import build_followup_email

    tenant = await db.get(Tenant, current_user.tenant_id)
    settings = await _followup_settings(db, current_user.tenant_id)
    sample = (await db.execute(select(Product.name).where(
        Product.tenant_id == current_user.tenant_id, Product.active.is_(True)).limit(1))).scalar_one_or_none()
    fake = Customer(id=_uuid.uuid4(), tenant_id=tenant.id, whatsapp_number="0", first_name="Awa", email="client@exemple.com")
    mail = await build_followup_email(db, tenant, fake, settings, stage - 1, _dt.now(_tz.utc), viewed=sample)
    return {"subject": mail["subject"], "body": mail["body"]}


class NegotiationSettingsResp(BaseModel):
    enabled: bool
    max_discount_pct: float
    max_rounds: int

    model_config = ConfigDict(from_attributes=True)


class NegotiationSettingsReq(BaseModel):
    enabled: bool | None = None
    max_discount_pct: float | None = None
    max_rounds: int | None = None


@router.get("/me/negotiation-settings", response_model=NegotiationSettingsResp, dependencies=[Depends(only_online_store())])
async def get_negotiation_settings(
    current_user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    from app.models.negotiation_settings import TenantNegotiationSettings

    stmt = select(TenantNegotiationSettings).where(TenantNegotiationSettings.tenant_id == current_user.tenant_id)
    settings = (await db.execute(stmt)).scalar_one_or_none()
    if settings is None:
        settings = TenantNegotiationSettings(tenant_id=current_user.tenant_id)
        db.add(settings)
        await db.commit()
        await db.refresh(settings)
    return settings


@router.put(
    "/me/negotiation-settings", response_model=NegotiationSettingsResp,
    dependencies=[Depends(require_role("ADMIN")), Depends(only_online_store())],
)
async def update_negotiation_settings(
    payload: NegotiationSettingsReq,
    current_user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    from app.models.negotiation_settings import TenantNegotiationSettings

    stmt = select(TenantNegotiationSettings).where(TenantNegotiationSettings.tenant_id == current_user.tenant_id)
    settings = (await db.execute(stmt)).scalar_one_or_none()
    if settings is None:
        settings = TenantNegotiationSettings(tenant_id=current_user.tenant_id)
        db.add(settings)

    for field, value in payload.model_dump(exclude_unset=True).items():
        setattr(settings, field, value)

    await db.commit()
    await db.refresh(settings)
    return settings


# ---------------------------------------------------------------------------
# Règles de transmission à un humain (lot 13)
# ---------------------------------------------------------------------------

class HandoffSettingsResp(BaseModel):
    refund_transfer: bool
    complaint_policy: str
    discount_policy: str
    ai_outage_policy: str = "RETRY_LATER"
    human_request_transfer: bool = True  # non réglable : affiché pour information


class HandoffSettingsReq(BaseModel):
    refund_transfer: bool | None = None
    complaint_policy: Literal["TRY_FIRST", "TRANSFER"] | None = None
    discount_policy: Literal["FIXED_PRICES", "TRANSFER"] | None = None
    ai_outage_policy: Literal["RETRY_LATER", "CALLBACK"] | None = None


def _handoff_resp(row) -> HandoffSettingsResp:
    from app.services.handoff_rules import HandoffSettingsView

    view = row or HandoffSettingsView()
    return HandoffSettingsResp(
        refund_transfer=view.refund_transfer, complaint_policy=view.complaint_policy,
        discount_policy=view.discount_policy, ai_outage_policy=getattr(view, "ai_outage_policy", None) or "RETRY_LATER",
    )


@router.get("/me/handoff-settings", response_model=HandoffSettingsResp)
async def get_handoff_settings(
    current_user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Sans réglage enregistré : valeurs par défaut (aucune ligne créée à la lecture)."""
    from app.models.handoff_settings import TenantHandoffSettings

    row = (await db.execute(
        select(TenantHandoffSettings).where(TenantHandoffSettings.tenant_id == current_user.tenant_id)
    )).scalar_one_or_none()
    return _handoff_resp(row)


@router.put("/me/handoff-settings", response_model=HandoffSettingsResp, dependencies=[Depends(require_role("ADMIN"))])
async def update_handoff_settings(
    payload: HandoffSettingsReq,
    current_user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    from app.models.handoff_settings import TenantHandoffSettings

    row = (await db.execute(
        select(TenantHandoffSettings).where(TenantHandoffSettings.tenant_id == current_user.tenant_id)
    )).scalar_one_or_none()
    if row is None:
        row = TenantHandoffSettings(
            tenant_id=current_user.tenant_id, refund_transfer=True, complaint_policy="TRY_FIRST",
            discount_policy="FIXED_PRICES", ai_outage_policy="RETRY_LATER",
        )
        db.add(row)
    for field, value in payload.model_dump(exclude_unset=True).items():
        if value is not None:
            setattr(row, field, value)
    from app.services.audit import log_audit_event

    await log_audit_event(
        db, actor=str(current_user.user_id), action="HANDOFF_SETTINGS_UPDATED", tenant_id=current_user.tenant_id,
        details=payload.model_dump(exclude_unset=True),
    )
    await db.commit()
    await db.refresh(row)
    return _handoff_resp(row)


# ---------------------------------------------------------------------------
# Stratégies de réponse aux objections (lot 15)
# ---------------------------------------------------------------------------

class StrategySettingsReq(BaseModel):
    disabled: list[str]


@router.get("/me/strategy-settings")
async def get_strategy_settings(
    current_user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Bibliothèque groupée par objection, avec l'état activé/désactivé pour ce commerce."""
    from app.services.strategy_service import disabled_strategies, knowledge_categories, library_with_state

    known = await knowledge_categories(db, current_user.tenant_id)
    tenant = await db.get(Tenant, current_user.tenant_id)  # lot 45 : les stratégies de son activité
    return {"objections": library_with_state(await disabled_strategies(db, current_user.tenant_id), known, tenant.business_type)}


@router.put("/me/strategy-settings", dependencies=[Depends(require_role("ADMIN"))])
async def update_strategy_settings(
    payload: StrategySettingsReq,
    current_user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    from app.models.strategy_settings import TenantStrategySettings
    from app.services.audit import log_audit_event
    from app.services.strategy_service import knowledge_categories, library_with_state, validate_disabled

    disabled = sorted(set(payload.disabled))
    business_type = (await db.get(Tenant, current_user.tenant_id)).business_type
    error = validate_disabled(disabled, business_type)
    if error:
        raise HTTPException(status_code=422, detail=error)

    row = (await db.execute(
        select(TenantStrategySettings).where(TenantStrategySettings.tenant_id == current_user.tenant_id)
    )).scalar_one_or_none()
    if row is None:
        row = TenantStrategySettings(tenant_id=current_user.tenant_id, disabled_strategies=disabled)
        db.add(row)
    else:
        row.disabled_strategies = disabled
    await log_audit_event(
        db, actor=str(current_user.user_id), action="STRATEGY_SETTINGS_UPDATED", tenant_id=current_user.tenant_id,
        details={"disabled": disabled},
    )
    await db.commit()
    return {"objections": library_with_state(set(disabled), await knowledge_categories(db, current_user.tenant_id), business_type)}


# ---------------------------------------------------------------------------
# Lot 38 — tutoiement / vouvoiement des clients (boutique en ligne)
# ---------------------------------------------------------------------------

class AddressFormReq(BaseModel):
    address_form: Literal["VOUS", "TU"]


def _address_form_response(form: str) -> dict:
    from app.services.address_form import ADDRESS_FORMS, VOUS, preview

    return {
        "address_form": form,
        "options": [{"code": code, "label": label, "preview": preview(code)} for code, label in ADDRESS_FORMS.items()],
        "default": VOUS,
    }


@router.get("/me/address-form", dependencies=[Depends(only_online_store())])
async def get_address_form(
    current_user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict:
    tenant = await db.get(Tenant, current_user.tenant_id)
    return _address_form_response(tenant.address_form)


@router.put("/me/address-form", dependencies=[Depends(require_role("ADMIN")), Depends(only_online_store())])
async def update_address_form(
    payload: AddressFormReq,
    current_user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict:
    """Concession : refusé (403) — elle vouvoie toujours ses clients."""
    from app.services.audit import log_audit_event

    tenant = await db.get(Tenant, current_user.tenant_id)
    previous = tenant.address_form
    tenant.address_form = payload.address_form
    await log_audit_event(db, actor=str(current_user.user_id), action="ADDRESS_FORM_UPDATED", tenant_id=tenant.id,
                          details={"from": previous, "to": payload.address_form})
    await db.commit()
    return _address_form_response(tenant.address_form)


# ---------------------------------------------------------------------------
# Lot 54 — courtier / agent d'assurance : qui parle au client (règlement CIMA 01-24)
# ---------------------------------------------------------------------------

class InsuranceProfileReq(BaseModel):
    insurance_structure: Literal["COURTIER", "AGENCE_GENERALE", "AGENT"]
    insurer_name: str | None = Field(default=None, max_length=150)
    insurance_license: str | None = Field(default=None, max_length=80)
    complaints_contact: str | None = Field(default=None, max_length=200)
    # Lot 58 (CIMA 01-24, art. 7, 11, 12) — absent de la requête : inchangé.
    insurer_legal_name: str | None = Field(default=None, max_length=150)
    insurer_address: str | None = Field(default=None, max_length=300)
    insurance_partners: list[dict] | None = Field(default=None, max_length=50)
    tariff_url: str | None = Field(default=None, max_length=400)
    privacy_policy_url: str | None = Field(default=None, max_length=400)


def _insurance_profile_response(tenant: Tenant) -> dict:
    from app.agents.prompts import insurance_identity
    from app.services.insurance import STRUCTURES

    return {
        "insurance_structure": tenant.insurance_structure,
        "insurer_name": tenant.insurer_name,
        "insurance_license": tenant.insurance_license,
        "complaints_contact": tenant.complaints_contact,
        "insurer_legal_name": tenant.insurer_legal_name,
        "insurer_address": tenant.insurer_address,
        "insurance_partners": tenant.insurance_partners or [],
        "tariff_url": tenant.tariff_url,
        "privacy_policy_url": tenant.privacy_policy_url,
        "options": [{"code": code, "label": label} for code, label in STRUCTURES.items()],
        # Ce que Bob dira de lui-même, pour que le cabinet le voie avant ses clients.
        "preview": f"Je suis Bob, l'assistant IA de {tenant.name}, {insurance_identity(tenant)}.",
    }


def _clean_text(value: str | None) -> str | None:
    if not isinstance(value, str):
        return None
    return " ".join(value.split()) or None


@router.get("/me/insurance-profile", dependencies=[Depends(only_insurance())])
async def get_insurance_profile(
    current_user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict:
    return _insurance_profile_response(await db.get(Tenant, current_user.tenant_id))


@router.put("/me/insurance-profile", dependencies=[Depends(require_role("ADMIN")), Depends(only_insurance())])
async def update_insurance_profile(
    payload: InsuranceProfileReq,
    current_user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict:
    """Statut, compagnie mandante, agrément et contact réclamations : Bob les donne au client qui les demande."""
    from app.services.audit import log_audit_event

    tenant = await db.get(Tenant, current_user.tenant_id)
    tenant.insurance_structure = payload.insurance_structure
    # Un cabinet de courtage travaille avec plusieurs compagnies : pas de « compagnie mandante ».
    tenant.insurer_name = None if payload.insurance_structure == "COURTIER" else _clean_text(payload.insurer_name)
    tenant.insurance_license = _clean_text(payload.insurance_license)
    tenant.complaints_contact = _clean_text(payload.complaints_contact)
    from app.services import insurance

    sent = payload.model_fields_set
    courtier = payload.insurance_structure == "COURTIER"
    try:
        if "tariff_url" in sent:
            tenant.tariff_url = insurance.clean_url(payload.tariff_url)
        if "privacy_policy_url" in sent:
            tenant.privacy_policy_url = insurance.clean_url(payload.privacy_policy_url)
        if "insurance_partners" in sent:
            tenant.insurance_partners = insurance.parse_partners(payload.insurance_partners) or None
    except ValueError as exc:
        await db.rollback()
        raise HTTPException(status_code=422, detail=str(exc)) from None
    if "insurer_legal_name" in sent:
        tenant.insurer_legal_name = _clean_text(payload.insurer_legal_name)
    if "insurer_address" in sent:
        tenant.insurer_address = _clean_text(payload.insurer_address)
    if courtier:  # une seule compagnie mandante : agent ou agence générale ; le courtier a ses partenaires
        tenant.insurer_legal_name = None
        tenant.insurer_address = None
    else:
        tenant.insurance_partners = None
    await log_audit_event(db, actor=str(current_user.user_id), action="INSURANCE_PROFILE_UPDATED", tenant_id=tenant.id,
                          details={"structure": tenant.insurance_structure})
    await db.commit()
    return _insurance_profile_response(tenant)


# ---------------------------------------------------------------------------
# Lot 79 — agence immobilière : statut, carte professionnelle, garantie, activités, barème des honoraires
# ---------------------------------------------------------------------------

class RealEstateProfileReq(BaseModel):
    status: str | None = Field(default=None, max_length=24)
    activities: list[str] | None = Field(default=None, max_length=3)
    card: str | None = Field(default=None, max_length=400)
    card_issuer: str | None = Field(default=None, max_length=400)
    guarantor: str | None = Field(default=None, max_length=400)
    address: str | None = Field(default=None, max_length=400)
    network: str | None = Field(default=None, max_length=400)
    rsac: str | None = Field(default=None, max_length=400)
    guarantee: str | None = Field(default=None, max_length=400)
    zones: str | None = Field(default=None, max_length=400)
    mediator: str | None = Field(default=None, max_length=400)
    fees_url: str | None = Field(default=None, max_length=400)
    privacy_policy_url: str | None = Field(default=None, max_length=400)


def _real_estate_profile_response(tenant: Tenant) -> dict:
    from app.agents.prompts import _agency_identity
    from app.services import real_estate

    return {
        **(tenant.real_estate_profile or {}),
        "activities": real_estate.activities_of(tenant),
        "privacy_policy_url": tenant.privacy_policy_url,
        "status_options": [{"code": c, "label": lab} for c, lab in real_estate.STATUSES.items()],
        "activity_options": [{"code": c, "label": lab} for c, lab in real_estate.ACTIVITIES.items()],
        "preview": f"Je suis Bob, l'assistant IA de {tenant.name}, {_agency_identity(tenant)}.",
    }


@router.get("/me/real-estate-profile", dependencies=[Depends(only_real_estate())])
async def get_real_estate_profile(
    current_user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict:
    return _real_estate_profile_response(await db.get(Tenant, current_user.tenant_id))


@router.put("/me/real-estate-profile", dependencies=[Depends(require_role("ADMIN")), Depends(only_real_estate())])
async def update_real_estate_profile(
    payload: RealEstateProfileReq,
    current_user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict:
    """Ce que Bob dit de l'agence quand on le lui demande ; il n'invente jamais une carte ou une garantie."""
    from app.services import insurance, real_estate
    from app.services.audit import log_audit_event

    tenant = await db.get(Tenant, current_user.tenant_id)
    try:
        profile = real_estate.clean_profile(payload.model_dump(exclude={"privacy_policy_url"}))
        if "privacy_policy_url" in payload.model_fields_set:
            tenant.privacy_policy_url = insurance.clean_url(payload.privacy_policy_url)
    except ValueError as exc:
        await db.rollback()
        raise HTTPException(status_code=422, detail=str(exc)) from None
    if profile.get("status") != "MANDATAIRE":
        profile.pop("rsac", None)  # l'immatriculation RSAC concerne le mandataire (agent commercial)
    tenant.real_estate_profile = profile or None
    await log_audit_event(db, actor=str(current_user.user_id), action="REAL_ESTATE_PROFILE_UPDATED", tenant_id=tenant.id,
                          details={"status": profile.get("status")})
    await db.commit()
    return _real_estate_profile_response(tenant)


# ---------------------------------------------------------------------------
# Lot 137 — éditeur de logiciel : lien d'essai, durée, tarifs, publics, plateformes, démo
# ---------------------------------------------------------------------------

class SoftwareProfileReq(BaseModel):
    trial_url: str | None = Field(default=None, max_length=400)
    trial_days: int | None = None
    pricing_url: str | None = Field(default=None, max_length=400)
    demo_mode: str | None = Field(default=None, max_length=12)
    audience: str | None = Field(default=None, max_length=400)
    platforms: str | None = Field(default=None, max_length=200)
    support: str | None = Field(default=None, max_length=300)
    privacy_policy_url: str | None = Field(default=None, max_length=400)


def _software_profile_response(tenant: Tenant) -> dict:
    from app.services import software

    return {**(tenant.software_profile or {}), "privacy_policy_url": tenant.privacy_policy_url,
            "demo_mode_options": [{"code": c, "label": lab} for c, lab in software.DEMO_MODES.items()],
            "preview": software.office_info(tenant)}


@router.get("/me/software-profile", dependencies=[Depends(require_business(SOFTWARE))])
async def get_software_profile(
    current_user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict:
    return _software_profile_response(await db.get(Tenant, current_user.tenant_id))


@router.put("/me/software-profile", dependencies=[Depends(require_role("ADMIN")), Depends(require_business(SOFTWARE))])
async def update_software_profile(
    payload: SoftwareProfileReq,
    current_user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict:
    """Ce que Bob dit de l'éditeur ; le lien d'essai n'est jamais donné tel quel (lien personnel suivi)."""
    from app.services import insurance, software
    from app.services.audit import log_audit_event

    tenant = await db.get(Tenant, current_user.tenant_id)
    try:
        profile = software.clean_profile(payload.model_dump(exclude={"privacy_policy_url"}))
        if "privacy_policy_url" in payload.model_fields_set:
            tenant.privacy_policy_url = insurance.clean_url(payload.privacy_policy_url)
    except ValueError as exc:
        await db.rollback()
        raise HTTPException(status_code=422, detail=str(exc)) from None
    tenant.software_profile = profile or None
    await log_audit_event(db, actor=str(current_user.user_id), action="SOFTWARE_PROFILE_UPDATED", tenant_id=tenant.id,
                          details={"trial": bool(profile.get("trial_url"))})
    await db.commit()
    return _software_profile_response(tenant)


# ---------------------------------------------------------------------------
# Lot 41 — « Premiers pas » : ce qu'il reste à faire pour que Bob travaille
# ---------------------------------------------------------------------------

class OnboardingReq(BaseModel):
    hidden: bool


async def _onboarding(db: AsyncSession, tenant: Tenant) -> dict:
    """Chaque étape est cochée d'après les vraies données (jamais une case à cocher à la main)."""
    from sqlalchemy import func

    from app.models.conversation import Conversation
    from app.models.customer import Customer
    from app.models.product import Product
    from app.models.whatsapp_account import WhatsAppAccount
    from app.services.business_type import is_appointment_sector, is_dealership, is_insurance, is_real_estate

    dealership = is_appointment_sector(tenant)  # lot 53 / 79 : concession, courtier et agence immobilière
    has_whatsapp = (await db.execute(select(func.count(WhatsAppAccount.id)).where(
        WhatsAppAccount.tenant_id == tenant.id))).scalar_one() > 0
    has_products = (await db.execute(select(func.count(Product.id)).where(
        Product.tenant_id == tenant.id, Product.active.is_(True)))).scalar_one() > 0
    has_conversation = (await db.execute(
        select(func.count(Conversation.id)).join(Customer, Customer.id == Conversation.customer_id)
        .where(Conversation.tenant_id == tenant.id, Customer.whatsapp_number != "demo-web-session")
    )).scalar_one() > 0
    if dealership:
        from app.services.booking import booking_enabled, load_settings

        fourth = {"key": "booking", "label": "Ouvrir vos créneaux de rendez-vous", "tab": "appointments",
                  "hint": "Vos horaires d'ouverture : Bob propose vos créneaux libres et confirme le rendez-vous.",
                  "done": booking_enabled(await load_settings(db, tenant.id))}
    else:
        fourth = {"key": "payment", "label": "Ajouter votre lien de paiement", "tab": "knowledge",
                  "hint": "Wave, Orange Money… Bob le donne au client au moment de payer.",
                  "done": bool(tenant.payment_link)}
    steps = [
        {"key": "whatsapp", "label": "Connecter votre WhatsApp", "tab": "integrations",
         "hint": "Bob répond aux messages reçus sur votre numéro WhatsApp Business.", "done": has_whatsapp},
        {"key": "products", "label": ("Ajouter vos véhicules" if is_dealership(tenant) else
                                      "Vérifier vos produits d'assurance" if is_insurance(tenant) else
                                      "Ajouter vos biens" if is_real_estate(tenant) else "Ajouter vos produits"),
         "tab": "products",
         "hint": "Import d'un fichier, catalogue Facebook ou ajout un par un : Bob ne propose que ce qui existe.",
         "done": has_products},
        {"key": "profile", "label": "Présenter votre entreprise", "tab": "knowledge",
         "hint": "Quelques lignes sur votre activité, vos horaires, la livraison… Bob s'en sert pour répondre.",
         "done": bool((tenant.company_profile or "").strip())},
        fourth,
        *([{"key": "structure", "label": "Indiquer votre statut et votre agrément", "tab": "bob",
            "hint": "Cabinet de courtage, agence générale ou agent : Bob se présente correctement et répond à la "
                    "question « êtes-vous agréés ? ».",
            "done": bool(tenant.insurance_structure)}] if is_insurance(tenant) else []),
        *([{"key": "agency", "label": "Présenter votre agence (carte, honoraires)", "tab": "bob",
            "hint": "Statut, carte professionnelle, garantie et barème des honoraires : Bob répond à « êtes-vous une "
                    "agence agréée ? » et « quels sont vos honoraires ? » sans rien inventer.",
            "done": bool((tenant.real_estate_profile or {}).get("status"))}] if is_real_estate(tenant) else []),
        {"key": "test", "label": "Tester Bob", "tab": "integrations",
         "hint": "Écrivez à votre numéro WhatsApp depuis un autre téléphone, comme un client.", "done": has_conversation},
    ]
    from app.services import channels

    if not channels.enabled(tenant, "WHATSAPP") and "WHATSAPP" not in channels.included(tenant) \
            and channels.enabled(tenant, "PHONE"):
        # Lot 171 — agence « téléphone seul » : pas d'étape WhatsApp, l'activation du téléphone à la place.
        from sqlalchemy import func as _f

        from app.models.phone_agent import PhoneAgent, PhoneCall

        agent = (await db.execute(select(PhoneAgent).where(PhoneAgent.tenant_id == tenant.id))).scalar_one_or_none()
        calls = (await db.execute(select(_f.count()).select_from(PhoneCall).where(PhoneCall.tenant_id == tenant.id))).scalar_one()
        steps[0] = {"key": "phone", "label": "Activer Bob au téléphone", "tab": "telephone",
                    "hint": "Vos horaires, puis le renvoi d'appel chez votre opérateur : Bob décroche quand vous ne pouvez pas.",
                    "done": bool(agent and agent.active)}
        steps[-1] = {"key": "test", "label": "Essayer Bob au téléphone", "tab": "telephone",
                     "hint": "Appelez votre numéro quand vous êtes occupé, ou essayez-le dans le navigateur.", "done": calls > 0}
    done = sum(1 for s in steps if s["done"])
    return {"steps": steps, "done": done, "total": len(steps), "hidden": tenant.onboarding_hidden_at is not None,
            "show": tenant.onboarding_hidden_at is None and done < len(steps)}


@router.get("/me/onboarding")
async def get_onboarding(current_user: CurrentUser = Depends(get_current_user), db: AsyncSession = Depends(get_db)) -> dict:
    tenant = await db.get(Tenant, current_user.tenant_id)
    if tenant is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Compte introuvable")
    return await _onboarding(db, tenant)


@router.put("/me/onboarding")
async def update_onboarding(payload: OnboardingReq, current_user: CurrentUser = Depends(get_current_user),
                            db: AsyncSession = Depends(get_db)) -> dict:
    """Masquer (ou réafficher) la carte « Premiers pas »."""
    from datetime import datetime, timezone

    tenant = await db.get(Tenant, current_user.tenant_id)
    tenant.onboarding_hidden_at = datetime.now(timezone.utc) if payload.hidden else None
    await db.commit()
    return await _onboarding(db, tenant)


# --- Lot 63 — relances des commandes non payées (boutique en ligne) ---------------------------------------

class OrderRemindersReq(BaseModel):
    enabled: bool


def _order_reminders_response(tenant: Tenant) -> dict:
    return {"enabled": tenant.order_reminders_enabled, "payment_link": bool(tenant.payment_link)}


@router.get("/me/order-reminders", dependencies=[Depends(only_sellers())])
async def get_order_reminders(current_user: CurrentUser = Depends(get_current_user),
                              db: AsyncSession = Depends(get_db)) -> dict:
    tenant = await db.get(Tenant, current_user.tenant_id)
    if tenant is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Compte introuvable")
    return _order_reminders_response(tenant)


class GuidedFlowReq(BaseModel):  # lot 94 : parcours à boutons
    enabled: bool


@router.get("/me/guided-flow", dependencies=[Depends(require_business(ONLINE_STORE, CAR_DEALERSHIP, REAL_ESTATE, INSURANCE_BROKER, RESTAURANT))])
async def get_guided_flow(current_user: CurrentUser = Depends(get_current_user), db: AsyncSession = Depends(get_db)) -> dict:
    tenant = await db.get(Tenant, current_user.tenant_id)
    if tenant is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Compte introuvable")
    return {"enabled": tenant.guided_flow_enabled}


@router.put("/me/guided-flow", dependencies=[Depends(require_business(ONLINE_STORE, CAR_DEALERSHIP, REAL_ESTATE, INSURANCE_BROKER, RESTAURANT)), Depends(require_role("ADMIN"))])
async def update_guided_flow(payload: GuidedFlowReq, current_user: CurrentUser = Depends(get_current_user),
                             db: AsyncSession = Depends(get_db)) -> dict:
    from app.services.audit import log_audit_event

    tenant = await db.get(Tenant, current_user.tenant_id)
    if tenant is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Compte introuvable")
    tenant.guided_flow_enabled = payload.enabled
    await log_audit_event(db, actor=str(current_user.user_id), action="GUIDED_FLOW_UPDATED",
                          tenant_id=tenant.id, details={"enabled": payload.enabled})
    await db.commit()
    return {"enabled": tenant.guided_flow_enabled}


class FulfillmentReq(BaseModel):
    delivery_enabled: bool
    delivery_fee: Decimal | None = Field(default=None, ge=0, le=100_000_000)
    delivery_zone: str | None = Field(default=None, max_length=200)
    delivery_min_order: Decimal | None = Field(default=None, ge=0, le=100_000_000)
    delivery_free_from: Decimal | None = Field(default=None, ge=0, le=100_000_000)
    pickup_enabled: bool
    pickup_address: str | None = Field(default=None, max_length=300)
    # Lot 106 — restaurant : sur place (depuis la table), frais par commune, horaires de la cuisine.
    dine_in_enabled: bool | None = None
    delivery_areas: list[dict] | None = Field(default=None, max_length=60)
    kitchen_hours: dict | None = None


def _fulfillment_response(tenant: Tenant) -> dict:
    def number(value):
        return float(value) if value is not None else None

    return {"delivery_enabled": tenant.delivery_enabled, "delivery_fee": number(tenant.delivery_fee),
            "delivery_zone": tenant.delivery_zone, "delivery_min_order": number(tenant.delivery_min_order),
            "delivery_free_from": number(tenant.delivery_free_from), "pickup_enabled": tenant.pickup_enabled,
            "pickup_address": tenant.pickup_address, "currency": tenant.currency or "XOF",
            "dine_in_enabled": bool(getattr(tenant, "dine_in_enabled", False)),  # lot 106 : restaurant
            "delivery_areas": getattr(tenant, "delivery_areas", None) or [],
            "kitchen_hours": getattr(tenant, "kitchen_hours", None) or {}}


@router.get("/me/fulfillment", dependencies=[Depends(only_sellers())])
async def get_fulfillment(current_user: CurrentUser = Depends(get_current_user), db: AsyncSession = Depends(get_db)) -> dict:
    """Lot 95 — livraison et retrait proposés au client à la fin du panier WhatsApp."""
    tenant = await db.get(Tenant, current_user.tenant_id)
    if tenant is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Compte introuvable")
    return _fulfillment_response(tenant)


@router.put("/me/fulfillment", dependencies=[Depends(only_sellers()), Depends(require_role("ADMIN"))])
async def update_fulfillment(payload: FulfillmentReq, current_user: CurrentUser = Depends(get_current_user),
                             db: AsyncSession = Depends(get_db)) -> dict:
    from app.services.audit import log_audit_event

    tenant = await db.get(Tenant, current_user.tenant_id)
    if tenant is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Compte introuvable")
    from app.services.business_type import is_restaurant

    restaurant = is_restaurant(tenant)
    if not payload.delivery_enabled and not payload.pickup_enabled and not (restaurant and payload.dine_in_enabled):
        raise HTTPException(status_code=422, detail="Choisissez au moins la livraison ou le retrait en boutique."
                            if not restaurant else "Choisissez au moins un mode : à emporter, livraison ou sur place.")
    if restaurant:  # lot 106
        from app.services import booking, restaurant as restaurant_service

        try:
            areas = restaurant_service.clean_delivery_areas(payload.delivery_areas)
            hours = booking.validate_opening_hours(payload.kitchen_hours or {})
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from None
        tenant.dine_in_enabled = bool(payload.dine_in_enabled)
        tenant.delivery_areas = areas or None
        tenant.kitchen_hours = hours or None
    address = " ".join((payload.pickup_address or "").split()) or None
    if payload.pickup_enabled and not address:
        raise HTTPException(status_code=422, detail="Indiquez l'adresse de la boutique pour le retrait."
                            if not restaurant else "Indiquez l'adresse du restaurant pour les commandes à emporter.")
    tenant.delivery_enabled = payload.delivery_enabled
    tenant.delivery_fee = payload.delivery_fee
    tenant.delivery_zone = " ".join((payload.delivery_zone or "").split()) or None
    tenant.delivery_min_order = payload.delivery_min_order or None
    tenant.delivery_free_from = payload.delivery_free_from or None
    tenant.pickup_enabled = payload.pickup_enabled
    tenant.pickup_address = address
    await log_audit_event(db, actor=str(current_user.user_id), action="FULFILLMENT_UPDATED", tenant_id=tenant.id,
                          details={"delivery": payload.delivery_enabled, "pickup": payload.pickup_enabled})
    await db.commit()
    return _fulfillment_response(tenant)


@router.put("/me/order-reminders", dependencies=[Depends(only_sellers()), Depends(require_role("ADMIN"))])
async def update_order_reminders(payload: OrderRemindersReq, current_user: CurrentUser = Depends(get_current_user),
                                 db: AsyncSession = Depends(get_db)) -> dict:
    from app.services.audit import log_audit_event

    tenant = await db.get(Tenant, current_user.tenant_id)
    if tenant is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Compte introuvable")
    tenant.order_reminders_enabled = payload.enabled
    await log_audit_event(db, actor=str(current_user.user_id), action="ORDER_REMINDERS_UPDATED",
                          tenant_id=tenant.id, details={"enabled": payload.enabled})
    await db.commit()
    return _order_reminders_response(tenant)


# --- Lot 129 b : fermer la cuisine pour aujourd'hui (page « Mes horaires » ouverte depuis WhatsApp) ---------------------

class KitchenClosedReq(BaseModel):
    closed: bool


def _kitchen_closed_response(tenant) -> dict:
    from app.services import restaurant

    when = restaurant.next_opening(tenant)
    return {"closed_today": restaurant.kitchen_closed_today(tenant), "open_now": restaurant.kitchen_open(tenant),
            "next_opening": restaurant.opening_text(when) if when else None}


@router.get("/me/kitchen-closed", dependencies=[Depends(require_business(RESTAURANT))])
async def get_kitchen_closed(current_user: CurrentUser = Depends(get_current_user), db: AsyncSession = Depends(get_db)) -> dict:
    return _kitchen_closed_response(await db.get(Tenant, current_user.tenant_id))


@router.put("/me/kitchen-closed", dependencies=[Depends(require_business(RESTAURANT)), Depends(require_role("MANAGER"))])
async def set_kitchen_closed(payload: KitchenClosedReq, current_user: CurrentUser = Depends(get_current_user),
                             db: AsyncSession = Depends(get_db)) -> dict:
    from app.services import restaurant
    from app.services.audit import log_audit_event

    tenant = await db.get(Tenant, current_user.tenant_id)
    restaurant.set_kitchen_closed(tenant, payload.closed)
    await log_audit_event(db, actor=str(current_user.user_id), action="KITCHEN_CLOSED" if payload.closed else "KITCHEN_REOPENED",
                          tenant_id=tenant.id)
    await db.commit()
    return _kitchen_closed_response(tenant)
