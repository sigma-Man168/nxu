"""Fault Prediction Engine — ML-based bug probability for next 30 days."""

from datetime import datetime
from sqlalchemy.orm import Session

from .base import BaseAnalyzer
from ..ml.feature_engineering import FeatureEngineer
from ..ml.training import train_model
from ..ml.inference import Predictor, should_retrain
from ..database.models import FaultPrediction, Snapshot
from ..config import settings


class FaultPredictionEngine(BaseAnalyzer):
    def __init__(self, db: Session, repository_id: int, model_path: str = "model.joblib"):
        super().__init__(db, repository_id)
        self.model_path = model_path
        self.feature_engineer = FeatureEngineer(db, repository_id)

    def analyze(self, snapshot_id: int) -> dict:
        if self._should_fallback():
            return {"status": "fallback", "message": "Insufficient data for ML model, using heuristic scores"}

        if should_retrain(self.model_path, settings.ml_retrain_days):
            self._train()

        return self._predict(snapshot_id)

    def get_trend(self, window_days: int = 90) -> list[dict]:
        snapshots = self.db.query(Snapshot).filter(
            Snapshot.repository_id == self.repository_id,
            Snapshot.status == "completed",
        ).order_by(Snapshot.snapshot_time.asc()).all()

        trend = []
        for snap in snapshots:
            preds = self.db.query(FaultPrediction).filter(
                FaultPrediction.snapshot_id == snap.id
            ).all()
            if preds:
                avg_risk = sum(p.predicted_risk for p in preds) / len(preds)
                trend.append({
                    "snapshot_id": snap.id,
                    "date": snap.snapshot_time.isoformat(),
                    "avg_predicted_risk": round(avg_risk, 4),
                    "files_predicted": len(preds),
                })
        return trend

    def _train(self) -> dict:
        X, y = self.feature_engineer.build_training_matrix()
        if len(X) < settings.ml_min_samples_for_training or len(set(y)) < 2:
            return {"status": "insufficient_data"}
        return train_model(X, y, self.model_path)

    def _predict(self, snapshot_id: int) -> dict:
        X, file_paths = self.feature_engineer.build_prediction_matrix(snapshot_id)
        if len(X) == 0:
            return {"predictions": []}

        predictor = Predictor(self.model_path)
        if not predictor.is_loaded():
            return {"predictions": [], "error": "Model not available"}

        results = predictor.predict(X, file_paths)

        for r in results:
            fp = FaultPrediction(
                snapshot_id=snapshot_id,
                file_path=r["file_path"],
                predicted_risk=r["predicted_risk"],
                confidence=r["confidence"],
                top_features=r["top_features"],
                explanation=r["explanation"],
                model_version="v1.0.0",
            )
            self.db.add(fp)
        self.db.commit()

        return {
            "predictions": results,
            "model_metrics": predictor.get_metrics(),
            "total_files": len(results),
        }

    def _should_fallback(self) -> bool:
        snapshots = self.db.query(Snapshot).filter(
            Snapshot.repository_id == self.repository_id,
            Snapshot.status == "completed",
        ).count()
        return snapshots < 3

    def get_model_metrics(self) -> dict:
        if not self._should_fallback():
            predictor = Predictor(self.model_path)
            return predictor.get_metrics()
        return {"status": "fallback", "message": "Not enough data for ML model"}

    def explain_prediction(self, file_path: str, snapshot_id: int) -> dict:
        pred = self.db.query(FaultPrediction).filter(
            FaultPrediction.snapshot_id == snapshot_id,
            FaultPrediction.file_path == file_path,
        ).first()
        if not pred:
            return {"error": "No prediction found for this file"}
        return {
            "file_path": pred.file_path,
            "probability": pred.predicted_risk,
            "confidence": pred.confidence,
            "explanation": pred.explanation,
            "top_features": pred.top_features,
        }
