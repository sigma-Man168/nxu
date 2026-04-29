"""APScheduler-based periodic analysis scheduling."""

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger
from ..database.engine import SessionLocal
from ..database.models import Repository
from .analysis_orchestrator import AnalysisOrchestrator
from ..config import settings


scheduler = BackgroundScheduler()


def analyze_repository(repo_id: int):
    db = SessionLocal()
    try:
        orch = AnalysisOrchestrator(db, repo_id)
        result = orch.run_full_analysis()
        return result
    finally:
        db.close()


def setup_schedules():
    db = SessionLocal()
    try:
        repos = db.query(Repository).filter(Repository.is_active == True).all()
        for repo in repos:
            job_id = f"analysis_repo_{repo.id}"
            if not scheduler.get_job(job_id):
                hours = settings.default_analysis_interval_hours
                scheduler.add_job(
                    analyze_repository,
                    trigger=CronTrigger(hour=f"*/{hours}"),
                    args=[repo.id],
                    id=job_id,
                    replace_existing=True,
                )
    finally:
        db.close()


def start_scheduler():
    setup_schedules()
    if not scheduler.running:
        scheduler.start()


def stop_scheduler():
    if scheduler.running:
        scheduler.shutdown()
