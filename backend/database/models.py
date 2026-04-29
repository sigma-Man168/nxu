"""All 16 SQLAlchemy ORM models for the health monitoring system."""

from datetime import datetime
from sqlalchemy import (
    Column, Integer, String, Float, Boolean, DateTime, Text, ForeignKey, JSON, UniqueConstraint
)
from sqlalchemy.orm import relationship
from .engine import Base


class Repository(Base):
    __tablename__ = "repositories"

    id = Column(Integer, primary_key=True, autoincrement=True)
    name = Column(String(255), nullable=False)
    path = Column(String(1024), nullable=False, unique=True)
    default_branch = Column(String(255), default="main")
    is_active = Column(Boolean, default=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    snapshots = relationship("Snapshot", back_populates="repository", cascade="all, delete-orphan")
    commits = relationship("GitCommit", back_populates="repository", cascade="all, delete-orphan")
    defects = relationship("Defect", back_populates="repository", cascade="all, delete-orphan")
    debt_events = relationship("DebtEvent", back_populates="repository", cascade="all, delete-orphan")
    health_scores = relationship("HealthScore", back_populates="repository", cascade="all, delete-orphan")
    alert_rules = relationship("AlertRule", back_populates="repository", cascade="all, delete-orphan")
    authors = relationship("Author", back_populates="repository", cascade="all, delete-orphan")


class Snapshot(Base):
    __tablename__ = "snapshots"
    __table_args__ = (UniqueConstraint("repository_id", "commit_hash"),)

    id = Column(Integer, primary_key=True, autoincrement=True)
    repository_id = Column(Integer, ForeignKey("repositories.id"), nullable=False)
    commit_hash = Column(String(40), nullable=False)
    snapshot_time = Column(DateTime, default=datetime.utcnow)
    duration_ms = Column(Integer, default=0)
    status = Column(String(20), default="running")  # running/completed/failed
    error_message = Column(Text, nullable=True)

    repository = relationship("Repository", back_populates="snapshots")
    files = relationship("File", back_populates="snapshot", cascade="all, delete-orphan")
    dependencies = relationship("Dependency", back_populates="snapshot", cascade="all, delete-orphan")
    debt_metrics = relationship("DebtMetric", back_populates="snapshot", cascade="all, delete-orphan")
    risk_scores = relationship("RiskScore", back_populates="snapshot", cascade="all, delete-orphan")
    fault_predictions = relationship("FaultPrediction", back_populates="snapshot", cascade="all, delete-orphan")
    alerts = relationship("Alert", back_populates="snapshot", cascade="all, delete-orphan")


class File(Base):
    __tablename__ = "files"

    id = Column(Integer, primary_key=True, autoincrement=True)
    snapshot_id = Column(Integer, ForeignKey("snapshots.id"), nullable=False)
    file_path = Column(String(1024), nullable=False)
    file_type = Column(String(20), nullable=False)
    module_name = Column(String(512), nullable=False)
    nloc = Column(Integer, default=0)
    total_lines = Column(Integer, default=0)
    is_test_file = Column(Boolean, default=False)
    created_at = Column(DateTime, default=datetime.utcnow)

    snapshot = relationship("Snapshot", back_populates="files")
    complexity_entries = relationship("FileComplexity", back_populates="file", cascade="all, delete-orphan")


class FileComplexity(Base):
    __tablename__ = "file_complexity"

    id = Column(Integer, primary_key=True, autoincrement=True)
    file_id = Column(Integer, ForeignKey("files.id"), nullable=False)
    function_name = Column(String(512), nullable=True)
    cyclomatic = Column(Float, default=0.0)
    nesting_depth = Column(Integer, default=0)
    token_count = Column(Integer, default=0)
    param_count = Column(Integer, default=0)
    length_lines = Column(Integer, default=0)
    cognitive = Column(Float, default=0.0)

    file = relationship("File", back_populates="complexity_entries")


class GitCommit(Base):
    __tablename__ = "git_commits"
    __table_args__ = (UniqueConstraint("repository_id", "commit_hash"),)

    id = Column(Integer, primary_key=True, autoincrement=True)
    repository_id = Column(Integer, ForeignKey("repositories.id"), nullable=False)
    commit_hash = Column(String(40), nullable=False)
    author_name = Column(String(255), nullable=False)
    author_email = Column(String(255), nullable=False)
    commit_date = Column(DateTime, nullable=False)
    message = Column(Text, nullable=False)
    insertions = Column(Integer, default=0)
    deletions = Column(Integer, default=0)
    files_changed = Column(Integer, default=0)
    is_bug_fix = Column(Boolean, default=False)

    repository = relationship("Repository", back_populates="commits")
    file_changes = relationship("FileChange", back_populates="commit", cascade="all, delete-orphan")


class FileChange(Base):
    __tablename__ = "file_changes"

    id = Column(Integer, primary_key=True, autoincrement=True)
    commit_id = Column(Integer, ForeignKey("git_commits.id"), nullable=False)
    file_id = Column(Integer, ForeignKey("files.id"), nullable=True)
    file_path = Column(String(1024), nullable=False)
    change_type = Column(String(20), nullable=False)  # added/modified/deleted/renamed
    insertions = Column(Integer, default=0)
    deletions = Column(Integer, default=0)

    commit = relationship("GitCommit", back_populates="file_changes")


class Defect(Base):
    __tablename__ = "defects"

    id = Column(Integer, primary_key=True, autoincrement=True)
    repository_id = Column(Integer, ForeignKey("repositories.id"), nullable=False)
    commit_id = Column(Integer, ForeignKey("git_commits.id"), nullable=False)
    file_path = Column(String(1024), nullable=False)
    severity = Column(String(20), default="unknown")
    fix_date = Column(DateTime, nullable=False)
    introduced_date = Column(DateTime, nullable=True)

    repository = relationship("Repository", back_populates="defects")
    commit = relationship("GitCommit")


class Dependency(Base):
    __tablename__ = "dependencies"

    id = Column(Integer, primary_key=True, autoincrement=True)
    snapshot_id = Column(Integer, ForeignKey("snapshots.id"), nullable=False)
    source_file = Column(String(1024), nullable=False)
    target_file = Column(String(1024), nullable=False)
    dep_type = Column(String(20), default="import")
    weight = Column(Integer, default=1)

    snapshot = relationship("Snapshot", back_populates="dependencies")


class DebtMetric(Base):
    __tablename__ = "debt_metrics"

    id = Column(Integer, primary_key=True, autoincrement=True)
    snapshot_id = Column(Integer, ForeignKey("snapshots.id"), nullable=False)
    module_name = Column(String(512), nullable=True)
    metric_type = Column(String(50), nullable=False)
    # complexity_growth / todo_count / fixme_count / duplication_pct / test_coverage_pct / bug_density
    metric_value = Column(Float, nullable=False)
    previous_value = Column(Float, nullable=True)
    trend = Column(String(20), nullable=True)  # improving / stable / degrading
    threshold_breach = Column(Boolean, default=False)

    snapshot = relationship("Snapshot", back_populates="debt_metrics")


class DebtEvent(Base):
    __tablename__ = "debt_events"

    id = Column(Integer, primary_key=True, autoincrement=True)
    repository_id = Column(Integer, ForeignKey("repositories.id"), nullable=False)
    event_date = Column(DateTime, nullable=False)
    event_type = Column(String(30), nullable=False)
    # refactor / new_feature / major_bug / release / debt_milestone
    description = Column(Text, nullable=False)
    commit_hash = Column(String(40), nullable=True)
    module_name = Column(String(512), nullable=True)

    repository = relationship("Repository", back_populates="debt_events")


class RiskScore(Base):
    __tablename__ = "risk_scores"

    id = Column(Integer, primary_key=True, autoincrement=True)
    snapshot_id = Column(Integer, ForeignKey("snapshots.id"), nullable=False)
    file_path = Column(String(1024), nullable=False)
    composite_score = Column(Float, nullable=False)
    change_freq_score = Column(Float, default=0.0)
    complexity_score = Column(Float, default=0.0)
    defect_history_score = Column(Float, default=0.0)
    dependency_score = Column(Float, default=0.0)
    author_dispersion_score = Column(Float, default=0.0)
    risk_factors = Column(JSON, nullable=True)

    snapshot = relationship("Snapshot", back_populates="risk_scores")


class FaultPrediction(Base):
    __tablename__ = "fault_predictions"

    id = Column(Integer, primary_key=True, autoincrement=True)
    snapshot_id = Column(Integer, ForeignKey("snapshots.id"), nullable=False)
    file_path = Column(String(1024), nullable=False)
    predicted_risk = Column(Float, nullable=False)  # 0.0 to 1.0
    confidence = Column(Float, default=0.0)
    top_features = Column(JSON, nullable=True)
    explanation = Column(Text, nullable=True)
    model_version = Column(String(50), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)

    snapshot = relationship("Snapshot", back_populates="fault_predictions")


class HealthScore(Base):
    __tablename__ = "health_scores"

    id = Column(Integer, primary_key=True, autoincrement=True)
    snapshot_id = Column(Integer, ForeignKey("snapshots.id"), nullable=True)
    repository_id = Column(Integer, ForeignKey("repositories.id"), nullable=False)
    scope = Column(String(20), nullable=False)  # repository / module / team
    scope_name = Column(String(512), nullable=True)
    score_date = Column(DateTime, nullable=False, default=datetime.utcnow)
    overall_score = Column(Float, nullable=False)
    debt_score = Column(Float, default=0.0)
    risk_score = Column(Float, default=0.0)
    predictive_score = Column(Float, default=0.0)
    stability_score = Column(Float, default=0.0)
    test_score = Column(Float, default=0.0)
    weight_config = Column(JSON, nullable=True)

    repository = relationship("Repository", back_populates="health_scores")


class AlertRule(Base):
    __tablename__ = "alert_rules"

    id = Column(Integer, primary_key=True, autoincrement=True)
    repository_id = Column(Integer, ForeignKey("repositories.id"), nullable=False)
    metric_type = Column(String(50), nullable=False)
    scope = Column(String(20), nullable=False)
    scope_name = Column(String(512), nullable=True)
    condition = Column(String(10), nullable=False)  # above / below
    threshold = Column(Float, nullable=False)
    is_enabled = Column(Boolean, default=True)

    repository = relationship("Repository", back_populates="alert_rules")
    alerts = relationship("Alert", back_populates="rule", cascade="all, delete-orphan")


class Alert(Base):
    __tablename__ = "alerts"

    id = Column(Integer, primary_key=True, autoincrement=True)
    rule_id = Column(Integer, ForeignKey("alert_rules.id"), nullable=False)
    snapshot_id = Column(Integer, ForeignKey("snapshots.id"), nullable=False)
    triggered_value = Column(Float, nullable=False)
    message = Column(Text, nullable=False)
    is_read = Column(Boolean, default=False)
    created_at = Column(DateTime, default=datetime.utcnow)

    rule = relationship("AlertRule", back_populates="alerts")
    snapshot = relationship("Snapshot", back_populates="alerts")


class Author(Base):
    __tablename__ = "authors"
    __table_args__ = (UniqueConstraint("repository_id", "author_email"),)

    id = Column(Integer, primary_key=True, autoincrement=True)
    repository_id = Column(Integer, ForeignKey("repositories.id"), nullable=False)
    author_name = Column(String(255), nullable=False)
    author_email = Column(String(255), nullable=False)
    team = Column(String(255), nullable=True)
    commit_count = Column(Integer, default=0)
    first_commit = Column(DateTime, nullable=True)
    last_commit = Column(DateTime, nullable=True)
    primary_modules = Column(JSON, nullable=True)

    repository = relationship("Repository", back_populates="authors")
