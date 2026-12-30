"""Lot 179 — Super Admin, « Immo100 · Tests » : les 5 agences de test et la liste de contrôle (Propriétaire seulement)."""
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.security import CurrentSuperAdmin, need
from app.models.immo100 import DirectoryAgency
from app.models.superadmin_user import SuperAdminUser
from app.services import immo100_tests as tests

router = APIRouter(prefix="/api/v1/superadmin/immo100/tests", tags=["superadmin"])
OWNER = need("immo100.tests")


async def _who(db, admin: CurrentSuperAdmin) -> str:
    me = await db.get(SuperAdminUser, admin.superadmin_user_id)
    return (me.full_name or me.email) if me else "superadmin"


def _fail(exc: tests.TestError):
    raise HTTPException(exc.status, detail=exc.message)


async def _agency(db, agency_id: UUID) -> DirectoryAgency:
    try:
        return tests._test_only(await db.get(DirectoryAgency, agency_id))
    except tests.TestError as exc:
        _fail(exc)


class CreateIn(BaseModel):
    email: str = Field(..., max_length=255)
    phone: str = Field(..., max_length=30)


class StepIn(BaseModel):
    done: bool = True


class NoteIn(BaseModel):
    step: str = Field(..., max_length=20)
    note: str = Field(..., max_length=tests.MAX_NOTE)


@router.get("")
async def overview(db: AsyncSession = Depends(get_db), admin: CurrentSuperAdmin = Depends(OWNER)) -> dict:
    return await tests.view(db)


@router.post("")
async def create(payload: CreateIn, db: AsyncSession = Depends(get_db), admin: CurrentSuperAdmin = Depends(OWNER)) -> dict:
    try:
        await tests.create(db, payload.email, payload.phone, await _who(db, admin))
    except tests.TestError as exc:
        _fail(exc)
    return await tests.view(db)


@router.delete("")
async def delete_all(db: AsyncSession = Depends(get_db), admin: CurrentSuperAdmin = Depends(OWNER)) -> dict:
    count = await tests.delete_all(db, await _who(db, admin))
    return {**await tests.view(db), "message": f"{count} agence{'s' if count > 1 else ''} de test supprimée{'s' if count > 1 else ''}."}


@router.post("/checklist/series")
async def new_series(db: AsyncSession = Depends(get_db), admin: CurrentSuperAdmin = Depends(OWNER)) -> dict:
    return await tests.new_series(db, await _who(db, admin))


@router.post("/checklist/notes")
async def add_note(payload: NoteIn, db: AsyncSession = Depends(get_db), admin: CurrentSuperAdmin = Depends(OWNER)) -> dict:
    try:
        return await tests.note(db, payload.step, payload.note, await _who(db, admin))
    except tests.TestError as exc:
        _fail(exc)


@router.post("/checklist/{step}")
async def mark_step(step: str, payload: StepIn, db: AsyncSession = Depends(get_db),
                    admin: CurrentSuperAdmin = Depends(OWNER)) -> dict:
    try:
        return await tests.mark(db, step, payload.done, await _who(db, admin))
    except tests.TestError as exc:
        _fail(exc)


@router.post("/{agency_id}/reset")
async def reset(agency_id: UUID, db: AsyncSession = Depends(get_db), admin: CurrentSuperAdmin = Depends(OWNER)) -> dict:
    agency = await _agency(db, agency_id)
    await tests.reset(db, agency, await _who(db, admin))
    return {**await tests.view(db), "message": f"{agency.name} remise à zéro : la fiche n'est plus revendiquée."}


@router.post("/{agency_id}/prospect")
async def prospect(agency_id: UUID, db: AsyncSession = Depends(get_db), admin: CurrentSuperAdmin = Depends(OWNER)) -> dict:
    agency = await _agency(db, agency_id)
    try:
        to = await tests.send_prospect_email(db, agency)
    except tests.TestError as exc:
        _fail(exc)
    return {"message": f"E-mail 1 envoyé à {to}."}
