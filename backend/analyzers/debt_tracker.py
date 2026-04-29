"""Technical Debt Tracker — 6-component weighted debt scoring, event detection, alerting."""

import math
from datetime import datetime, timedelta
from collections import defaultdict
from sqlalchemy.orm import Session
from sqlalchemy import func

from .base import BaseAnalyzer
from ..database.models import (
    Snapshot, DebtMetric, DebtEvent, GitCommit, File, FileComplexity,
    AlertRule, Alert
)
from ..config import settings


def sigmoid_normalize(value: float, midpoint: float = 10.0, steepness: float = 0.1) -> float:
    """Sigmoid normalization: maps to 0-100, rises sharply past midpoint."""
    return 100.0 / (1.0 + math.exp(-steepness * (value - midpoint)))


class TechnicalDebtTracker(BaseAnalyzer):
    def __init__(self, db: Session, repository_id: int):
        super().__init__(db, repository_id)
        self.weights = {
            "complexity_growth": settings.debt_weight_complexity,
            "todo_count": settings.debt_weight_todo,
            "fixme_count": settings.debt_weight_fixme,
            "test_coverage_pct": settings.debt_weight_coverage,
            "duplication_pct": settings.debt_weight_duplication,
            "bug_density": settings.debt_weight_bug_density,
        }

    def analyze(self, snapshot_id: int) -> dict:
        metrics = self.db.query(DebtMetric).filter(DebtMetric.snapshot_id == snapshot_id).all()
        modules = defaultdict(dict)
        for m in metrics:
            modules[m.module_name or "root"][m.metric_type] = m.metric_value

        results = []
        for module, metric_map in modules.items():
            todo_density = min(metric_map.get("todo_count", 0) / 100 * 100, 100)
            fixme_density = min(metric_map.get("fixme_count", 0) / 100 * 100, 100)
            coverage_gap = max(100 - metric_map.get("test_coverage_pct", 0), 0)
            duplication = metric_map.get("duplication_pct", 0)
            bug_density = min(metric_map.get("bug_density", 0) / 10 * 100, 100)
            complexity_growth = metric_map.get("complexity_growth", 0)

            score = (
                self.weights["complexity_growth"] * complexity_growth +
                self.weights["todo_count"] * todo_density +
                self.weights["fixme_count"] * fixme_density +
                self.weights["test_coverage_pct"] * coverage_gap +
                self.weights["duplication_pct"] * duplication +
                self.weights["bug_density"] * bug_density
            )
            results.append({
                "module": module,
                "debt_score": round(score, 1),
                "components": {
                    "complexity_growth": round(complexity_growth, 1),
                    "todo_density": round(todo_density, 1),
                    "fixme_density": round(fixme_density, 1),
                    "coverage_gap": round(coverage_gap, 1),
                    "duplication": round(duplication, 1),
                    "bug_density": round(bug_density, 1),
                },
            })

        return {"modules": results, "overall_debt": round(
            sum(r["debt_score"] for r in results) / max(len(results), 1), 1
        )}

    def get_trend(self, window_days: int = 90) -> list[dict]:
        cutoff = datetime.utcnow() - timedelta(days=window_days)
        snapshots = self.db.query(Snapshot).filter(
            Snapshot.repository_id == self.repository_id,
            Snapshot.snapshot_time >= cutoff,
            Snapshot.status == "completed",
        ).order_by(Snapshot.snapshot_time.asc()).all()

        trend = []
        for snap in snapshots:
            metrics = self.db.query(DebtMetric).filter(DebtMetric.snapshot_id == snap.id).all()
            if not metrics:
                continue
            avg = sum(m.metric_value for m in metrics if m.metric_type not in ("todo_count", "fixme_count")) / max(len(metrics), 1)
            trend.append({
                "snapshot_id": snap.id,
                "date": snap.snapshot_time.isoformat(),
                "commit_hash": snap.commit_hash,
                "avg_debt": round(avg, 1),
            })
        return trend

    def detect_key_events(self, since_days: int = 365) -> list[dict]:
        cutoff = datetime.utcnow() - timedelta(days=since_days)
        commits = self.db.query(GitCommit).filter(
            GitCommit.repository_id == self.repository_id,
            GitCommit.commit_date >= cutoff,
        ).order_by(GitCommit.commit_date.asc()).all()

        events = []
        for c in commits:
            if c.files_changed > 20 and abs(c.insertions - c.deletions) / max(c.insertions + c.deletions, 1) < 0.1:
                events.append({
                    "event_type": "refactor",
                    "date": c.commit_date.isoformat(),
                    "description": f"Large refactor: {c.files_changed} files",
                    "commit_hash": c.commit_hash,
                })
            elif c.insertions > 500:
                events.append({
                    "event_type": "new_feature",
                    "date": c.commit_date.isoformat(),
                    "description": f"New feature: +{c.insertions} lines",
                    "commit_hash": c.commit_hash,
                })
            elif c.is_bug_fix and c.files_changed > 5:
                events.append({
                    "event_type": "major_bug",
                    "date": c.commit_date.isoformat(),
                    "description": f"Major bug: {c.files_changed} files",
                    "commit_hash": c.commit_hash,
                })

        return events

    def check_alerts(self, snapshot_id: int) -> list[dict]:
        rules = self.db.query(AlertRule).filter(
            AlertRule.repository_id == self.repository_id,
            AlertRule.is_enabled == True,
        ).all()

        metrics = self.db.query(DebtMetric).filter(DebtMetric.snapshot_id == snapshot_id).all()
        triggered = []

        for rule in rules:
            for m in metrics:
                if m.metric_type != rule.metric_type:
                    continue
                breach = False
                if rule.condition == "above" and m.metric_value > rule.threshold:
                    breach = True
                elif rule.condition == "below" and m.metric_value < rule.threshold:
                    breach = True

                if breach:
                    alert = Alert(
                        rule_id=rule.id,
                        snapshot_id=snapshot_id,
                        triggered_value=m.metric_value,
                        message=f"{rule.metric_type} ({m.module_name}) is {m.metric_value}, threshold {rule.condition} {rule.threshold}",
                    )
                    self.db.add(alert)
                    triggered.append({"metric": rule.metric_type, "module": m.module_name, "value": m.metric_value, "threshold": rule.threshold})

        if triggered:
            self.db.commit()
        return triggered

    def compute_complexity_growth(self, snapshot_id: int, previous_snapshot_id: int) -> dict[str, float]:
        curr_files = self.db.query(File).filter(File.snapshot_id == snapshot_id).all()
        prev_files = self.db.query(File).filter(File.snapshot_id == previous_snapshot_id).all()

        curr_by_module = defaultdict(float)
        prev_by_module = defaultdict(float)

        for f in curr_files:
            complexities = self.db.query(FileComplexity).filter(FileComplexity.file_id == f.id).all()
            curr_by_module[f.module_name] += sum(c.cyclomatic for c in complexities)

        for f in prev_files:
            complexities = self.db.query(FileComplexity).filter(FileComplexity.file_id == f.id).all()
            prev_by_module[f.module_name] += sum(c.cyclomatic for c in complexities)

        growth = {}
        for mod in set(list(curr_by_module.keys()) + list(prev_by_module.keys())):
            curr = curr_by_module.get(mod, 0)
            prev = prev_by_module.get(mod, 0)
            growth[mod] = round((curr - prev) / max(prev, 1) * 100, 1)
        return growth
