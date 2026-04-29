from pydantic_settings import BaseSettings
from pathlib import Path


class Settings(BaseSettings):
    database_url: str = "sqlite:///./health_monitor.db"
    default_analysis_interval_hours: int = 24
    alert_debt_growth_threshold: float = 15.0
    alert_coverage_min: float = 60.0
    alert_bug_density_max: float = 5.0
    alert_duplication_max: float = 20.0
    log_level: str = "INFO"

    # Debt scoring weights (sum to 1.0)
    debt_weight_complexity: float = 0.25
    debt_weight_todo: float = 0.15
    debt_weight_fixme: float = 0.10
    debt_weight_coverage: float = 0.20
    debt_weight_duplication: float = 0.15
    debt_weight_bug_density: float = 0.15

    # Risk scoring weights (sum to 1.0)
    risk_weight_change_freq: float = 0.25
    risk_weight_complexity: float = 0.25
    risk_weight_defect_history: float = 0.20
    risk_weight_dependency: float = 0.20
    risk_weight_author_dispersion: float = 0.10

    # Health score weights (sum to 1.0)
    health_weight_debt: float = 0.25
    health_weight_risk: float = 0.25
    health_weight_predictive: float = 0.20
    health_weight_test: float = 0.15
    health_weight_stability: float = 0.15

    # ML settings
    ml_retrain_days: int = 7
    ml_new_file_threshold_pct: float = 20.0
    ml_min_samples_for_training: int = 100

    model_config = {"env_file": ".env", "env_file_encoding": "utf-8"}


settings = Settings()
