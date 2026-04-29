"""Feature engineering — extract 24-feature vectors from database for ML training/inference."""

from datetime import datetime, timedelta
from collections import defaultdict
import numpy as np
from sqlalchemy.orm import Session
from sqlalchemy import func

from ..database.models import (
    File, FileComplexity, GitCommit, FileChange, Defect, Dependency, Author, Snapshot
)

FEATURE_NAMES = [
    "commit_count_30d", "commit_count_90d",
    "churn_30d", "churn_90d",
    "max_cyclo", "avg_cyclo",
    "max_nesting", "nloc",
    "defect_count_180d", "defect_count_90d", "defect_recency",
    "fan_in", "fan_out", "pagerank",
    "distinct_authors_90d", "has_primary_maintainer",
    "test_coverage_est", "todo_count", "fixme_count",
    "days_since_last_change", "file_age_days",
    "avg_commit_interval",
    "is_test_file", "duplication_pct",
]


class FeatureEngineer:
    def __init__(self, db: Session, repository_id: int):
        self.db = db
        self.repository_id = repository_id

    def build_training_matrix(self) -> tuple:
        """Build training matrix from historical snapshots (exclude latest)."""
        snapshots = self.db.query(Snapshot).filter(
            Snapshot.repository_id == self.repository_id,
            Snapshot.status == "completed",
        ).order_by(Snapshot.snapshot_time.asc()).all()

        if len(snapshots) < 3:
            return np.array([]), np.array([])

        X_rows = []
        y_rows = []

        for i, snap in enumerate(snapshots[:-1]):
            next_snap = snapshots[i + 1]
            files = self.db.query(File).filter(File.snapshot_id == snap.id).all()
            for f in files:
                features = self._extract_file_features(f, snap)
                if features:
                    # Label: 1 if this file had a defect in the next 30 days
                    thirty_days = snap.snapshot_time + timedelta(days=30)
                    has_next_defect = self.db.query(Defect).filter(
                        Defect.repository_id == self.repository_id,
                        Defect.file_path == f.file_path,
                        Defect.fix_date > snap.snapshot_time,
                        Defect.fix_date <= thirty_days,
                    ).count() > 0
                    X_rows.append(features)
                    y_rows.append(1 if has_next_defect else 0)

        if not X_rows:
            return np.array([]), np.array([])
        return np.array(X_rows), np.array(y_rows)

    def build_prediction_matrix(self, snapshot_id: int) -> tuple[np.ndarray, list[str]]:
        """Build feature matrix for current snapshot files for prediction."""
        files = self.db.query(File).filter(
            File.snapshot_id == snapshot_id,
            File.is_test_file == False,
        ).all()

        snap = self.db.query(Snapshot).filter(Snapshot.id == snapshot_id).first()
        if not snap:
            return np.array([]), []

        X_rows = []
        file_paths = []
        for f in files:
            features = self._extract_file_features(f, snap)
            if features:
                X_rows.append(features)
                file_paths.append(f.file_path)

        return np.array(X_rows), file_paths

    def _extract_file_features(self, file_rec: File, snapshot: Snapshot) -> list[float] | None:
        try:
            f_path = file_rec.file_path
            now = snapshot.snapshot_time

            # Commit counts in windows
            commits_30d = self._count_commits(f_path, now, 30)
            commits_90d = self._count_commits(f_path, now, 90)
            churn_30d = self._count_churn(f_path, now, 30)
            churn_90d = self._count_churn(f_path, now, 90)

            # Complexity
            complexities = self.db.query(FileComplexity).filter(
                FileComplexity.file_id == file_rec.id
            ).all()
            max_cyclo = max((c.cyclomatic for c in complexities), default=0)
            avg_cyclo = sum(c.cyclomatic for c in complexities) / max(len(complexities), 1)
            max_nesting = max((c.nesting_depth for c in complexities), default=0)

            # Defects
            defects_180d = self._count_defects(f_path, now, 180)
            defects_90d = self._count_defects(f_path, now, 90)
            last_defect = self.db.query(Defect).filter(
                Defect.repository_id == self.repository_id,
                Defect.file_path == f_path,
            ).order_by(Defect.fix_date.desc()).first()
            defect_recency = (now - last_defect.fix_date).days if last_defect else 365

            # Dependency metrics
            fan_in = self.db.query(func.count()).filter(
                Dependency.target_file == f_path,
            ).scalar() or 0
            fan_out = self.db.query(func.count()).filter(
                Dependency.source_file == f_path,
            ).scalar() or 0

            # Authors
            commits_all = self.db.query(GitCommit).filter(
                GitCommit.repository_id == self.repository_id,
                GitCommit.commit_date >= now - timedelta(days=90),
            ).all()
            authors_90d = set()
            for c in commits_all:
                has_change = self.db.query(FileChange).filter(
                    FileChange.commit_id == c.id,
                    FileChange.file_path == f_path,
                ).count() > 0
                if has_change:
                    authors_90d.add(c.author_email)
            distinct_authors = len(authors_90d)
            has_primary = 1.0 if distinct_authors > 0 else 0.0

            # File age
            first_commit = self.db.query(GitCommit).filter(
                GitCommit.repository_id == self.repository_id,
            ).order_by(GitCommit.commit_date.asc()).first()
            file_age = (now - first_commit.commit_date).days if first_commit else 365

            # Days since last change
            last_change = self.db.query(GitCommit).filter(
                GitCommit.repository_id == self.repository_id,
            ).filter(
                FileChange.commit_id == GitCommit.id,
                FileChange.file_path == f_path,
            ).order_by(GitCommit.commit_date.desc()).first()
            days_since = (now - last_change.commit_date).days if last_change else file_age

            # Commit interval
            interval = file_age / max(commits_90d, 1)

            return [
                float(commits_30d), float(commits_90d),
                float(churn_30d), float(churn_90d),
                float(max_cyclo), float(avg_cyclo),
                float(max_nesting), float(file_rec.nloc),
                float(defects_180d), float(defects_90d), float(defect_recency),
                float(fan_in), float(fan_out), 0.0,  # pagerank placeholder
                float(distinct_authors), float(has_primary),
                50.0, 0.0, 0.0,  # test_coverage, todo, fixme placeholders
                float(days_since), float(file_age),
                float(interval),
                1.0 if file_rec.is_test_file else 0.0,
                0.0,  # duplication placeholder
            ]
        except Exception:
            return None

    def _count_commits(self, file_path: str, since: datetime, days: int) -> int:
        cutoff = since - timedelta(days=days)
        return self.db.query(GitCommit).filter(
            GitCommit.repository_id == self.repository_id,
            GitCommit.commit_date >= cutoff,
        ).filter(
            FileChange.commit_id == GitCommit.id,
            FileChange.file_path == file_path,
        ).count()

    def _count_churn(self, file_path: str, since: datetime, days: int) -> int:
        cutoff = since - timedelta(days=days)
        changes = self.db.query(FileChange).filter(
            FileChange.file_path == file_path,
        ).filter(
            FileChange.commit_id == GitCommit.id,
            GitCommit.repository_id == self.repository_id,
            GitCommit.commit_date >= cutoff,
        ).all()
        return sum(c.insertions + c.deletions for c in changes)

    def _count_defects(self, file_path: str, since: datetime, days: int) -> int:
        cutoff = since - timedelta(days=days)
        return self.db.query(Defect).filter(
            Defect.repository_id == self.repository_id,
            Defect.file_path == file_path,
            Defect.fix_date >= cutoff,
        ).count()

    def get_feature_names(self) -> list[str]:
        return FEATURE_NAMES
