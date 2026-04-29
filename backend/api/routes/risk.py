from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session
from sqlalchemy import desc
from ..deps import DBSession
from ..schemas import DependencyNode, DependencyEdge, DependencyGraphOut
from ...database.models import RiskScore, File, Snapshot, Dependency

router = APIRouter(prefix="/risk", tags=["risk"])


@router.get("/scores")
def get_risk_scores(
    repo_id: int,
    snapshot_id: int = None,
    limit: int = 20,
    sort: str = "composite",
    db: Session = DBSession,
):
    if not snapshot_id:
        snap = db.query(Snapshot).filter(
            Snapshot.repository_id == repo_id,
            Snapshot.status == "completed",
        ).order_by(desc(Snapshot.snapshot_time)).first()
        if snap:
            snapshot_id = snap.id

    if not snapshot_id:
        return {"files": []}

    q = db.query(RiskScore).filter(RiskScore.snapshot_id == snapshot_id)
    q = q.order_by(desc(RiskScore.composite_score)).limit(limit)
    scores = q.all()

    return {
        "files": [
            {
                "file_path": s.file_path,
                "composite_score": s.composite_score,
                "dimensions": {
                    "change_freq": s.change_freq_score,
                    "complexity": s.complexity_score,
                    "defect_history": s.defect_history_score,
                    "dependency": s.dependency_score,
                    "author_dispersion": s.author_dispersion_score,
                },
                "risk_factors": s.risk_factors or [],
            }
            for s in scores
        ]
    }


@router.get("/module/{module_name:path}")
def get_module_risk(module_name: str, repo_id: int, db: Session = DBSession):
    snap = db.query(Snapshot).filter(
        Snapshot.repository_id == repo_id,
        Snapshot.status == "completed",
    ).order_by(desc(Snapshot.snapshot_time)).first()
    if not snap:
        return {"module": module_name, "score": 0, "file_count": 0, "top_files": []}

    files = db.query(File).filter(
        File.snapshot_id == snap.id,
        File.module_name == module_name,
    ).all()

    scores = db.query(RiskScore).filter(
        RiskScore.snapshot_id == snap.id,
        RiskScore.file_path.in_([f.file_path for f in files]),
    ).order_by(desc(RiskScore.composite_score)).all()

    return {
        "module": module_name,
        "score": round(sum(s.composite_score for s in scores) / max(len(scores), 1), 1),
        "file_count": len(scores),
        "top_files": [{"path": s.file_path, "score": s.composite_score} for s in scores[:5]],
        "breakdown": {
            "change_freq": round(sum(s.change_freq_score for s in scores) / max(len(scores), 1), 1),
            "complexity": round(sum(s.complexity_score for s in scores) / max(len(scores), 1), 1),
            "defect_history": round(sum(s.defect_history_score for s in scores) / max(len(scores), 1), 1),
            "dependency": round(sum(s.dependency_score for s in scores) / max(len(scores), 1), 1),
            "author_dispersion": round(sum(s.author_dispersion_score for s in scores) / max(len(scores), 1), 1),
        },
    }


@router.get("/dependency-graph")
def get_dependency_graph(repo_id: int, snapshot_id: int = None, highlight: str = None, db: Session = DBSession):
    if not snapshot_id:
        snap = db.query(Snapshot).filter(
            Snapshot.repository_id == repo_id,
            Snapshot.status == "completed",
        ).order_by(desc(Snapshot.snapshot_time)).first()
        if snap:
            snapshot_id = snap.id

    if not snapshot_id:
        return {"nodes": [], "edges": []}

    deps = db.query(Dependency).filter(Dependency.snapshot_id == snapshot_id).all()
    nodes_map = {}
    edges = []
    for d in deps:
        for n in [d.source_file, d.target_file]:
            if n not in nodes_map:
                nodes_map[n] = DependencyNode(id=n, label=n, score=50, is_core=False)
        edges.append(DependencyEdge(source=d.source_file, target=d.target_file, weight=d.weight))

    scores = db.query(RiskScore).filter(RiskScore.snapshot_id == snapshot_id).all()
    for s in scores:
        if s.file_path in nodes_map:
            nodes_map[s.file_path].score = s.composite_score
            nodes_map[s.file_path].is_core = s.composite_score > 70

    return DependencyGraphOut(nodes=list(nodes_map.values()), edges=edges)


@router.get("/history")
def get_risk_history(repo_id: int, file_path: str, days: int = 180, db: Session = DBSession):
    from datetime import datetime, timedelta
    cutoff = datetime.utcnow() - timedelta(days=days)
    snapshots = db.query(Snapshot).filter(
        Snapshot.repository_id == repo_id,
        Snapshot.snapshot_time >= cutoff,
        Snapshot.status == "completed",
    ).order_by(Snapshot.snapshot_time.asc()).all()

    points = []
    for snap in snapshots:
        risk = db.query(RiskScore).filter(
            RiskScore.snapshot_id == snap.id,
            RiskScore.file_path == file_path,
        ).first()
        if risk:
            points.append({
                "date": snap.snapshot_time.isoformat(),
                "composite_score": risk.composite_score,
                "change_freq_score": risk.change_freq_score,
                "complexity_score": risk.complexity_score,
                "defect_history_score": risk.defect_history_score,
                "dependency_score": risk.dependency_score,
                "author_dispersion_score": risk.author_dispersion_score,
            })
    return {"points": points}
