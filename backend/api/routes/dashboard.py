from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session
from sqlalchemy import desc
from ..deps import DBSession
from ..schemas import DashboardOverview, SubScores, TrendPoint, HeatmapNode, TeamScore
from ...database.models import (
    HealthScore, Alert, RiskScore, File, Snapshot, DebtMetric, Author, Repository
)

router = APIRouter(prefix="/dashboard", tags=["dashboard"])


@router.get("/overview")
def get_overview(repo_id: int, db: Session = DBSession):
    hs = db.query(HealthScore).filter(
        HealthScore.repository_id == repo_id,
        HealthScore.scope == "repository",
    ).order_by(desc(HealthScore.score_date)).first()

    alerts = db.query(Alert).filter(Alert.is_read == False).count()
    latest_snap = db.query(Snapshot).filter(
        Snapshot.repository_id == repo_id,
        Snapshot.status == "completed",
    ).order_by(desc(Snapshot.snapshot_time)).first()

    top_risky = 0
    if latest_snap:
        top_risky = db.query(RiskScore).filter(
            RiskScore.snapshot_id == latest_snap.id,
            RiskScore.composite_score > 70,
        ).count()

    if hs:
        return DashboardOverview(
            overall_score=hs.overall_score,
            band=_score_band(hs.overall_score),
            sub_scores=SubScores(
                debt=hs.debt_score, risk=hs.risk_score,
                predictive=hs.predictive_score, test=hs.test_score,
                stability=hs.stability_score,
            ),
            total_alerts=alerts,
            top_risky_count=top_risky,
        )
    return DashboardOverview(
        overall_score=0, band="Unknown",
        sub_scores=SubScores(debt=0, risk=0, predictive=0, test=0, stability=0),
        total_alerts=alerts, top_risky_count=0,
    )


@router.get("/trends")
def get_trends(repo_id: int, period: str = "monthly", months: int = 6, db: Session = DBSession):
    scores = db.query(HealthScore).filter(
        HealthScore.repository_id == repo_id,
        HealthScore.scope == "repository",
    ).order_by(HealthScore.score_date.asc()).limit(months * 4).all()

    return {
        "labels": [s.score_date.isoformat() for s in scores],
        "datasets": [
            {"label": "Overall Health", "data": [s.overall_score for s in scores]},
            {"label": "Debt Score", "data": [s.debt_score for s in scores]},
            {"label": "Risk Score", "data": [s.risk_score for s in scores]},
            {"label": "Predictive Score", "data": [s.predictive_score for s in scores]},
        ],
    }


@router.get("/heatmap")
def get_heatmap(repo_id: int, snapshot_id: int = None, db: Session = DBSession):
    if not snapshot_id:
        snap = db.query(Snapshot).filter(
            Snapshot.repository_id == repo_id,
            Snapshot.status == "completed",
        ).order_by(desc(Snapshot.snapshot_time)).first()
        if snap:
            snapshot_id = snap.id

    if not snapshot_id:
        return {"tree": []}

    files = db.query(File).filter(File.snapshot_id == snapshot_id).all()
    risk_scores = db.query(RiskScore).filter(RiskScore.snapshot_id == snapshot_id).all()
    risk_map = {r.file_path: r.composite_score for r in risk_scores}

    # Build directory tree
    tree = {}
    for f in files:
        parts = f.module_name.replace("\\", "/").split("/")
        node = tree
        for part in parts:
            if part not in node:
                node[part] = {}
            node = node[part]

    def build_node(name: str, children_dict: dict, path: str = "") -> dict:
        full_path = f"{path}/{name}" if path else name
        child_nodes = [build_node(k, v, full_path) for k, v in children_dict.items()]
        scores_in_subtree = []
        for f in files:
            if f.module_name.startswith(full_path):
                scores_in_subtree.append(100 - risk_map.get(f.file_path, 50))
        avg = sum(scores_in_subtree) / max(len(scores_in_subtree), 1)
        return {
            "name": name,
            "path": full_path,
            "score": round(avg, 1),
            "children": child_nodes,
        }

    result = [build_node(k, v) for k, v in tree.items()]
    return {"tree": result}


@router.get("/teams")
def get_teams(repo_id: int, db: Session = DBSession):
    authors = db.query(Author).filter(Author.repository_id == repo_id).all()
    teams = {}
    for a in authors:
        team = a.team or "unassigned"
        if team not in teams:
            teams[team] = {"commits": 0, "modules": set(), "authors": 0}
        teams[team]["commits"] += a.commit_count
        if a.primary_modules:
            teams[team]["modules"].update(a.primary_modules)
        teams[team]["authors"] += 1

    latest_hs = db.query(HealthScore).filter(
        HealthScore.repository_id == repo_id,
    ).order_by(desc(HealthScore.score_date)).first()

    result = []
    for team, data in teams.items():
        result.append(TeamScore(
            name=team,
            score=latest_hs.overall_score if latest_hs else 50,
            debt=latest_hs.debt_score if latest_hs else 50,
            risk=latest_hs.risk_score if latest_hs else 50,
            modules=len(data["modules"]),
            trend="stable",
        ))
    return {"teams": result}


def _score_band(score: float) -> str:
    if score >= 80: return "Excellent"
    if score >= 60: return "Good"
    if score >= 40: return "Fair"
    if score >= 20: return "Poor"
    return "Critical"
