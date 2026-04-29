from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session
from ..deps import DBSession
from ..schemas import AlertRuleCreate, AlertRuleOut, AlertOut
from ...database.models import DebtMetric, DebtEvent, AlertRule, Alert, Snapshot
from ...analyzers.debt_tracker import TechnicalDebtTracker

router = APIRouter(prefix="/debt", tags=["debt"])


@router.get("/timeline")
def get_debt_timeline(repo_id: int, module: str = None, days: int = 365, db: Session = DBSession):
    tracker = TechnicalDebtTracker(db, repo_id)
    trend = tracker.get_trend(days)
    events = tracker.detect_key_events(days)
    return {"points": trend, "events": events}


@router.get("/breakdown")
def get_debt_breakdown(repo_id: int, snapshot_id: int = None, db: Session = DBSession):
    if not snapshot_id:
        snap = db.query(Snapshot).filter(
            Snapshot.repository_id == repo_id,
            Snapshot.status == "completed",
        ).order_by(Snapshot.snapshot_time.desc()).first()
        if snap:
            snapshot_id = snap.id

    if not snapshot_id:
        return {"categories": []}

    metrics = db.query(DebtMetric).filter(DebtMetric.snapshot_id == snapshot_id).all()
    by_type = {}
    for m in metrics:
        if m.metric_type not in by_type:
            by_type[m.metric_type] = []
        by_type[m.metric_type].append(m.metric_value)

    categories = []
    for mtype, values in by_type.items():
        categories.append({
            "name": mtype,
            "value": round(sum(values) / len(values), 1),
            "trend": "stable",
        })
    return {"categories": categories}


@router.get("/alerts")
def get_alerts(repo_id: int, unread_only: bool = False, db: Session = DBSession):
    q = db.query(Alert).join(AlertRule).filter(AlertRule.repository_id == repo_id)
    if unread_only:
        q = q.filter(Alert.is_read == False)
    alerts = q.order_by(Alert.created_at.desc()).limit(50).all()
    return {"alerts": alerts}


@router.get("/rules", response_model=list[AlertRuleOut])
def get_rules(repo_id: int, db: Session = DBSession):
    return db.query(AlertRule).filter(AlertRule.repository_id == repo_id).all()


@router.post("/rules", response_model=AlertRuleOut, status_code=201)
def create_rule(data: AlertRuleCreate, repo_id: int, db: Session = DBSession):
    rule = AlertRule(repository_id=repo_id, **data.model_dump())
    db.add(rule)
    db.commit()
    db.refresh(rule)
    return rule


@router.put("/rules/{rule_id}", response_model=AlertRuleOut)
def update_rule(rule_id: int, data: AlertRuleCreate, db: Session = DBSession):
    rule = db.query(AlertRule).filter(AlertRule.id == rule_id).first()
    if not rule:
        from fastapi import HTTPException
        raise HTTPException(status_code=404, detail="Rule not found")
    for k, v in data.model_dump().items():
        setattr(rule, k, v)
    db.commit()
    db.refresh(rule)
    return rule


@router.delete("/rules/{rule_id}", status_code=204)
def delete_rule(rule_id: int, db: Session = DBSession):
    rule = db.query(AlertRule).filter(AlertRule.id == rule_id).first()
    if rule:
        db.delete(rule)
        db.commit()


@router.patch("/alerts/{alert_id}/read")
def mark_alert_read(alert_id: int, db: Session = DBSession):
    alert = db.query(Alert).filter(Alert.id == alert_id).first()
    if alert:
        alert.is_read = True
        db.commit()
    return {"ok": True}
