"""Model training with GridSearchCV, SMOTE, and persistence."""

import os
from datetime import datetime
from sklearn.ensemble import RandomForestClassifier
from sklearn.model_selection import GridSearchCV, TimeSeriesSplit
from sklearn.preprocessing import StandardScaler
from sklearn.metrics import accuracy_score, precision_score, recall_score, f1_score, roc_auc_score
from sklearn.pipeline import Pipeline
import joblib
import numpy as np


def train_model(X: np.ndarray, y: np.ndarray, model_path: str = "model.joblib") -> dict:
    """Train a RandomForest with SMOTE for imbalanced defect data."""
    if len(X) < 50 or len(set(y)) < 2:
        return {"error": "Not enough samples or only one class present"}

    try:
        from imblearn.over_sampling import SMOTE
        from imblearn.pipeline import Pipeline as ImbPipeline
        use_smote = sum(y) / len(y) < 0.05
    except ImportError:
        use_smote = False

    # Time-based split
    split_idx = int(len(X) * 0.8)
    X_train, X_test = X[:split_idx], X[split_idx:]
    y_train, y_test = y[:split_idx], y[split_idx:]

    scaler = StandardScaler()
    X_train_scaled = scaler.fit_transform(X_train)
    X_test_scaled = scaler.transform(X_test)

    if use_smote:
        smote = SMOTE(random_state=42, k_neighbors=min(5, sum(y_train) - 1))
        X_train_scaled, y_train = smote.fit_resample(X_train_scaled, y_train)

    param_grid = {
        "n_estimators": [100, 200],
        "max_depth": [10, 20, None],
        "min_samples_split": [2, 5],
        "class_weight": ["balanced", "balanced_subsample"],
    }

    rf = RandomForestClassifier(random_state=42, n_jobs=-1)
    cv = TimeSeriesSplit(n_splits=3)
    grid = GridSearchCV(
        rf, param_grid, cv=cv, scoring="f1",
        n_jobs=-1, verbose=0,
    )
    grid.fit(X_train_scaled, y_train)

    best_model = grid.best_estimator_
    y_pred = best_model.predict(X_test_scaled)
    y_proba = best_model.predict_proba(X_test_scaled)[:, 1]

    metrics = {
        "accuracy": round(accuracy_score(y_test, y_pred), 4),
        "precision": round(precision_score(y_test, y_pred, zero_division=0), 4),
        "recall": round(recall_score(y_test, y_pred, zero_division=0), 4),
        "f1": round(f1_score(y_test, y_pred, zero_division=0), 4),
        "roc_auc": round(roc_auc_score(y_test, y_proba) if len(set(y_test)) > 1 else 0.5, 4),
        "best_params": str(grid.best_params_),
        "n_train": len(X_train_scaled),
        "n_test": len(X_test_scaled),
        "n_features": X.shape[1],
        "feature_importance": _get_feature_importance(best_model),
    }

    artifact = {
        "model": best_model,
        "scaler": scaler,
        "metrics": metrics,
        "trained_at": datetime.utcnow().isoformat(),
    }
    os.makedirs(os.path.dirname(model_path) if os.path.dirname(model_path) else ".", exist_ok=True)
    joblib.dump(artifact, model_path)

    return metrics


def _get_feature_importance(model) -> list[dict]:
    from ..ml.feature_engineering import FEATURE_NAMES
    importances = model.feature_importances_
    indices = np.argsort(importances)[::-1][:10]
    return [
        {"feature": FEATURE_NAMES[i] if i < len(FEATURE_NAMES) else f"f{i}", "importance": float(importances[i])}
        for i in indices
    ]
