"""High-Risk Module Identifier — 5-dimension weighted risk scoring."""

from datetime import datetime, timedelta
from collections import defaultdict
from sqlalchemy.orm import Session
from sqlalchemy import func, desc

from .base import BaseAnalyzer
from ..database.models import (
    Snapshot, File, FileComplexity, GitCommit, FileChange,
    Defect, RiskScore, Author, Dependency,
)
from ..config import settings


def pct_rank(values: list[float], value: float) -> float:
    """Percentile rank of value within values, returns 0-100."""
    if not values:
        return 50.0
    sorted_vals = sorted(values)
    rank = sum(1 for v in sorted_vals if v < value) + sum(1 for v in sorted_vals if v == value) * 0.5
    return rank / len(sorted_vals) * 100


class HighRiskModuleIdentifier(BaseAnalyzer):
    def __init__(self, db: Session, repository_id: int):
        super().__init__(db, repository_id)
        self.weights = {
            "change_freq": settings.risk_weight_change_freq,
            "complexity": settings.risk_weight_complexity,
            "defect_history": settings.risk_weight_defect_history,
            "dependency": settings.risk_weight_dependency,
            "author_dispersion": settings.risk_weight_author_dispersion,
        }

    def analyze(self, snapshot_id: int) -> dict:
        files = self.db.query(File).filter(File.snapshot_id == snapshot_id, File.is_test_file == False).all()
        if not files:
            return {"scores": [], "top_risky": []}

        # Gather all values for percentile ranking
        all_changes = self._get_change_frequency_map(snapshot_id)
        all_complexity = self._get_complexity_map(snapshot_id)
        all_defects = self._get_defect_history_map()
        dep_metrics = self._get_dependency_metrics(snapshot_id)
        all_authors = self._get_author_dispersion_map()

        change_values = list(all_changes.values())
        complexity_values = list(all_complexity.values())
        defect_values = list(all_defects.values())
        dep_values = [v for v in dep_metrics.values() if isinstance(v, (int, float))]
        author_values = list(all_authors.values())

        scores = []
        for f in files:
            cf = pct_rank(change_values, all_changes.get(f.file_path, 0))
            cx = pct_rank(complexity_values, all_complexity.get(f.file_path, 0))
            dh = pct_rank(defect_values, all_defects.get(f.file_path, 0))
            dp = pct_rank(dep_values, dep_metrics.get(f.file_path, 0))
            au = pct_rank(author_values, all_authors.get(f.file_path, 0))

            composite = (
                self.weights["change_freq"] * cf +
                self.weights["complexity"] * cx +
                self.weights["defect_history"] * dh +
                self.weights["dependency"] * dp +
                self.weights["author_dispersion"] * au
            )

            risk_factors = []
            if cx > 75:
                risk_factors.append("High cyclomatic complexity")
            if cf > 75:
                risk_factors.append("Frequent changes")
            if dh > 75:
                risk_factors.append("Bug-prone history")
            if dp > 75:
                risk_factors.append("Core dependency (high fan-in)")
            if au > 75:
                risk_factors.append("No primary maintainer")

            rs = RiskScore(
                snapshot_id=snapshot_id,
                file_path=f.file_path,
                composite_score=round(composite, 1),
                change_freq_score=round(cf, 1),
                complexity_score=round(cx, 1),
                defect_history_score=round(dh, 1),
                dependency_score=round(dp, 1),
                author_dispersion_score=round(au, 1),
                risk_factors=risk_factors,
            )
            self.db.add(rs)
            scores.append({
                "file_path": f.file_path,
                "composite_score": round(composite, 1),
                "dimensions": {"change_freq": cf, "complexity": cx, "defect_history": dh, "dependency": dp, "author_dispersion": au},
                "risk_factors": risk_factors,
            })

        self.db.commit()
        top = sorted(scores, key=lambda x: x["composite_score"], reverse=True)[:10]
        return {"scores": scores, "top_risky": top}

    def get_trend(self, window_days: int = 90) -> list[dict]:
        cutoff = datetime.utcnow() - timedelta(days=window_days)
        snapshots = self.db.query(Snapshot).filter(
            Snapshot.repository_id == self.repository_id,
            Snapshot.snapshot_time >= cutoff,
            Snapshot.status == "completed",
        ).order_by(Snapshot.snapshot_time.asc()).all()

        trend = []
        for snap in snapshots:
            avg_risk = self.db.query(func.avg(RiskScore.composite_score)).filter(
                RiskScore.snapshot_id == snap.id
            ).scalar() or 0
            trend.append({
                "snapshot_id": snap.id,
                "date": snap.snapshot_time.isoformat(),
                "avg_risk": round(float(avg_risk), 1),
            })
        return trend

    def _get_change_frequency_map(self, snapshot_id: int) -> dict[str, float]:
        ninety_days_ago = datetime.utcnow() - timedelta(days=90)
        commits = self.db.query(GitCommit).filter(
            GitCommit.repository_id == self.repository_id,
            GitCommit.commit_date >= ninety_days_ago,
        ).all()

        file_changes = defaultdict(int)
        for c in commits:
            chg_count = self.db.query(func.count()).filter(FileChange.commit_id == c.id).scalar()
            file_changes[c.commit_hash] += chg_count

        file_churn = defaultdict(int)
        for c in commits:
            for ch in self.db.query(FileChange).filter(FileChange.commit_id == c.id).all():
                file_churn[ch.file_path] += ch.insertions + ch.deletions

        result = {}
        for f_path in file_churn:
            result[f_path] = file_churn[f_path]
        return result

    def _get_complexity_map(self, snapshot_id: int) -> dict[str, float]:
        files = self.db.query(File).filter(File.snapshot_id == snapshot_id).all()
        result = {}
        for f in files:
            complexities = self.db.query(FileComplexity).filter(FileComplexity.file_id == f.id).all()
            if complexities:
                result[f.file_path] = max(c.cyclomatic for c in complexities)
            else:
                result[f.file_path] = 0
        return result

    def _get_defect_history_map(self) -> dict[str, int]:
        now = datetime.utcnow()
        defects = self.db.query(Defect).filter(Defect.repository_id == self.repository_id).all()

        result = defaultdict(float)
        for d in defects:
            days_ago = (now - d.fix_date).days if d.fix_date else 365
            if days_ago <= 30:
                weight = 1.0
            elif days_ago <= 90:
                weight = 0.7
            elif days_ago <= 180:
                weight = 0.3
            else:
                weight = 0.1
            result[d.file_path] += weight

        return {k: round(v, 1) for k, v in result.items()}

    def _get_dependency_metrics(self, snapshot_id: int) -> dict[str, float]:
        deps = self.db.query(Dependency).filter(Dependency.snapshot_id == snapshot_id).all()
        fan_in = defaultdict(int)
        for d in deps:
            fan_in[d.target_file] += d.weight
        return dict(fan_in)

    def _get_author_dispersion_map(self) -> dict[str, float]:
        authors = self.db.query(Author).filter(Author.repository_id == self.repository_id).all()
        total_authors = len(authors) or 1
        result = {}
        for a in authors:
            if a.primary_modules:
                for mod in a.primary_modules:
                    result[mod] = (1 - 1.0 / total_authors) * 100
        return result
