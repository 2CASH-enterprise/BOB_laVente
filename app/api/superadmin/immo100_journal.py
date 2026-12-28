"""
Lot 142 — « Immo100 · Journal » dans le Super Admin : calendrier du mois, relecture (corriger, valider, demander une
nouvelle version avec une consigne, aperçu, retirer du site), images de partage. Voir : prospects.view ; agir :
prospects.edit. Rien n'est publié sans validation.
"""
from datetime import date
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import HTMLResponse, Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.security import CurrentSuperAdmin, need
from app.models.immo100 import JournalArticle
from app.models.superadmin_user import SuperAdminUser
from app.services import immo100, immo100_journal as journal
from app.services.audit import log_audit_event

router = APIRouter(prefix="/api/v1/superadmin/immo100/journal", tags=["superadmin"])
VIEW, EDIT = need("immo100.view"), need("immo100.journal")  # lot 164 : Marketing aussi


class ArticleIn(BaseModel):
    title: str = Field("", max_length=200)
    summary: str = Field("", max_length=600)
    body: str = Field("", max_length=14000)
    key_points: list[str] = Field(default_factory=list, max_length=5)
    social: list[str] = Field(default_factory=list, max_length=2)


class NewArticleIn(BaseModel):  # lot 147
    kind: str = Field(pattern=r"^(GUIDE|QUARTIER|AGENCES)$")
    topic: str = Field(min_length=1, max_length=60)
    publish_on: date


class RegenerateIn(BaseModel):
    instruction: str = Field("", max_length=500)


async def _name(db, admin: CurrentSuperAdmin) -> str:
    me = await db.get(SuperAdminUser, admin.superadmin_user_id)
    if me is None or not me.active:
        raise HTTPException(status_code=401, detail="Non authentifié")
    return me.full_name or me.email


async def _article(db, article_id: UUID) -> JournalArticle:
    article = await db.get(JournalArticle, article_id)
    if article is None:
        raise HTTPException(404, detail="Article introuvable")
    return article


async def _audit(db, admin: CurrentSuperAdmin, action: str, article: JournalArticle, details: dict | None = None) -> None:
    await log_audit_event(db, actor=f"superadmin:{admin.superadmin_user_id}", action=action,
                          details={"article": article.slug, **(details or {})})
    await db.commit()


def _row(a: JournalArticle) -> dict:
    return {"id": str(a.id), "slug": a.slug, "kind": a.kind, "kind_label": journal.KINDS[a.kind], "title": a.title,
            "publish_on": a.publish_on.isoformat(), "publish_label": journal.date_label(a.publish_on),
            "status": a.status, "status_label": journal.STATUSES[a.status], "draft_error": a.draft_error,
            "warnings": sum(1 for c in a.checks or [] if c["level"] == "warn"),
            "needs_list": a.kind == "AGENCES" and a.topic in journal.NEEDS_LIST,  # lot 160 : réformes
            "url": immo100.url(f"journal/{a.slug}/") if a.status == "PUBLISHED" else None}


def _full(a: JournalArticle) -> dict:
    return {**_row(a), "summary": a.summary or "", "body": a.body or "", "key_points": a.key_points or [],
            "social": a.social or [], "to_check": a.to_check or [], "checks": a.checks or [], "sources": a.sources or [],
            "facts_lines": journal.facts_lines(a.facts, a.zone) if a.facts else [], "version": a.version,
            "validated_by": a.validated_by, "post_times": [t.isoformat() for t in journal.post_times(a)],
            "ai_tokens": a.ai_tokens}


async def _first_month(db) -> date:
    """Premier mois à afficher : celui du calendrier (janvier 2027), ou plus tôt si un article y a été ajouté (lot 147)."""
    from sqlalchemy import func

    earliest = (await db.execute(select(func.min(JournalArticle.publish_on)))).scalar_one_or_none()
    return min(journal.START, date(earliest.year, earliest.month, 1)) if earliest else journal.START


@router.get("")
async def month(month: str = "", db: AsyncSession = Depends(get_db), _: CurrentSuperAdmin = Depends(VIEW)) -> dict:
    today = journal.today_paris()
    start = await _first_month(db)
    try:
        first = date.fromisoformat(f"{month}-01") if month else max(date(today.year, today.month, 1), start)
    except ValueError:
        raise HTTPException(422, detail="Mois invalide (AAAA-MM)") from None
    await journal.ensure_month(db, first)
    end = journal.next_month(first)
    rows = (await db.execute(select(JournalArticle).where(JournalArticle.publish_on >= first, JournalArticle.publish_on < end)
                             .order_by(JournalArticle.publish_on))).scalars().all()
    before = date(first.year - (first.month == 1), (first.month - 2) % 12 + 1, 1)
    return {"month": first.strftime("%Y-%m"), "label": journal.month_label(first).capitalize(),
            "prev": before.strftime("%Y-%m") if before >= start else None, "next": end.strftime("%Y-%m"),
            "rows": [_row(a) for a in rows]}


@router.get("/subjects")
async def subjects(db: AsyncSession = Depends(get_db), _: CurrentSuperAdmin = Depends(VIEW)) -> dict:
    """Lot 147 : sujets proposés pour un article ajouté (les moins traités d'abord) et dates possibles."""
    today = journal.today_paris()
    last = journal.next_month(journal.next_month(date(today.year, today.month, 1)))

    async def listing(kind):
        used = {t for (t,) in (await db.execute(select(JournalArticle.topic).where(JournalArticle.kind == kind))).all()}
        return [{"code": code, "label": journal.plan_for(kind, code)[3], "used": code in used}
                for code, _ in await journal.next_subjects(db, kind)]

    from datetime import timedelta

    return {"GUIDE": await listing("GUIDE"), "QUARTIER": await listing("QUARTIER"), "AGENCES": await listing("AGENCES"),
            "min": today.isoformat(),
            "max": (last - timedelta(days=1)).isoformat()}


@router.post("", status_code=201)
async def add(payload: NewArticleIn, db: AsyncSession = Depends(get_db), admin: CurrentSuperAdmin = Depends(EDIT)) -> dict:
    """Lot 147 — article hors calendrier, préparé tout de suite ; rien n'est publié sans validation."""
    try:
        article = await journal.add_article(db, payload.kind, payload.topic, payload.publish_on)
    except journal.JournalError as exc:
        raise HTTPException(422, detail=str(exc)) from None
    await _audit(db, admin, "IMMO100_ARTICLE_ADDED", article, {"publish_on": article.publish_on.isoformat()})
    try:
        from app.workers.immo100 import journal_draft_task

        journal_draft_task.delay(str(article.id))
    except Exception:  # noqa: BLE001 — la tâche horaire prendra le relais
        pass
    return _full(article)


@router.get("/{article_id}")
async def get_article(article_id: UUID, db: AsyncSession = Depends(get_db), _: CurrentSuperAdmin = Depends(VIEW)) -> dict:
    return _full(await _article(db, article_id))


@router.put("/{article_id}")
async def put_article(article_id: UUID, payload: ArticleIn, db: AsyncSession = Depends(get_db),
                      admin: CurrentSuperAdmin = Depends(EDIT)) -> dict:
    article = await _article(db, article_id)
    if article.status == "PLANNED":
        raise HTTPException(409, detail="Le brouillon n'est pas encore prêt.")
    title = journal._text(payload.title, 110)
    if not title:
        raise HTTPException(422, detail="Le titre est vide.")
    if len(journal._text(payload.body, 14000)) < 200:
        raise HTTPException(422, detail="Le texte de l'article est trop court.")
    article.title, article.summary = title, journal._text(payload.summary, 400) or None
    article.body = journal._text(payload.body, 14000)
    article.key_points = [journal._text(x, 140) for x in payload.key_points if x.strip()][:3]
    article.social = [journal._text(x, 700) for x in payload.social][:2]
    article.checks = journal.run_checks(article)
    await db.commit()
    await _audit(db, admin, "IMMO100_ARTICLE_EDITED", article)
    return _full(article)


@router.post("/{article_id}/validate")
async def validate(article_id: UUID, db: AsyncSession = Depends(get_db), admin: CurrentSuperAdmin = Depends(EDIT)) -> dict:
    article = await _article(db, article_id)
    if article.status != "DRAFT":
        raise HTTPException(409, detail="Seul un brouillon à relire peut être validé.")
    article.status, article.validated_by, article.validated_at = "VALIDATED", await _name(db, admin), journal.now_utc()
    await db.commit()
    await _audit(db, admin, "IMMO100_ARTICLE_VALIDATED", article)
    await journal.publish_due(db)  # date déjà passée : publié tout de suite
    await db.refresh(article)
    return _full(article)


@router.post("/{article_id}/regenerate")
async def regenerate(article_id: UUID, payload: RegenerateIn, db: AsyncSession = Depends(get_db),
                     admin: CurrentSuperAdmin = Depends(EDIT)) -> dict:
    article = await _article(db, article_id)
    if article.status == "PUBLISHED":
        raise HTTPException(409, detail="Retirez d'abord l'article du site.")
    article.status, article.instruction = "PLANNED", journal._text(payload.instruction, 500) or None
    article.draft_attempted_at, article.draft_error, article.validated_by, article.validated_at = None, None, None, None
    await db.commit()
    await _audit(db, admin, "IMMO100_ARTICLE_REGENERATE", article, {"instruction": bool(article.instruction)})
    try:
        from app.workers.immo100 import journal_draft_task

        journal_draft_task.delay(str(article.id))
    except Exception:  # noqa: BLE001 — la tâche horaire prendra le relais
        pass
    return _full(article)


@router.post("/{article_id}/unpublish")
async def unpublish(article_id: UUID, db: AsyncSession = Depends(get_db), admin: CurrentSuperAdmin = Depends(EDIT)) -> dict:
    article = await _article(db, article_id)
    if article.status not in ("PUBLISHED", "VALIDATED"):
        raise HTTPException(409, detail="Cet article n'est ni validé ni publié.")
    article.status, article.published_at = "DRAFT", None
    await db.commit()
    await _audit(db, admin, "IMMO100_ARTICLE_UNPUBLISHED", article)
    return _full(article)


@router.get("/{article_id}/preview", response_class=HTMLResponse)
async def preview(article_id: UUID, db: AsyncSession = Depends(get_db), _: CurrentSuperAdmin = Depends(VIEW)) -> HTMLResponse:
    from app.api.immo100 import render_article

    article = await _article(db, article_id)
    if article.status == "PLANNED":
        raise HTTPException(409, detail="Le brouillon n'est pas encore prêt.")
    return HTMLResponse(await render_article(db, article, preview=True), headers={"Cache-Control": "no-store"})


@router.get("/{article_id}/image/{n}")
async def image(article_id: UUID, n: int, db: AsyncSession = Depends(get_db), _: CurrentSuperAdmin = Depends(VIEW)) -> Response:
    from app.services import immo100_journal_images

    if n not in (1, 2):
        raise HTTPException(404)
    article = await _article(db, article_id)
    if article.status == "PLANNED":
        raise HTTPException(409, detail="Le brouillon n'est pas encore prêt.")
    return Response(immo100_journal_images.render(article, n, immo100.site_label(immo100.url())), media_type="image/png",
                    headers={"Cache-Control": "no-store"})
