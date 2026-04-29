"""Pydantic request/response schemas."""

from datetime import datetime
from pydantic import BaseModel, Field
from typing import Optional


# --- Repository ---
class RepositoryCreate(BaseModel):
    name: str
    path: str
    default_branch: str = "main"

class RepositoryOut(BaseModel):
    id: int
    name: str
    path: str
    default_branch: str
    is_active: bool
    created_at: datetime
    updated_at: datetime
    model_config = {"from_attributes": True}

# --- Snapshot ---
class SnapshotOut(BaseModel):
    id: int
    repository_id: int
    commit_hash: str
    snapshot_time: datetime
    duration_ms: int
    status: str
    error_message: Optional[str] = None
    model_config = {"from_attributes": True}

# --- Health ---
class SubScores(BaseModel):
    debt: float
    risk: float
    predictive: float
    test: float
    stability: float

class HealthScoreOut(BaseModel):
    overall_score: float
    band: str
    sub_scores: SubScores

class TrendPoint(BaseModel):
    date: str
    value: float
    label: Optional[str] = None

class TrendDataset(BaseModel):
    labels: list[str]
    datasets: list[dict]

class HeatmapNode(BaseModel):
    name: str
    path: str
    score: float
    children: list["HeatmapNode"] = []

class TeamScore(BaseModel):
    name: str
    score: float
    debt: float
    risk: float
    modules: int
    trend: str

class DashboardOverview(BaseModel):
    overall_score: float
    band: str
    sub_scores: SubScores
    total_alerts: int
    top_risky_count: int

# --- Debt ---
class TimelinePoint(BaseModel):
    date: str
    score: float
    events: list[dict] = []

class DebtBreakdown(BaseModel):
    categories: list[dict]

class AlertRuleCreate(BaseModel):
    metric_type: str
    scope: str = "repository"
    scope_name: Optional[str] = None
    condition: str  # above / below
    threshold: float
    is_enabled: bool = True

class AlertRuleOut(BaseModel):
    id: int
    metric_type: str
    scope: str
    scope_name: Optional[str]
    condition: str
    threshold: float
    is_enabled: bool
    model_config = {"from_attributes": True}

class AlertOut(BaseModel):
    id: int
    rule_id: int
    snapshot_id: int
    triggered_value: float
    message: str
    is_read: bool
    created_at: datetime
    model_config = {"from_attributes": True}

# --- Risk ---
class RiskFileOut(BaseModel):
    file_path: str
    composite_score: float
    dimensions: dict
    risk_factors: list[str]

class DependencyNode(BaseModel):
    id: str
    label: str
    score: float
    is_core: bool = False

class DependencyEdge(BaseModel):
    source: str
    target: str
    weight: int = 1

class DependencyGraphOut(BaseModel):
    nodes: list[DependencyNode]
    edges: list[DependencyEdge]

# --- Prediction ---
class PredictionOut(BaseModel):
    file_path: str
    predicted_risk: float
    confidence: float
    explanation: str
    top_features: list[dict]

class PredictionDetail(PredictionOut):
    feature_contributions: list[dict] = []
    similar_files: list[str] = []

class ModelStatusOut(BaseModel):
    model_version: Optional[str]
    last_trained: Optional[str]
    accuracy: float
    precision: float
    recall: float
    f1: float
    roc_auc: float
    feature_importance: list[dict]
