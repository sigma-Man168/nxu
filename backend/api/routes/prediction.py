from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session
from sqlalchemy import desc
from ..deps import DBSession
from ...database.models import FaultPrediction, Snapshot, Repository
from ...analyzers.fault_predictor import FaultPredictionEngine

router = APIRouter(prefix="/prediction", tags=["prediction"])


@router.get("/list")
def get_predictions(repo_id: int, snapshot_id: int = None, limit: int = 20, db: Session = DBSession):
    if not snapshot_id:
        snap = db.query(Snapshot).filter(
            Snapshot.repository_id == repo_id,
            Snapshot.status == "completed",
        ).order_by(desc(Snapshot.snapshot_time)).first()
        if snap:
            snapshot_id = snap.id

    if not snapshot_id:
        return {"predictions": []}

    preds = db.query(FaultPrediction).filter(
        FaultPrediction.snapshot_id == snapshot_id,
    ).order_by(desc(FaultPrediction.predicted_risk)).limit(limit).all()

    return {
        "predictions": [
            {
                "file_path": p.file_path,
                "predicted_risk": p.predicted_risk,
                "confidence": p.confidence,
                "explanation": p.explanation,
                "top_features": p.top_features,
            }
            for p in preds
        ]
    }


@router.get("/detail")
def get_prediction_detail(repo_id: int, file_path: str, db: Session = DBSession):
    snap = db.query(Snapshot).filter(
        Snapshot.repository_id == repo_id,
        Snapshot.status == "completed",
    ).order_by(desc(Snapshot.snapshot_time)).first()
    if not snap:
        raise HTTPException(status_code=404, detail="No snapshot found")

    pred = db.query(FaultPrediction).filter(
        FaultPrediction.snapshot_id == snap.id,
        FaultPrediction.file_path == file_path,
    ).first()
    if not pred:
        raise HTTPException(status_code=404, detail="No prediction found for this file")

    return {
        "file_path": pred.file_path,
        "predicted_risk": pred.predicted_risk,
        "confidence": pred.confidence,
        "explanation": pred.explanation,
        "top_features": pred.top_features,
        "feature_contributions": [],
        "similar_files": [],
    }


@router.get("/model-status")
def get_model_status(repo_id: int, db: Session = DBSession):
    engine = FaultPredictionEngine(db, repo_id)
    metrics = engine.get_model_metrics()
    if "error" in metrics or "status" in metrics:
        return {
            "model_version": None,
            "last_trained": None,
            "accuracy": 0, "precision": 0, "recall": 0, "f1": 0, "roc_auc": 0,
            "feature_importance": [],
        }
    return {
        "model_version": "v1.0.0",
        "last_trained": None,
        "accuracy": metrics.get("accuracy", 0),
        "precision": metrics.get("precision", 0),
        "recall": metrics.get("recall", 0),
        "f1": metrics.get("f1", 0),
        "roc_auc": metrics.get("roc_auc", 0),
        "feature_importance": metrics.get("feature_importance", []),
    }


@router.post("/retrain")
def retrain_model(repo_id: int, db: Session = DBSession):
    engine = FaultPredictionEngine(db, repo_id)
    result = engine._train()
    return result
