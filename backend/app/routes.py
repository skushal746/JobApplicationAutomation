from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy import delete, func, or_, select
from sqlalchemy.orm import Session

from .database import get_db
from .models import Application, GeneratedDocument
from .schemas import ApplicationCreate, ApplicationOut, ApplicationUpdate, Stats, Status

router = APIRouter(prefix="/api/applications", tags=["applications"])

NON_NULLABLE_ON_UPDATE = ("company", "role_title", "status")


def _apply(app: Application, data: dict) -> None:
    for key, value in data.items():
        setattr(app, key, value.value if isinstance(value, Status) else value)


def _get_or_404(db: Session, app_id: int) -> Application:
    app = db.get(Application, app_id)
    if app is None:
        raise HTTPException(status_code=404, detail="Application not found")
    return app


@router.get("", response_model=list[ApplicationOut])
def list_applications(
    status: Status | None = None,
    q: str | None = Query(default=None, max_length=200),
    db: Session = Depends(get_db),
):
    stmt = select(Application)
    if status is not None:
        stmt = stmt.where(Application.status == status.value)
    if q and q.strip():
        pattern = f"%{q.strip()}%"
        stmt = stmt.where(
            or_(Application.company.ilike(pattern), Application.role_title.ilike(pattern))
        )
    stmt = stmt.order_by(Application.applied_on.desc(), Application.id.desc())
    return db.scalars(stmt).all()


@router.get("/stats", response_model=Stats)
def application_stats(db: Session = Depends(get_db)):
    rows = db.execute(
        select(Application.status, func.count(Application.id)).group_by(Application.status)
    ).all()
    by_status = {s.value: 0 for s in Status}
    total = 0
    for status_value, count in rows:
        by_status[status_value] = count
        total += count
    return Stats(total=total, by_status=by_status)


@router.post("", response_model=ApplicationOut, status_code=201)
def create_application(payload: ApplicationCreate, db: Session = Depends(get_db)):
    data = payload.model_dump()
    data["status"] = payload.status.value
    app = Application(**data)
    db.add(app)
    db.commit()
    db.refresh(app)
    return app


@router.get("/{app_id}", response_model=ApplicationOut)
def get_application(app_id: int, db: Session = Depends(get_db)):
    return _get_or_404(db, app_id)


@router.put("/{app_id}", response_model=ApplicationOut)
def update_application(app_id: int, payload: ApplicationUpdate, db: Session = Depends(get_db)):
    app = _get_or_404(db, app_id)
    data = payload.model_dump(exclude_unset=True)
    # Once documents exist for an application, its details are fixed. Only the status can still change.
    details_changed = any(key != "status" for key in data)
    if details_changed and db.scalar(
        select(GeneratedDocument.id).where(GeneratedDocument.application_id == app_id).limit(1)
    ):
        raise HTTPException(
            status_code=409,
            detail="This application has generated documents, so its details are locked. Only the status can change.",
        )
    for key in NON_NULLABLE_ON_UPDATE:
        if key in data and data[key] is None:
            raise HTTPException(status_code=422, detail=f"{key} cannot be null")
    _apply(app, data)
    db.commit()
    db.refresh(app)
    return app


@router.delete("/{app_id}", status_code=204)
def delete_application(app_id: int, db: Session = Depends(get_db)):
    app = _get_or_404(db, app_id)
    # The document sets generated for this application are its files, so they go with it.
    db.execute(delete(GeneratedDocument).where(GeneratedDocument.application_id == app_id))
    db.delete(app)
    db.commit()
    return Response(status_code=204)
