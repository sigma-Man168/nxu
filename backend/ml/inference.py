"""Model inference — load model, produce predictions with explanations."""

import os
import joblib
import numpy as np
from datetime import datetime, timedelta
from sqlalchemy.orm import Session

from .feature_engineering import FEATURE_NAMES


class Predictor:
    def __init__(self, model_path: str = "model.joblib"):
        self.model_path = model_path
        self.artifact = None
        self._load()

    def _load(self):
        if os.path.exists(self.model_path):
            self.artifact = joblib.load(self.model_path)
            return True
        return False

    def is_loaded(self) -> bool:
        return self.artifact is not None

    def get_metrics(self) -> dict:
        if not self.artifact:
            return {"error": "No model loaded"}
        return self.artifact.get("metrics", {})

    def predict(self, X: np.ndarray, file_paths: list[str]) -> list[dict]:
        if not self.artifact or len(X) == 0:
            return []

        scaler = self.artifact["scaler"]
        model = self.artifact["model"]
        X_scaled = scaler.transform(X)
        probabilities = model.predict_proba(X_scaled)[:, 1]

        results = []
        for i, (fp, proba) in enumerate(zip(file_paths, probabilities)):
            explanation = self._explain(X[i], model)
            results.append({
                "file_path": fp,
                "predicted_risk": round(float(proba), 4),
                "confidence": round(float(max(proba, 1 - proba)), 4),
                "explanation": explanation["text"],
                "top_features": explanation["top_features"],
            })

        results.sort(key=lambda x: x["predicted_risk"], reverse=True)
        return results

    def _explain(self, feature_vector: np.ndarray, model) -> dict:
        importances = model.feature_importances_
        indices = np.argsort(importances)[::-1][:5]

        top_features = []
        for idx in indices:
            name = FEATURE_NAMES[idx] if idx < len(FEATURE_NAMES) else f"f{idx}"
            value = float(feature_vector[idx])
            imp = float(importances[idx])
            top_features.append({"feature": name, "value": value, "importance": imp})

        if top_features:
            reasons = []
            for tf in top_features[:3]:
                reasons.append(f"{tf['feature']}={tf['value']:.1f} (importance={tf['importance']:.3f})")
            text = f"High risk because: {'; '.join(reasons)}"
        else:
            text = "Insufficient data for explanation"

        return {"text": text, "top_features": top_features}


def should_retrain(model_path: str, days_threshold: int = 7) -> bool:
    if not os.path.exists(model_path):
        return True
    artifact = joblib.load(model_path)
    trained_at = datetime.fromisoformat(artifact.get("trained_at", "2000-01-01"))
    return datetime.utcnow() - trained_at > timedelta(days=days_threshold)
