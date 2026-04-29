from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from ..deps import DBSession
from ..schemas import RepositoryCreate, RepositoryOut
from ...database.models import Repository
from ...services.analysis_orchestrator import AnalysisOrchestrator

router = APIRouter(prefix="/repositories", tags=["repositories"])


@router.post("", response_model=RepositoryOut, status_code=201)
def create_repository(data: RepositoryCreate, db: Session = DBSession):
    existing = db.query(Repository).filter(Repository.path == data.path).first()
    if existing:
        raise HTTPException(status_code=409, detail="Repository path already registered")
    repo = Repository(**data.model_dump())
    db.add(repo)
    db.commit()
    db.refresh(repo)
    return repo


@router.get("", response_model=list[RepositoryOut])
def list_repositories(db: Session = DBSession):
    return db.query(Repository).all()


@router.get("/{repo_id}", response_model=RepositoryOut)
def get_repository(repo_id: int, db: Session = DBSession):
    repo = db.query(Repository).filter(Repository.id == repo_id).first()
    if not repo:
        raise HTTPException(status_code=404, detail="Repository not found")
    return repo


@router.delete("/{repo_id}", status_code=204)
def delete_repository(repo_id: int, db: Session = DBSession):
    repo = db.query(Repository).filter(Repository.id == repo_id).first()
    if not repo:
        raise HTTPException(status_code=404, detail="Repository not found")
    db.delete(repo)
    db.commit()


@router.post("/{repo_id}/analyze")
def trigger_analysis(repo_id: int, db: Session = DBSession):
    repo = db.query(Repository).filter(Repository.id == repo_id).first()
    if not repo:
        raise HTTPException(status_code=404, detail="Repository not found")
    orch = AnalysisOrchestrator(db, repo_id)
    result = orch.run_full_analysis()
    return result


@router.get("/{repo_id}/status")
def get_analysis_status(repo_id: int, db: Session = DBSession):
    from ...database.models import Snapshot
    last = db.query(Snapshot).filter(
        Snapshot.repository_id == repo_id,
    ).order_by(Snapshot.snapshot_time.desc()).first()
    if not last:
        return {"status": "never_analyzed"}
    return {"status": last.status, "last_snapshot_id": last.id, "last_time": last.snapshot_time.isoformat(), "duration_ms": last.duration_ms}
