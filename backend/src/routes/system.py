from fastapi import APIRouter
from sqlalchemy import select, text

from src.controllers.dependencies import Admin, Db
from src.domain.project import SPEC
from src.models.audit import Audit
from src.models.quota import ShiftBudget
from src.models.run import Run
from src.services.queue import redis_client

router = APIRouter()


@router.get('/health')
def health(session: Db):
    session.execute(text('SELECT 1'))
    redis_client.ping()
    return {'status': 'ok'}


@router.get('/spec')
def project_spec():
    return SPEC


@router.get('/audit')
def events(session: Db, actor: Admin):
    fields = ('id', 'actor_id', 'action', 'object_id', 'created_at')
    return [{key: getattr(event, key) for key in fields} for event in session.scalars(
        select(Audit).order_by(Audit.id.desc()).limit(50))]


@router.get('/shifts')
def shifts(session: Db, actor: Admin):
    rows = session.scalars(select(ShiftBudget).order_by(ShiftBudget.shift))
    runs = {}
    for run in session.scalars(select(Run).order_by(Run.id)):
        runs.setdefault(run.shift, []).append(run.status)
    return [{'shift': row.shift, 'limit': row.limit, 'used': round(min(row.limit, row.used), 8),
             'remaining': round(max(0.0, row.limit - row.used), 8),
             'runs': len(runs.get(row.shift, []))} for row in rows]
