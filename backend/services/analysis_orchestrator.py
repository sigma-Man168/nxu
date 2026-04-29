"""9-stage analysis pipeline orchestrator."""

import time
from datetime import datetime
from sqlalchemy.orm import Session

from ..database.models import Repository, Snapshot, HealthScore
from ..database.engine import SessionLocal
from ..collectors.git_collector import GitHistoryCollector
from ..collectors.complexity_collector import ComplexityCollector
from ..collectors.duplication_collector import DuplicationCollector
from ..collectors.test_collector import TestCoverageCollector
from ..collectors.dependency_collector import DependencyCollector
from ..analyzers.debt_tracker import TechnicalDebtTracker
from ..analyzers.risk_identifier import HighRiskModuleIdentifier
from ..analyzers.fault_predictor import FaultPredictionEngine
from ..config import settings


STAGE_LABELS = {
    1: "Git History Collection",
    2: "Complexity Analysis",
    3: "Duplication Detection",
    4: "Test Coverage Estimation",
    5: "Dependency Graph Building",
    6: "Technical Debt Tracking",
    7: "Risk Scoring",
    8: "Fault Prediction",
    9: "Health Score Computation",
}


class AnalysisOrchestrator:
    def __init__(self, db: Session, repository_id: int, model_path: str = "model.joblib"):
        self.db = db
        self.repository_id = repository_id
        self.model_path = model_path
        repo = db.query(Repository).filter(Repository.id == repository_id).first()
        if not repo:
            raise ValueError(f"Repository {repository_id} not found")
        self.repo_path = repo.path

    def run_full_analysis(self) -> dict:
        start_time = time.time()

        # Get current commit hash
        import git
        try:
            repo = git.Repo(self.repo_path)
            current_hash = repo.head.commit.hexsha
        except Exception:
            current_hash = "unknown"

        # Create snapshot
        snapshot = Snapshot(
            repository_id=self.repository_id,
            commit_hash=current_hash,
            snapshot_time=datetime.utcnow(),
            status="running",
        )
        self.db.add(snapshot)
        self.db.commit()
        self.db.refresh(snapshot)

        results = {}
        try:
            # S1: Git History
            gc = GitHistoryCollector(self.db, self.repository_id, self.repo_path)
            results["git"] = gc.collect()

            # S2: Complexity
            cc = ComplexityCollector(self.db, self.repository_id, self.repo_path, snapshot.id)
            results["complexity"] = cc.collect()

            # S3: Duplication
            dc = DuplicationCollector(self.db, self.repository_id, self.repo_path, snapshot.id)
            results["duplication"] = dc.collect()

            # S4: Test Coverage
            tc = TestCoverageCollector(self.db, self.repository_id, self.repo_path, snapshot.id)
            results["test"] = tc.collect()

            # S5: Dependencies
            depc = DependencyCollector(self.db, self.repository_id, self.repo_path, snapshot.id)
            results["dependencies"] = depc.collect()

            # S6: Debt Tracking
            dt = TechnicalDebtTracker(self.db, self.repository_id)
            results["debt"] = dt.analyze(snapshot.id)
            dt.detect_key_events()
            dt.check_alerts(snapshot.id)

            # S7: Risk Scoring
            ri = HighRiskModuleIdentifier(self.db, self.repository_id)
            results["risk"] = ri.analyze(snapshot.id)

            # S8: Fault Prediction
            fp = FaultPredictionEngine(self.db, self.repository_id, self.model_path)
            results["prediction"] = fp.analyze(snapshot.id)

            # S9: Health Score
            hs = self._compute_health_score(snapshot.id)
            results["health"] = hs

            duration = int((time.time() - start_time) * 1000)
            snapshot.status = "completed"
            snapshot.duration_ms = duration
            self.db.commit()

            results["snapshot_id"] = snapshot.id
            results["duration_ms"] = duration
            results["status"] = "completed"
        except Exception as e:
            snapshot.status = "failed"
            snapshot.error_message = str(e)
            self.db.commit()
            results["status"] = "failed"
            results["error"] = str(e)

        return results

    def _compute_health_score(self, snapshot_id: int) -> dict:
        from ..analyzers.debt_tracker import TechnicalDebtTracker
        from ..analyzers.risk_identifier import HighRiskModuleIdentifier
        from ..database.models import RiskScore, FaultPrediction, DebtMetric

        dt = TechnicalDebtTracker(self.db, self.repository_id)
        debt_result = dt.analyze(snapshot_id)
        overall_debt = debt_result.get("overall_debt", 50)

        risk_scores = self.db.query(RiskScore).filter(RiskScore.snapshot_id == snapshot_id).all()
        avg_risk = sum(r.composite_score for r in risk_scores) / max(len(risk_scores), 1)

        predictions = self.db.query(FaultPrediction).filter(FaultPrediction.snapshot_id == snapshot_id).all()
        avg_pred = sum(p.predicted_risk for p in predictions) / max(len(predictions), 1)

        metrics = self.db.query(DebtMetric).filter(DebtMetric.snapshot_id == snapshot_id).all()
        coverage_metrics = [m.metric_value for m in metrics if m.metric_type == "test_coverage_pct"]
        test_score = sum(coverage_metrics) / max(len(coverage_metrics), 1) if coverage_metrics else 0

        # Stability: simplified — based on commit cadence variance
        from ..database.models import GitCommit
        commits = self.db.query(GitCommit).filter(
            GitCommit.repository_id == self.repository_id,
        ).order_by(GitCommit.commit_date.asc()).all()
        stability = 70
        if len(commits) > 10:
            intervals = [(commits[i+1].commit_date - commits[i].commit_date).total_seconds() / 3600 for i in range(len(commits)-1)]
            if intervals:
                import statistics
                try:
                    std = statistics.stdev(intervals)
                    stability = max(0, 100 - std / 24 * 5)
                except Exception:
                    pass

        debt_sub = 100 - overall_debt
        risk_sub = 100 - avg_risk
        pred_sub = 100 - avg_pred * 100

        overall = (
            settings.health_weight_debt * debt_sub +
            settings.health_weight_risk * risk_sub +
            settings.health_weight_predictive * pred_sub +
            settings.health_weight_test * test_score +
            settings.health_weight_stability * stability
        )

        hs = HealthScore(
            snapshot_id=snapshot_id,
            repository_id=self.repository_id,
            scope="repository",
            score_date=datetime.utcnow().date(),
            overall_score=round(overall, 1),
            debt_score=round(debt_sub, 1),
            risk_score=round(risk_sub, 1),
            predictive_score=round(pred_sub, 1),
            stability_score=round(stability, 1),
            test_score=round(test_score, 1),
            weight_config={
                "debt": settings.health_weight_debt,
                "risk": settings.health_weight_risk,
                "predictive": settings.health_weight_predictive,
                "test": settings.health_weight_test,
                "stability": settings.health_weight_stability,
            },
        )
        self.db.add(hs)
        self.db.commit()

        band = (
            "Excellent" if overall >= 80 else
            "Good" if overall >= 60 else
            "Fair" if overall >= 40 else
            "Poor" if overall >= 20 else "Critical"
        )
        return {
            "overall_score": round(overall, 1),
            "band": band,
            "sub_scores": {
                "debt": round(debt_sub, 1),
                "risk": round(risk_sub, 1),
                "predictive": round(pred_sub, 1),
                "test": round(test_score, 1),
                "stability": round(stability, 1),
            },
        }
